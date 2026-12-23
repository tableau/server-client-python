"""
E2E tests for the Tableau Bridge REST APIs: pools, clients, domain maps, and
routing rules.

Covers what mocked unit tests cannot: that the request bodies we build are
accepted by a real server (including `DELETE` with a body for routing-rule
`remove_projects`, and the `PATCH`-based domain-map operations).

Run with:
    TABLEAU_SERVER=https://... TABLEAU_SITE=mysite \\
    TABLEAU_TOKEN_NAME=... TABLEAU_TOKEN=... \\
    pytest test_e2e/test_bridge.py -v

Requires:
    * Tableau Cloud (the Bridge APIs are not available on Tableau Server).
    * REST API 3.28+ for pools, clients and domains; 3.30+ for routing rules.
    * The signed-in user to have the Site Administrator role.

Every resource the tests create carries a unique `tsc-e2e-` prefix and is
removed on teardown. The tests never move or delete existing Bridge clients;
clients are only read.
"""

import uuid
import warnings

import pytest

import tableauserverclient as TSC
from tableauserverclient import ServerResponseError
from tableauserverclient.server.exceptions import EndpointUnavailableError

pytestmark = pytest.mark.e2e


def _unique(label: str) -> str:
    return f"tsc-e2e-{label}-{uuid.uuid4().hex[:8]}"


def _skip_if_unavailable(call):
    try:
        return call()
    except EndpointUnavailableError:
        pytest.skip("Server REST API version is too old for this endpoint")
    except ServerResponseError as exc:
        # Tableau error codes are six digits whose first three are the HTTP status (e.g. 403001).
        if str(exc.code).startswith(("403", "404")):
            pytest.skip(
                f"Bridge APIs are not available to this user or site ({exc.code}; Tableau Cloud site admin required)"
            )
        raise


@pytest.fixture(scope="module")
def bridge_site(server):
    _skip_if_unavailable(server.bridge_pools.get)
    return server


@pytest.fixture
def make_pool(bridge_site):
    """Create pools by name and delete them on teardown."""
    created: list[str] = []

    def _make(label: str = "pool") -> TSC.BridgePoolItem:
        name = _unique(label)
        bridge_site.bridge_pools.create(TSC.BridgePoolItem(name))
        pool = next(p for p in bridge_site.bridge_pools.get() if p.name == name)
        created.append(pool.id)
        return pool

    yield _make

    # Tests may delete their own pools; only clean up the ones that still exist.
    existing = {p.id for p in bridge_site.bridge_pools.get()}
    for pool_id in created:
        if pool_id not in existing:
            continue
        try:
            bridge_site.bridge_pools.delete(pool_id)
        except ServerResponseError as exc:
            warnings.warn(f"Could not clean up pool {pool_id}: {exc.code} {exc.summary}")


@pytest.fixture
def make_project(bridge_site):
    created: list[str] = []

    def _make(label: str = "project") -> TSC.ProjectItem:
        project = bridge_site.projects.create(TSC.ProjectItem(_unique(label)))
        created.append(project.id)
        return project

    yield _make

    for project_id in created:
        try:
            bridge_site.projects.delete(project_id)
        except ServerResponseError as exc:
            warnings.warn(f"Could not clean up project {project_id}: {exc.code} {exc.summary}")


def test_pool_round_trip(bridge_site, make_pool):
    pool = make_pool("pool")
    assert pool.id is not None
    assert pool.domains == []

    new_name = _unique("renamed")
    pool.name = new_name
    bridge_site.bridge_pools.update(pool)
    assert any(p.id == pool.id and p.name == new_name for p in bridge_site.bridge_pools.get())

    bridge_site.bridge_pools.delete(pool)
    assert all(p.id != pool.id for p in bridge_site.bridge_pools.get())


