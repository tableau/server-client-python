from pathlib import Path

import pytest
import requests_mock
from defusedxml.ElementTree import fromstring

import tableauserverclient as TSC
from tableauserverclient.server.exceptions import EndpointUnavailableError

assets = Path(__file__).parent / "assets"
RULE = assets / "bridge_routing_rule_get.xml"
RULE_BLOCK = assets / "bridge_routing_rule_block.xml"
RULES = assets / "bridge_routing_rules_get.xml"
RULES_EMPTY = assets / "bridge_routing_rules_get_empty.xml"

RULE_ID = "d9e8f7a6-b5c4-3210-fedc-ba9876543210"
POOL_ID = "ebae40a5-d7e4-4214-b3d5-b0715c627b71"
PROJECT_1 = "11111111-2222-3333-4444-555555555555"
PROJECT_2 = "66666666-7777-8888-9999-000000000000"


@pytest.fixture(scope="function")
def server() -> TSC.Server:
    server = TSC.Server("http://test", False)
    server._site_id = "dad65087-b08b-4603-af4e-2887b8aafc67"
    server._auth_token = "j80k54ll2lfMZ0tv97mlPvvSCRyD0DOM"
    server.version = "3.30"
    return server


def _body(m):
    return fromstring(m.request_history[0].text)


def test_baseurl(server: TSC.Server) -> None:
    assert server.bridge_routing_rules.baseurl.endswith(
        "/sites/dad65087-b08b-4603-af4e-2887b8aafc67/bridge-routing-rules"
    )


