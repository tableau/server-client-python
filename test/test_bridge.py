from pathlib import Path

import pytest
import requests_mock
from defusedxml.ElementTree import fromstring

import tableauserverclient as TSC
from tableauserverclient.server.exceptions import EndpointUnavailableError

assets = Path(__file__).parent / "assets"
POOLS = assets / "bridge_pools_get.xml"
DOMAINS = assets / "bridge_domains_get.xml"
CLIENTS = assets / "bridge_clients_get.xml"
CLIENT = assets / "bridge_client_get.xml"

POOL_ID = "ebae40a5-d7e4-4214-b3d5-b0715c627b71"
CLIENT_ID = "c1111111-2222-3333-4444-555555555555"


@pytest.fixture(scope="function")
def server() -> TSC.Server:
    server = TSC.Server("http://test", False)
    server._site_id = "dad65087-b08b-4603-af4e-2887b8aafc67"
    server._auth_token = "j80k54ll2lfMZ0tv97mlPvvSCRyD0DOM"
    server.version = "3.28"
    return server


def _body(m):
    return fromstring(m.request_history[0].text)


# -- Pools -------------------------------------------------------------------


def test_pools_baseurl(server: TSC.Server) -> None:
    assert server.bridge_pools.baseurl.endswith("/sites/dad65087-b08b-4603-af4e-2887b8aafc67/bridge-pools")