def test_domain_round_trip(bridge_site, make_pool):
    first, second = make_pool("a"), make_pool("b")
    domain = f"{_unique('d')}.example.com"

    def mapping():
        return next((d for d in bridge_site.bridge_domains.get() if d.name == domain), None)

    # add: POST with existingDomainName + newPoolLuid
    try:
        bridge_site.bridge_domains.add(domain, first)
    except ServerResponseError as exc:
        # Some sites only support routing rules and reject the older domain maps (403157).
        # Match the message as well as the undocumented code, so other 403s still fail loudly.
        if exc.code == "403157" and "Domain Based Pool Mapping is not supported" in str(exc.detail):
            pytest.skip("Domain-based pool mapping is not supported on this site; use routing rules")
        raise

    try:
        entry = mapping()
        assert entry is not None
        assert entry.status == "ALLOWED"
        assert entry.pool_id == first.id

        # move: PATCH change-pool-assignment
        bridge_site.bridge_domains.move(domain, second)
        assert mapping().pool_id == second.id

        # rename: PATCH update-domain-name
        renamed = f"{_unique('r')}.example.com"
        bridge_site.bridge_domains.rename(domain, renamed)
        domain = renamed
        assert mapping() is not None

        # block / unblock: PATCH block-domain
        bridge_site.bridge_domains.block(domain)
        assert mapping().status == "BLOCKED"
        bridge_site.bridge_domains.unblock(domain)
        # Unblocking removes the domain from the blocked list; it does not restore the pool mapping.
        after = mapping()
        assert after is None or after.status != "BLOCKED"
    finally:
        # remove: PATCH remove-domain (not a DELETE)
        if mapping() is not None:
            bridge_site.bridge_domains.remove(domain)

    assert mapping() is None


def test_clients_read_only(bridge_site, make_pool):
    clients = bridge_site.bridge_clients.get()
    assert isinstance(clients, list)

    # Each filter is accepted on its own.
    pool = make_pool("clients")
    assert bridge_site.bridge_clients.get(pool=pool) == []
    default_pool = bridge_site.bridge_clients.get(only_default_pool=True)
    unassigned = bridge_site.bridge_clients.get(only_unassigned=True)
    assert all(c.assigned_to_default_pool for c in default_pool)
    assert all(c.unassigned for c in unassigned)

    if clients:
        fetched = bridge_site.bridge_clients.get_by_id(clients[0])
        assert fetched.id == clients[0].id
        assert fetched.name == clients[0].name


def test_routing_rule_round_trip(bridge_site, make_pool, make_project):
    pool, other_pool = make_pool("rules"), make_pool("rules-other")
    project_a, project_b = make_project("a"), make_project("b")
    domain = f"{_unique('rule')}.example.com"
    rules = bridge_site.bridge_routing_rules
    _skip_if_unavailable(rules.get)

    rule = None
    try:
        # create: allow rule scoped to one project
        rule = rules.create(TSC.BridgeRoutingRuleItem(domain, pool_id=pool.id, project_ids=[project_a.id]))
        assert rule.id is not None
        assert rule.domain == domain
        assert rule.is_blocked is False
        assert rule.pool_id == pool.id
        assert rule.project_ids == [project_a.id]
        assert rule.projects[0].name == project_a.name

        # get / get_by_id
        assert any(r.id == rule.id for r in rules.get())
        assert rules.get_by_id(rule).domain == domain

        # update: PATCH only the fields given
        renamed = f"{_unique('renamed')}.example.com"
        updated = rules.update(rule, domain=renamed, pool_id=other_pool.id)
        assert updated.domain == renamed
        assert updated.pool_id == other_pool.id
        assert updated.project_ids == [project_a.id]

        # add_projects: POST; remove_projects: DELETE with a request body
        with_both = rules.add_projects(rule, [project_b])
        assert set(with_both.project_ids) == {project_a.id, project_b.id}
        only_b = rules.remove_projects(rule, [project_a])
        assert only_b.project_ids == [project_b.id]
    finally:
        if rule is not None:
            rules.delete(rule)

    assert all(r.id != rule.id for r in rules.get())


def test_routing_rule_block_round_trip(bridge_site):
    rules = bridge_site.bridge_routing_rules
    _skip_if_unavailable(rules.get)
    domain = f"{_unique('block')}.example.com"

    rule = rules.create(TSC.BridgeRoutingRuleItem(domain, is_blocked=True))
    try:
        assert rule.is_blocked is True
        assert rule.pool_id is None
        assert rule.projects == []
        assert rules.get_by_id(rule.id).domain == domain
    finally:
        rules.delete(rule)

    assert all(r.id != rule.id for r in rules.get())