def test_get(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.get(server.bridge_routing_rules.baseurl, text=RULES.read_text())
        rules = server.bridge_routing_rules.get()

    assert len(rules) == 2
    allow, block = rules
    assert allow.id == RULE_ID
    assert allow.domain == "example.com"
    assert allow.is_blocked is False
    assert allow.pool_id == POOL_ID
    assert allow.pool_name == "WindowsPool"
    assert allow.project_ids == [PROJECT_1]
    assert allow.projects[0].name == "Finance"
    assert allow.projects[0].is_deleted is False
    assert block.is_blocked is True
    assert block.pool_id is None
    assert block.projects == []


def test_get_empty(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.get(server.bridge_routing_rules.baseurl, text=RULES_EMPTY.read_text())
        assert server.bridge_routing_rules.get() == []


@pytest.mark.parametrize("as_item", [False, True])
def test_get_by_id(server: TSC.Server, as_item: bool) -> None:
    target: str | TSC.BridgeRoutingRuleItem = RULE_ID
    if as_item:
        target = TSC.BridgeRoutingRuleItem()
        target.id = RULE_ID
    with requests_mock.mock() as m:
        m.get(f"{server.bridge_routing_rules.baseurl}/{RULE_ID}", text=RULE.read_text())
        rule = server.bridge_routing_rules.get_by_id(target)

    assert rule.id == RULE_ID
    assert [p.is_deleted for p in rule.projects] == [False, True]


def test_create_allow(server: TSC.Server) -> None:
    new_rule = TSC.BridgeRoutingRuleItem("example.com", pool_id=POOL_ID, project_ids=[PROJECT_1, PROJECT_2])
    with requests_mock.mock() as m:
        m.post(server.bridge_routing_rules.baseurl, text=RULE.read_text(), status_code=201)
        created = server.bridge_routing_rules.create(new_rule)
        root = _body(m)

    assert created.id == RULE_ID
    assert root.tag == "tsRequest"
    elem = root.find("routingRule")
    assert elem.get("domain") == "example.com"
    assert elem.get("isBlocked") == "false"
    assert elem.get("poolId") == POOL_ID
    assert [p.get("id") for p in elem.findall("project")] == [PROJECT_1, PROJECT_2]


def test_create_block(server: TSC.Server) -> None:
    new_rule = TSC.BridgeRoutingRuleItem("blocked.example.com", is_blocked=True)
    with requests_mock.mock() as m:
        m.post(server.bridge_routing_rules.baseurl, text=RULE_BLOCK.read_text(), status_code=201)
        created = server.bridge_routing_rules.create(new_rule)
        elem = _body(m).find("routingRule")

    assert created.is_blocked is True
    assert elem.get("isBlocked") == "true"
    assert elem.get("poolId") is None
    assert elem.findall("project") == []


@pytest.mark.parametrize(
    "rule",
    [
        TSC.BridgeRoutingRuleItem(None, pool_id=POOL_ID),
        TSC.BridgeRoutingRuleItem("example.com"),
        TSC.BridgeRoutingRuleItem("example.com", is_blocked=True, pool_id=POOL_ID),
        TSC.BridgeRoutingRuleItem("example.com", is_blocked=True, project_ids=[PROJECT_1]),
    ],
)
def test_create_invalid(server: TSC.Server, rule: TSC.BridgeRoutingRuleItem) -> None:
    with requests_mock.mock() as m:
        with pytest.raises(ValueError):
            server.bridge_routing_rules.create(rule)
        assert m.call_count == 0


def test_update_sends_only_given_fields(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.patch(f"{server.bridge_routing_rules.baseurl}/{RULE_ID}", text=RULE.read_text())
        server.bridge_routing_rules.update(RULE_ID, domain="new.example.com", pool_id=POOL_ID)
        elem = _body(m).find("routingRule")

    assert dict(elem.attrib) == {"domain": "new.example.com", "poolId": POOL_ID}


def test_update_to_block(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.patch(f"{server.bridge_routing_rules.baseurl}/{RULE_ID}", text=RULE_BLOCK.read_text())
        server.bridge_routing_rules.update(RULE_ID, is_blocked=True)
        elem = _body(m).find("routingRule")

    assert dict(elem.attrib) == {"isBlocked": "true"}


def test_update_invalid(server: TSC.Server) -> None:
    with pytest.raises(ValueError):
        server.bridge_routing_rules.update(RULE_ID)
    with pytest.raises(ValueError):
        server.bridge_routing_rules.update(RULE_ID, is_blocked=True, pool_id=POOL_ID)


@pytest.mark.parametrize("as_item", [False, True])
def test_delete(server: TSC.Server, as_item: bool) -> None:
    target: str | TSC.BridgeRoutingRuleItem = RULE_ID
    if as_item:
        target = TSC.BridgeRoutingRuleItem()
        target.id = RULE_ID
    with requests_mock.mock() as m:
        m.delete(f"{server.bridge_routing_rules.baseurl}/{RULE_ID}", status_code=204)
        server.bridge_routing_rules.delete(target)
        assert m.call_count == 1


def test_add_projects(server: TSC.Server) -> None:
    project = TSC.ProjectItem("Finance")
    project._id = PROJECT_2
    with requests_mock.mock() as m:
        m.post(f"{server.bridge_routing_rules.baseurl}/{RULE_ID}/projects", text=RULE.read_text())
        rule = server.bridge_routing_rules.add_projects(RULE_ID, [PROJECT_1, project])
        elem = _body(m).find("routingRuleProjects")

    assert rule.id == RULE_ID
    assert elem.get("mode") == "add"
    assert [p.get("id") for p in elem.findall("project")] == [PROJECT_1, PROJECT_2]


def test_remove_projects_sends_body_on_delete(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.delete(f"{server.bridge_routing_rules.baseurl}/{RULE_ID}/projects", text=RULE.read_text())
        rule = server.bridge_routing_rules.remove_projects(RULE_ID, [PROJECT_1])
        elem = _body(m).find("routingRuleProjects")
        assert m.request_history[0].headers["Content-Type"] == "text/xml"

    assert rule.id == RULE_ID
    assert elem.get("mode") == "remove"
    assert [p.get("id") for p in elem.findall("project")] == [PROJECT_1]


def test_projects_empty(server: TSC.Server) -> None:
    with pytest.raises(ValueError):
        server.bridge_routing_rules.add_projects(RULE_ID, [])


@pytest.mark.parametrize("bad", ["../../admin", "", None, "not-a-uuid"])
def test_id_guard(server: TSC.Server, bad) -> None:
    item = TSC.BridgeRoutingRuleItem()
    item.id = bad
    with requests_mock.mock() as m:
        for target in (bad, item):
            if target is None:
                continue
            with pytest.raises(ValueError):
                server.bridge_routing_rules.delete(target)
            with pytest.raises(ValueError):
                server.bridge_routing_rules.get_by_id(target)
        with pytest.raises(ValueError):
            server.bridge_routing_rules.delete(item)
        assert m.call_count == 0


def test_project_id_guard(server: TSC.Server) -> None:
    with pytest.raises(ValueError):
        server.bridge_routing_rules.add_projects(RULE_ID, ["../x"])


def test_requires_3_30(server: TSC.Server) -> None:
    server.version = "3.29"
    with pytest.raises(EndpointUnavailableError):
        server.bridge_routing_rules.get()


def test_block_rule_with_empty_pool_attributes_has_no_pool(server: TSC.Server) -> None:
    # Tableau Cloud returns poolId="" and poolName="" for block rules.
    xml = RULE_BLOCK.read_text().replace('isBlocked="true"', 'isBlocked="true" poolId="" poolName=""')
    with requests_mock.mock() as m:
        m.get(f"{server.bridge_routing_rules.baseurl}/{RULE_ID}", text=xml)
        rule = server.bridge_routing_rules.get_by_id(RULE_ID)

    assert rule.is_blocked is True
    assert rule.pool_id is None
    assert rule.pool_name is None


@pytest.mark.parametrize("bad", ["not-a-uuid", "abc-123-def-456"])
def test_rule_pool_id_must_be_uuid(server: TSC.Server, bad: str) -> None:
    with requests_mock.mock() as m:
        with pytest.raises(ValueError):
            server.bridge_routing_rules.create(TSC.BridgeRoutingRuleItem("example.com", pool_id=bad))
        with pytest.raises(ValueError):
            server.bridge_routing_rules.update(RULE_ID, pool_id=bad)
        assert m.call_count == 0