def test_pools_get(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.get(server.bridge_pools.baseurl, text=POOLS.read_text())
        pools = server.bridge_pools.get()

    assert [p.name for p in pools] == ["Production Pool", "Empty Pool"]
    assert pools[0].id == POOL_ID
    assert [(d.name, d.status) for d in pools[0].domains] == [("example.com", "ALLOWED"), ("*.myco.lan", "ALLOWED")]
    assert pools[1].domains == []


def test_pools_create(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.post(server.bridge_pools.baseurl, status_code=201)
        server.bridge_pools.create(TSC.BridgePoolItem("Production Pool"))
        root = _body(m)

    assert root.tag == "tsRequest"
    assert root.find("edgePool/pool").get("name") == "Production Pool"


def test_pools_create_requires_name(server: TSC.Server) -> None:
    with pytest.raises(ValueError):
        server.bridge_pools.create(TSC.BridgePoolItem())


def test_pools_update(server: TSC.Server) -> None:
    pool = TSC.BridgePoolItem("Renamed")
    pool.id = POOL_ID
    with requests_mock.mock() as m:
        m.patch(f"{server.bridge_pools.baseurl}/{POOL_ID}")
        server.bridge_pools.update(pool)
        assert _body(m).find("edgePool/pool").get("name") == "Renamed"


@pytest.mark.parametrize("as_item", [False, True])
def test_pools_delete(server: TSC.Server, as_item: bool) -> None:
    target: str | TSC.BridgePoolItem = POOL_ID
    if as_item:
        target = TSC.BridgePoolItem("x")
        target.id = POOL_ID
    with requests_mock.mock() as m:
        m.delete(f"{server.bridge_pools.baseurl}/{POOL_ID}", status_code=204)
        server.bridge_pools.delete(target)
        assert m.call_count == 1


@pytest.mark.parametrize("bad", [None, ""])
def test_pools_id_guard(server: TSC.Server, bad) -> None:
    item = TSC.BridgePoolItem("x")
    item.id = bad
    with pytest.raises(ValueError):
        server.bridge_pools.delete(item)
    with pytest.raises(ValueError):
        server.bridge_pools.update(item)


def test_path_ids_are_encoded(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.delete(requests_mock.ANY, status_code=204)
        server.bridge_clients.delete("../x")
        assert m.request_history[0].path.endswith("/bridge-clients/..%2fx")


@pytest.mark.parametrize("bad", ["../x", "not-a-uuid", "abc-123-def-456"])
def test_pool_ids_must_be_uuids(server: TSC.Server, bad: str) -> None:
    # The REST API documents pool ids as UUIDs and rejects anything else with HTTP 400.
    with requests_mock.mock() as m:
        with pytest.raises(ValueError):
            server.bridge_pools.delete(bad)
        with pytest.raises(ValueError):
            server.bridge_clients.move_to_pool(CLIENT_ID, bad)
        with pytest.raises(ValueError):
            server.bridge_domains.add("example.com", bad)
        assert m.call_count == 0


def test_pool_id_is_sent_in_canonical_form(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.delete(requests_mock.ANY, status_code=204)
        server.bridge_pools.delete("{" + POOL_ID.upper().replace("-", "") + "}")
        assert m.request_history[0].path.endswith(f"/bridge-pools/{POOL_ID}")


def test_client_ids_are_not_required_to_be_uuids(server: TSC.Server) -> None:
    # The documented examples use ids like 12345.
    with requests_mock.mock() as m:
        m.delete(requests_mock.ANY, status_code=204)
        server.bridge_clients.delete("12345")
        assert m.request_history[0].path.endswith("/bridge-clients/12345")


# -- Clients -----------------------------------------------------------------


def test_clients_get(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.get(server.bridge_clients.baseurl, text=CLIENTS.read_text())
        clients = server.bridge_clients.get()
        assert m.request_history[0].qs == {}

    first, second = clients
    assert first.id == CLIENT_ID
    assert first.name == "Bridge-Client-1"
    assert first.status == "ONLINE"
    assert first.version == "2026.3.1"
    assert first.pool_id == POOL_ID
    assert first.owner_email == "alice@example.com"
    assert first.last_status_connected_time is not None
    assert first.last_status_connected_time.year == 2026
    assert second.unassigned is True
    assert second.pool_id is None
    assert second.last_status_connected_time is None


@pytest.mark.parametrize(
    "kwargs, qs",
    [
        ({"pool": POOL_ID}, {"poolid": [POOL_ID]}),
        ({"only_default_pool": True}, {"onlydefaultpool": ["true"]}),
        ({"only_unassigned": True}, {"onlyunassigned": ["true"]}),
    ],
)
def test_clients_get_filters(server: TSC.Server, kwargs, qs) -> None:
    with requests_mock.mock() as m:
        m.get(server.bridge_clients.baseurl, text=CLIENTS.read_text())
        server.bridge_clients.get(**kwargs)
        assert m.request_history[0].qs == qs


def test_clients_get_pool_item(server: TSC.Server) -> None:
    pool = TSC.BridgePoolItem("x")
    pool.id = POOL_ID
    with requests_mock.mock() as m:
        m.get(server.bridge_clients.baseurl, text=CLIENTS.read_text())
        server.bridge_clients.get(pool=pool)
        assert m.request_history[0].qs == {"poolid": [POOL_ID]}


def test_clients_get_rejects_multiple_filters(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        with pytest.raises(ValueError):
            server.bridge_clients.get(pool=POOL_ID, only_unassigned=True)
        assert m.call_count == 0


def test_clients_get_by_id(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.get(f"{server.bridge_clients.baseurl}/{CLIENT_ID}", text=CLIENT.read_text())
        client = server.bridge_clients.get_by_id(CLIENT_ID)

    assert client.id == CLIENT_ID
    assert client.owner_name == "Alice"


def test_clients_move_to_pool(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.patch(f"{server.bridge_clients.baseurl}/{CLIENT_ID}", status_code=204)
        server.bridge_clients.move_to_pool(CLIENT_ID, POOL_ID)
        move = _body(m).find("bridgeClientMoveRequest")

    assert [c.tag for c in move] == ["moveToNamedPool"]
    assert move.find("moveToNamedPool").get("poolId") == POOL_ID


@pytest.mark.parametrize(
    "method, tag",
    [("move_to_default_pool", "moveToDefaultPool"), ("move_to_unassigned", "moveToUnassigned")],
)
def test_clients_move_flags(server: TSC.Server, method: str, tag: str) -> None:
    with requests_mock.mock() as m:
        m.patch(f"{server.bridge_clients.baseurl}/{CLIENT_ID}", status_code=204)
        getattr(server.bridge_clients, method)(CLIENT_ID)
        move = _body(m).find("bridgeClientMoveRequest")

    assert [c.tag for c in move] == [tag]
    assert move.find(tag).text == "true"


def test_clients_delete(server: TSC.Server) -> None:
    client = TSC.BridgeClientItem()
    client.id = CLIENT_ID
    with requests_mock.mock() as m:
        m.delete(f"{server.bridge_clients.baseurl}/{CLIENT_ID}", status_code=204)
        server.bridge_clients.delete(client)
        assert m.call_count == 1


def test_clients_id_guard(server: TSC.Server) -> None:
    with pytest.raises(ValueError):
        server.bridge_clients.delete(TSC.BridgeClientItem())
    with pytest.raises(ValueError):
        server.bridge_clients.get_by_id("")


# -- Domains -----------------------------------------------------------------


def test_domains_get(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.get(server.bridge_domains.baseurl, text=DOMAINS.read_text())
        domains = server.bridge_domains.get()

    assert [(d.name, d.status, d.pool_id) for d in domains] == [
        ("abc.test.com", "BLOCKED", "BLOCKED"),
        ("*.myco.lan", "ALLOWED", "185da21c-1598-4b2f-9137-fa632e935bf1"),
    ]


def test_domains_add(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.post(server.bridge_domains.baseurl)
        server.bridge_domains.add("example.com", POOL_ID)
        elem = _body(m).find("bridgeDomain")

    assert dict(elem.attrib) == {"existingDomainName": "example.com", "newPoolLuid": POOL_ID}


def test_domains_move_accepts_items(server: TSC.Server) -> None:
    pool = TSC.BridgePoolItem("x")
    pool.id = POOL_ID
    with requests_mock.mock() as m:
        m.patch(f"{server.bridge_domains.baseurl}/change-pool-assignment")
        server.bridge_domains.move(TSC.BridgeDomainItem("example.com"), pool)
        elem = _body(m).find("bridgeDomain")

    assert dict(elem.attrib) == {"existingDomainName": "example.com", "newPoolLuid": POOL_ID}


def test_domains_rename(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.patch(f"{server.bridge_domains.baseurl}/update-domain-name")
        server.bridge_domains.rename("old.com", "new.com")
        elem = _body(m).find("bridgeDomain")

    assert dict(elem.attrib) == {"existingDomainName": "old.com", "newDomainName": "new.com"}


@pytest.mark.parametrize("method, flag", [("block", "true"), ("unblock", "false")])
def test_domains_block_unblock(server: TSC.Server, method: str, flag: str) -> None:
    with requests_mock.mock() as m:
        m.patch(f"{server.bridge_domains.baseurl}/block-domain")
        getattr(server.bridge_domains, method)("example.com")
        elem = _body(m).find("bridgeDomain")

    assert dict(elem.attrib) == {"existingDomainName": "example.com", "isBlocked": flag}


def test_domains_remove_is_a_patch(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.patch(f"{server.bridge_domains.baseurl}/remove-domain")
        server.bridge_domains.remove("example.com")
        elem = _body(m).find("bridgeDomain")

    assert dict(elem.attrib) == {"existingDomainName": "example.com"}


def test_domains_validation(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        with pytest.raises(ValueError):
            server.bridge_domains.add("", POOL_ID)
        with pytest.raises(ValueError):
            server.bridge_domains.add("example.com", TSC.BridgePoolItem("no id"))
        with pytest.raises(ValueError):
            server.bridge_domains.rename("a.com", "")
        assert m.call_count == 0


def test_requires_3_28(server: TSC.Server) -> None:
    server.version = "3.27"
    with pytest.raises(EndpointUnavailableError):
        server.bridge_pools.get()
    with pytest.raises(EndpointUnavailableError):
        server.bridge_clients.get()
    with pytest.raises(EndpointUnavailableError):
        server.bridge_domains.get()
