import json
import warnings
from pathlib import Path
from xml.etree.ElementTree import fromstring

import pytest
import requests_mock

import tableauserverclient as TSC
from tableauserverclient.datetime_helpers import parse_datetime
from tableauserverclient.models.virtual_connection_item import VirtualConnectionItem
from tableauserverclient.server.endpoint.exceptions import MissingRequiredFieldError
from tableauserverclient.server.exceptions import EndpointUnavailableError

ASSET_DIR = Path(__file__).parent / "assets"

VIRTUAL_CONNECTION_ADD_TAGS = ASSET_DIR / "virtual_connection_add_tags.xml"
VIRTUAL_CONNECTION_GET_XML = ASSET_DIR / "virtual_connections_get.xml"
VIRTUAL_CONNECTION_GET_WITH_TAGS_XML = ASSET_DIR / "virtual_connections_get_with_tags.xml"
VIRTUAL_CONNECTION_POPULATE_CONNECTIONS = ASSET_DIR / "virtual_connection_populate_connections.xml"
VIRTUAL_CONNECTION_POPULATE_CONNECTIONS2 = ASSET_DIR / "virtual_connection_populate_connections2.xml"
VC_DB_CONN_UPDATE = ASSET_DIR / "virtual_connection_database_connection_update.xml"
VIRTUAL_CONNECTION_DOWNLOAD = ASSET_DIR / "virtual_connections_download.xml"
VIRTUAL_CONNECTION_DOWNLOAD_WITH_TAGS = ASSET_DIR / "virtual_connections_download_with_tags.xml"
VIRTUAL_CONNECTION_UPDATE = ASSET_DIR / "virtual_connections_update.xml"
VIRTUAL_CONNECTION_REVISIONS = ASSET_DIR / "virtual_connections_revisions.xml"
VIRTUAL_CONNECTION_PUBLISH = ASSET_DIR / "virtual_connections_publish.xml"
ADD_PERMISSIONS = ASSET_DIR / "virtual_connection_add_permissions.xml"


@pytest.fixture(scope="function")
def server():
    """Fixture to create a TSC.Server instance for testing."""
    server = TSC.Server("http://test", False)

    # Fake signin
    server._site_id = "dad65087-b08b-4603-af4e-2887b8aafc67"
    server._auth_token = "j80k54ll2lfMZ0tv97mlPvvSCRyD0DOM"
    server.version = "3.23"

    return server


def test_from_xml(server: TSC.Server) -> None:
    items = VirtualConnectionItem.from_response(VIRTUAL_CONNECTION_GET_XML.read_bytes(), server.namespace)

    assert len(items) == 1
    virtual_connection = items[0]
    assert virtual_connection.created_at == parse_datetime("2024-05-30T09:00:00Z")
    assert not virtual_connection.has_extracts
    assert virtual_connection.id == "8fd7cc02-bb55-4d15-b8b1-9650239efe79"
    assert virtual_connection.is_certified
    assert virtual_connection.name == "vconn"
    assert virtual_connection.updated_at == parse_datetime("2024-06-18T09:00:00Z")
    assert virtual_connection.webpage_url == "https://test/#/site/site-name/virtualconnections/3"
    # Response element carries <tags> since Tableau Server 2026.2 (API 3.29);
    # empty when the VC has no tags.
    assert virtual_connection.tags == set()
    assert virtual_connection._initial_tags == set()


def test_from_xml_populated_tags(server: TSC.Server) -> None:
    """When the response's <tags> element carries <tag label="..."/> children,
    those values populate `tags` and `_initial_tags` so the diff-based
    update_tags mixin can compute changes.
    """
    items = VirtualConnectionItem.from_response(VIRTUAL_CONNECTION_GET_WITH_TAGS_XML.read_bytes(), server.namespace)

    assert len(items) == 2

    with_tags = items[0]
    assert with_tags.name == "vconn_with_tags"
    assert with_tags.tags == {"finance", "certified"}
    assert with_tags._initial_tags == {"finance", "certified"}
    # _initial_tags is a copy: mutating tags after parse doesn't leak back
    with_tags.tags.add("later-added")
    assert with_tags._initial_tags == {"finance", "certified"}

    without_tags = items[1]
    assert without_tags.name == "vconn_no_tags"
    assert without_tags.tags == set()
    assert without_tags._initial_tags == set()


def test_virtual_connection_get(server: TSC.Server) -> None:
    with requests_mock.mock() as m:
        m.get(server.virtual_connections.baseurl, text=VIRTUAL_CONNECTION_GET_XML.read_text())
        items, pagination_item = server.virtual_connections.get()

    assert len(items) == 1
    assert pagination_item.total_available == 1
    assert items[0].name == "vconn"


@pytest.mark.parametrize(
    "populate_connections_xml", [VIRTUAL_CONNECTION_POPULATE_CONNECTIONS, VIRTUAL_CONNECTION_POPULATE_CONNECTIONS2]
)
def test_virtual_connection_populate_connections(server: TSC.Server, populate_connections_xml: Path) -> None:
    vconn = VirtualConnectionItem("vconn")
    vconn._id = "8fd7cc02-bb55-4d15-b8b1-9650239efe79"
    with requests_mock.mock() as m:
        m.get(f"{server.virtual_connections.baseurl}/{vconn.id}/connections", text=populate_connections_xml.read_text())
        vc_out = server.virtual_connections.populate_connections(vconn)
        connection_list = list(vconn.connections)

    assert vc_out is vconn
    assert vc_out._connections is not None

    assert len(connection_list) == 1
    connection = connection_list[0]
    assert connection.id == "37ca6ced-58d7-4dcf-99dc-f0a85223cbef"
    assert connection.connection_type == "postgres"
    assert connection.server_address == "localhost"
    assert connection.server_port == "5432"
    assert connection.username == "pgadmin"


def test_virtual_connection_update_connection_db_connection(server: TSC.Server) -> None:
    vconn = VirtualConnectionItem("vconn")
    vconn._id = "8fd7cc02-bb55-4d15-b8b1-9650239efe79"
    connection = TSC.ConnectionItem()
    connection._id = "37ca6ced-58d7-4dcf-99dc-f0a85223cbef"
    connection.server_address = "localhost"
    connection.server_port = "5432"
    connection.username = "pgadmin"
    connection.password = "password"
    with requests_mock.mock() as m:
        m.put(
            f"{server.virtual_connections.baseurl}/{vconn.id}/connections/{connection.id}/modify",
            text=VC_DB_CONN_UPDATE.read_text(),
        )
        updated_connection = server.virtual_connections.update_connection_db_connection(vconn, connection)

    assert updated_connection.id == "37ca6ced-58d7-4dcf-99dc-f0a85223cbef"
    assert updated_connection.server_address == "localhost"
    assert updated_connection.server_port == "5432"
    assert updated_connection.username == "pgadmin"
    assert updated_connection.password is None


def test_virtual_connection_get_by_id(server: TSC.Server) -> None:
    vconn = VirtualConnectionItem("vconn")
    vconn._id = "8fd7cc02-bb55-4d15-b8b1-9650239efe79"
    with requests_mock.mock() as m:
        m.get(f"{server.virtual_connections.baseurl}/{vconn.id}", text=VIRTUAL_CONNECTION_DOWNLOAD.read_text())
        vconn = server.virtual_connections.get_by_id(vconn)

    assert vconn.content
    assert vconn.created_at is None
    # The server's Get Virtual Connection response omits the `id` attribute on
    # the <virtualConnection> element, but get_by_id stamps it back from the
    # request path so downstream tag/permission calls can find it.
    assert vconn.id == "8fd7cc02-bb55-4d15-b8b1-9650239efe79"
    assert "policyCollection" in vconn.content
    assert "revision" in vconn.content


def test_get_by_id_then_update_tags_sends_the_diff(server: TSC.Server) -> None:
    """A fetched item's tags snapshot feeds update_tags: removing one tag and adding another sends exactly that."""
    server.version = "3.29"
    vconn_id = "8fd7cc02-bb55-4d15-b8b1-9650239efe79"
    base = server.virtual_connections.baseurl
    with requests_mock.mock() as m:
        m.get(f"{base}/{vconn_id}", text=VIRTUAL_CONNECTION_DOWNLOAD_WITH_TAGS.read_text())
        m.put(f"{base}/{vconn_id}/tags", text=VIRTUAL_CONNECTION_ADD_TAGS.read_text())
        m.delete(f"{base}/{vconn_id}/tags/certified", status_code=204)

        vconn = server.virtual_connections.get_by_id(vconn_id)
        assert vconn.tags == {"finance", "certified"}
        vconn.tags.discard("certified")
        vconn.tags.add("archived")
        server.virtual_connections.update_tags(vconn)

        deletes = [r for r in m.request_history if r.method == "DELETE"]
        puts = [r for r in m.request_history if r.method == "PUT"]
        assert [r.url for r in deletes] == [f"{base}/{vconn_id}/tags/certified"]
        assert {tag.get("label") for tag in fromstring(puts[0].text).findall("./tags/tag")} == {"archived"}


def test_get_by_id_without_tags_then_update_tags_refuses(server: TSC.Server) -> None:
    """When the Get response carries no <tags>, update_tags refuses instead of diffing against an empty snapshot."""
    server.version = "3.29"
    vconn_id = "8fd7cc02-bb55-4d15-b8b1-9650239efe79"
    base = server.virtual_connections.baseurl
    with requests_mock.mock() as m:
        m.get(f"{base}/{vconn_id}", text=VIRTUAL_CONNECTION_DOWNLOAD.read_text())
        vconn = server.virtual_connections.get_by_id(vconn_id)
        vconn.tags = {"x"}
        calls_before = m.call_count
        with pytest.raises(ValueError, match="not fetched"):
            server.virtual_connections.update_tags(vconn)
        assert m.call_count == calls_before


def test_virtual_connection_update(server: TSC.Server) -> None:
    vconn = VirtualConnectionItem("vconn")
    vconn._id = "8fd7cc02-bb55-4d15-b8b1-9650239efe79"
    vconn.is_certified = True
    vconn.certification_note = "demo certification note"
    vconn.project_id = "5286d663-8668-4ac2-8c8d-91af7d585f6b"
    vconn.owner_id = "9324cf6b-ba72-4b8e-b895-ac3f28d2f0e0"
    with requests_mock.mock() as m:
        m.put(f"{server.virtual_connections.baseurl}/{vconn.id}", text=VIRTUAL_CONNECTION_UPDATE.read_text())
        vconn = server.virtual_connections.update(vconn)

    assert not vconn.has_extracts
    assert vconn.id is None
    assert vconn.is_certified
    assert vconn.name == "testv1"
    assert vconn.certification_note == "demo certification note"
    assert vconn.project_id == "5286d663-8668-4ac2-8c8d-91af7d585f6b"
    assert vconn.owner_id == "9324cf6b-ba72-4b8e-b895-ac3f28d2f0e0"


def test_virtual_connection_get_revisions(server: TSC.Server) -> None:
    vconn = VirtualConnectionItem("vconn")
    vconn._id = "8fd7cc02-bb55-4d15-b8b1-9650239efe79"
    with requests_mock.mock() as m:
        m.get(
            f"{server.virtual_connections.baseurl}/{vconn.id}/revisions", text=VIRTUAL_CONNECTION_REVISIONS.read_text()
        )
        revisions, pagination_item = server.virtual_connections.get_revisions(vconn)

    assert len(revisions) == 3
    assert pagination_item.total_available == 3
    assert revisions[0].resource_id == vconn.id
    assert revisions[0].resource_name == vconn.name
    assert revisions[0].created_at == parse_datetime("2016-07-26T20:34:56Z")
    assert revisions[0].revision_number == "1"
    assert not revisions[0].current
    assert not revisions[0].deleted
    assert revisions[0].user_name == "Cassie"
    assert revisions[0].user_id == "5de011f8-5aa9-4d5b-b991-f462c8dd6bb7"
    assert revisions[1].resource_id == vconn.id
    assert revisions[1].resource_name == vconn.name
    assert revisions[1].created_at == parse_datetime("2016-07-27T20:34:56Z")
    assert revisions[1].revision_number == "2"
    assert not revisions[1].current
    assert not revisions[1].deleted
    assert revisions[2].resource_id == vconn.id
    assert revisions[2].resource_name == vconn.name
    assert revisions[2].created_at == parse_datetime("2016-07-28T20:34:56Z")
    assert revisions[2].revision_number == "3"
    assert revisions[2].current
    assert not revisions[2].deleted
    assert revisions[2].user_name == "Cassie"
    assert revisions[2].user_id == "5de011f8-5aa9-4d5b-b991-f462c8dd6bb7"


def test_virtual_connection_download_revision(server: TSC.Server) -> None:
    vconn = VirtualConnectionItem("vconn")
    vconn._id = "8fd7cc02-bb55-4d15-b8b1-9650239efe79"
    with requests_mock.mock() as m:
        m.get(
            f"{server.virtual_connections.baseurl}/{vconn.id}/revisions/1", text=VIRTUAL_CONNECTION_DOWNLOAD.read_text()
        )
        content = server.virtual_connections.download_revision(vconn, 1)

    assert content
    assert "policyCollection" in content
    data = json.loads(content)
    assert "policyCollection" in data
    assert "revision" in data


def test_virtual_connection_delete(server: TSC.Server) -> None:
    vconn = VirtualConnectionItem("vconn")
    vconn._id = "8fd7cc02-bb55-4d15-b8b1-9650239efe79"
    with requests_mock.mock() as m:
        m.delete(f"{server.virtual_connections.baseurl}/{vconn.id}")
        server.virtual_connections.delete(vconn)
        server.virtual_connections.delete(vconn.id)

    assert m.call_count == 2


def test_virtual_connection_publish(server: TSC.Server) -> None:
    vconn = VirtualConnectionItem("vconn")
    vconn._id = "8fd7cc02-bb55-4d15-b8b1-9650239efe79"
    vconn.project_id = "9836791c-9468-40f0-b7f3-d10b9562a046"
    vconn.owner_id = "ee8bc9ca-77fe-4ae0-8093-cf77f0ee67a9"
    with requests_mock.mock() as m:
        m.post(
            f"{server.virtual_connections.baseurl}?overwrite=false&publishAsDraft=false",
            text=VIRTUAL_CONNECTION_PUBLISH.read_text(),
        )
        vconn = server.virtual_connections.publish(vconn, '{"test": 0}', mode="CreateNew", publish_as_draft=False)

    assert vconn.name == "vconn_test"
    assert vconn.owner_id == "ee8bc9ca-77fe-4ae0-8093-cf77f0ee67a9"
    assert vconn.project_id == "9836791c-9468-40f0-b7f3-d10b9562a046"
    assert vconn.content
    assert "policyCollection" in vconn.content
    assert "revision" in vconn.content


def test_virtual_connection_publish_draft_overwrite(server: TSC.Server) -> None:
    vconn = VirtualConnectionItem("vconn")
    vconn._id = "8fd7cc02-bb55-4d15-b8b1-9650239efe79"
    vconn.project_id = "9836791c-9468-40f0-b7f3-d10b9562a046"
    vconn.owner_id = "ee8bc9ca-77fe-4ae0-8093-cf77f0ee67a9"
    with requests_mock.mock() as m:
        m.post(
            f"{server.virtual_connections.baseurl}?overwrite=true&publishAsDraft=true",
            text=VIRTUAL_CONNECTION_PUBLISH.read_text(),
        )
        vconn = server.virtual_connections.publish(vconn, '{"test": 0}', mode="Overwrite", publish_as_draft=True)

    assert vconn.name == "vconn_test"
    assert vconn.owner_id == "ee8bc9ca-77fe-4ae0-8093-cf77f0ee67a9"
    assert vconn.project_id == "9836791c-9468-40f0-b7f3-d10b9562a046"
    assert vconn.content
    assert "policyCollection" in vconn.content
    assert "revision" in vconn.content


def test_update_tags_diff_round_trip(server: TSC.Server) -> None:
    """Diff-based update_tags computes add-set / remove-set from the item's
    tags and _initial_tags and issues the right PUT / DELETE calls.

    Simulates: server returned {a,b,c,d} at fetch time; caller mutated to
    {a,c,e}. Expected calls: PUT /tags with {e} (the add-set, per
    TaggingMixin.update_tags diff), DELETE /tags/b, DELETE /tags/d.
    """
    server.version = "3.29"  # update_tags requires 3.29 (see @api decorator)
    vconn_id = "8fd7cc02-bb55-4d15-b8b1-9650239efe79"
    tags_url = f"{server.virtual_connections.baseurl}/{vconn_id}/tags"
    add_tags_response = VIRTUAL_CONNECTION_ADD_TAGS.read_text()
    with requests_mock.mock() as m:
        m.put(tags_url, text=add_tags_response)
        m.delete(f"{tags_url}/b", status_code=204)
        m.delete(f"{tags_url}/d", status_code=204)

        vconn = VirtualConnectionItem("vconn")
        vconn._id = vconn_id
        vconn._initial_tags = {"a", "b", "c", "d"}
        vconn.tags = {"a", "c", "e"}
        server.virtual_connections.update_tags(vconn)

        # add PUT + 2 deletes = 3 calls
        assert m.call_count == 3, m.request_history

        # TaggingMixin.update_tags does DELETEs first, then PUT for the
        # add-set. Assert the two DELETEs target /tags/b and /tags/d
        # (set-iteration order isn't guaranteed, so compare as a set)
        # and the PUT is last.
        delete_calls = [r for r in m.request_history if r.method == "DELETE"]
        put_calls = [r for r in m.request_history if r.method == "PUT"]
        assert len(delete_calls) == 2
        assert len(put_calls) == 1
        assert {r.url for r in delete_calls} == {f"{tags_url}/b", f"{tags_url}/d"}
        assert m.request_history[-1].method == "PUT"
        assert m.request_history[-1].url == tags_url

        # The PUT body must carry exactly the add-set {"e"}. This is the
        # test that catches the class of regression Copilot flagged as a
        # docstring lie ("PUT with {a,c,e}") -- if update_tags started
        # sending the full target set instead of the diff, or dropped the
        # add-set entirely, the labels below would change.
        put_body = put_calls[0].text
        assert put_body is not None
        root = fromstring(put_body)
        # <tsRequest><tags><tag label="..."/>...</tags></tsRequest> - no namespace
        labels = {tag.get("label") for tag in root.findall("./tags/tag")}
        assert labels == {"e"}, put_body


def test_from_xml_without_tags_element_leaves_initial_tags_unset(server: TSC.Server) -> None:
    xml = (
        b'<tsResponse xmlns="http://tableau.com/api"><virtualConnection name="vc" id="abc">'
        b"<content>{}</content></virtualConnection></tsResponse>"
    )
    vconn = VirtualConnectionItem.from_response(xml, server.namespace)[0]
    assert vconn.tags == set()
    assert vconn._initial_tags is None


def test_from_xml_ignores_nested_tags_element(server: TSC.Server) -> None:
    xml = (
        b'<tsResponse xmlns="http://tableau.com/api"><virtualConnection name="vc" id="abc">'
        b'<owner id="o"><tags><tag label="x"/></tags></owner></virtualConnection></tsResponse>'
    )
    vconn = VirtualConnectionItem.from_response(xml, server.namespace)[0]
    assert vconn._initial_tags is None


def test_update_tags_requires_fetched_tags(server: TSC.Server) -> None:
    server.version = "3.29"
    vconn = VirtualConnectionItem("vconn")
    vconn._id = "8fd7cc02-bb55-4d15-b8b1-9650239efe79"
    vconn.tags = {"a"}
    with requests_mock.mock() as m:
        with pytest.raises(ValueError, match="not fetched"):
            server.virtual_connections.update_tags(vconn)
        assert m.call_count == 0


def test_update_tags_requires_id(server: TSC.Server) -> None:
    server.version = "3.29"
    vconn = VirtualConnectionItem("vconn")
    vconn._initial_tags = set()
    with pytest.raises(ValueError, match="no id"):
        server.virtual_connections.update_tags(vconn)


def test_update_tags_unsupported_below_3_29(server: TSC.Server) -> None:
    server.version = "3.28"
    vconn = VirtualConnectionItem("vconn")
    vconn._id = "8fd7cc02-bb55-4d15-b8b1-9650239efe79"
    vconn._initial_tags = set()
    with pytest.raises(EndpointUnavailableError):
        server.virtual_connections.update_tags(vconn)


@pytest.mark.parametrize(
    "call",
    [
        lambda ep, vc: ep.delete(vc),
        lambda ep, vc: ep.update(vc),
        lambda ep, vc: ep.get_revisions(vc),
        lambda ep, vc: ep.download_revision(vc, 1),
        lambda ep, vc: ep.update_connection_db_connection(vc, TSC.ConnectionItem()),
        lambda ep, vc: ep.get_by_id(vc),
    ],
)
def test_item_without_id_raises_before_request(server: TSC.Server, call) -> None:
    with requests_mock.mock() as m:
        with pytest.raises(ValueError, match="no id"):
            call(server.virtual_connections, VirtualConnectionItem("vconn"))
        assert m.call_count == 0


@pytest.fixture
def vc_with_id() -> VirtualConnectionItem:
    vc = TSC.VirtualConnectionItem("test")
    vc._id = "21778de4-b7b9-44bc-a599-1506a2639ace"
    return vc


@pytest.fixture
def perm_rule() -> TSC.PermissionsRule:
    bob = TSC.UserItem.as_reference("7c37ee24-c4b1-42b6-a154-eaeab7ee330a")
    return TSC.PermissionsRule(bob, {"Write": "Allow"})


def _mock_permissions(m, server: TSC.Server, vc: VirtualConnectionItem) -> None:
    perms_url = server.virtual_connections.baseurl + f"/{vc.id}/permissions"
    m.put(perms_url, text=ADD_PERMISSIONS.read_text())
    m.get(perms_url, text=ADD_PERMISSIONS.read_text())
    m.delete(requests_mock.ANY, status_code=204)


# (method name, old keyword -> argument key, new keyword -> argument key)
LEGACY_CALLS = [
    ("populate_permissions", {"item": "vc"}, {"virtual_connection": "vc"}),
    ("add_permissions", {"resource": "vc"}, {"virtual_connection": "vc"}),
    (
        "delete_permission",
        {"item": "vc", "capability_item": "rule"},
        {"virtual_connection": "vc", "permission_rule": "rule"},
    ),
]


def _kwargs(spec: dict, vc, rule) -> dict:
    values = {"vc": vc, "rule": rule}
    out = {key: values[val] for key, val in spec.items()}
    return out


@pytest.mark.parametrize("method, old, new", LEGACY_CALLS, ids=[c[0] for c in LEGACY_CALLS])
def test_legacy_permission_keywords_still_work(server: TSC.Server, vc_with_id, perm_rule, method, old, new) -> None:
    extra = {"rules": [perm_rule]} if method == "add_permissions" else {}
    with requests_mock.mock() as m:
        _mock_permissions(m, server, vc_with_id)
        with pytest.warns(DeprecationWarning, match="is deprecated") as w:
            getattr(server.virtual_connections, method)(**_kwargs(old, vc_with_id, perm_rule), **extra)
        assert len(w) == len(old)
        assert all(rec.filename == __file__ for rec in w)
        if method == "populate_permissions":
            assert vc_with_id.permissions
        else:
            assert m.call_count == 1


@pytest.mark.parametrize("method, old, new", LEGACY_CALLS, ids=[c[0] for c in LEGACY_CALLS])
def test_new_permission_keywords_do_not_warn(server: TSC.Server, vc_with_id, perm_rule, method, old, new) -> None:
    extra = {"rules": [perm_rule]} if method == "add_permissions" else {}
    with requests_mock.mock() as m:
        _mock_permissions(m, server, vc_with_id)
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            getattr(server.virtual_connections, method)(**_kwargs(new, vc_with_id, perm_rule), **extra)


@pytest.mark.parametrize("method, old, new", LEGACY_CALLS, ids=[c[0] for c in LEGACY_CALLS])
def test_old_and_new_permission_keyword_together_raise_type_error(
    server: TSC.Server, vc_with_id, perm_rule, method, old, new
) -> None:
    extra = {"rules": [perm_rule]} if method == "add_permissions" else {}
    if method == "delete_permission":
        extra = {"permission_rule": perm_rule}
    with requests_mock.mock() as m:
        with pytest.raises(TypeError, match="got both"):
            getattr(server.virtual_connections, method)(
                virtual_connection=vc_with_id, **{next(iter(old)): vc_with_id}, **extra
            )
        assert m.call_count == 0


@pytest.mark.parametrize(
    "kwargs_names, deprecated_count",
    [
        ({"item": "vc", "permission_rule": "rule"}, 1),
        ({"virtual_connection": "vc", "capability_item": "rule"}, 1),
        ({"item": "vc", "capability_item": "rule"}, 2),
    ],
)
def test_delete_permission_mixed_old_and_new_keywords(
    server: TSC.Server, vc_with_id, perm_rule, kwargs_names, deprecated_count
) -> None:
    with requests_mock.mock() as m:
        _mock_permissions(m, server, vc_with_id)
        with pytest.warns(DeprecationWarning) as w:
            server.virtual_connections.delete_permission(**_kwargs(kwargs_names, vc_with_id, perm_rule))
        assert len(w) == deprecated_count
        assert all(rec.filename == __file__ for rec in w)
        assert m.call_count == 1


@pytest.mark.parametrize(
    "call",
    [
        lambda ep, vc, rule: ep.populate_connections(vc),
        lambda ep, vc, rule: ep.add_permissions(vc, [rule]),
        lambda ep, vc, rule: ep.delete_permission(vc, rule),
    ],
    ids=["populate_connections", "add_permissions", "delete_permission"],
)
class TestGuardedMethodsRequireId:
    def test_item_without_id_raises_before_request(self, server: TSC.Server, perm_rule, call) -> None:
        with requests_mock.mock() as m:
            with pytest.raises(ValueError, match="no id"):
                call(server.virtual_connections, VirtualConnectionItem("vconn"), perm_rule)
            assert m.call_count == 0

    def test_none_raises_value_error(self, server: TSC.Server, perm_rule, call) -> None:
        with requests_mock.mock() as m:
            with pytest.raises(ValueError, match="VirtualConnectionItem"):
                call(server.virtual_connections, None, perm_rule)
            assert m.call_count == 0

    def test_id_string_raises_value_error(self, server: TSC.Server, perm_rule, call) -> None:
        with requests_mock.mock() as m:
            with pytest.raises(ValueError, match="Expected a VirtualConnectionItem, got str"):
                call(server.virtual_connections, "21778de4-b7b9-44bc-a599-1506a2639ace", perm_rule)
            assert m.call_count == 0


def test_populate_permissions_without_id_raises_missing_required_field(server: TSC.Server) -> None:
    """populate_permissions keeps the shared permissions endpoint's error for an item with no id."""
    with requests_mock.mock() as m:
        with pytest.raises(MissingRequiredFieldError):
            server.virtual_connections.populate_permissions(VirtualConnectionItem("vconn"))
        assert m.call_count == 0


def test_populate_connections_without_id_does_not_install_fetcher(server: TSC.Server) -> None:
    vconn = VirtualConnectionItem("vconn")
    with pytest.raises(ValueError, match="no id"):
        server.virtual_connections.populate_connections(vconn)
    assert vconn._connections is None


def test_add_permissions(server: TSC.Server) -> None:
    response_xml = ADD_PERMISSIONS.read_text()

    single_virtual_connection = TSC.VirtualConnectionItem("test")
    single_virtual_connection._id = "21778de4-b7b9-44bc-a599-1506a2639ace"

    bob = TSC.UserItem.as_reference("7c37ee24-c4b1-42b6-a154-eaeab7ee330a")
    group_of_people = TSC.GroupItem.as_reference("5e5e1978-71fa-11e4-87dd-7382f5c437af")

    new_permissions = [
        TSC.PermissionsRule(bob, {"Write": "Allow"}),
        TSC.PermissionsRule(group_of_people, {"Read": "Deny"}),
    ]

    with requests_mock.mock() as m:
        m.put(
            server.virtual_connections.baseurl + "/21778de4-b7b9-44bc-a599-1506a2639ace/permissions", text=response_xml
        )
        permissions = server.virtual_connections.add_permissions(single_virtual_connection, new_permissions)

    assert permissions[0].grantee.tag_name == "group"
    assert permissions[0].grantee.id == "5e5e1978-71fa-11e4-87dd-7382f5c437af"
    assert permissions[0].capabilities == {TSC.Permission.Capability.Read: TSC.Permission.Mode.Deny}

    assert permissions[1].grantee.tag_name == "user"
    assert permissions[1].grantee.id == "7c37ee24-c4b1-42b6-a154-eaeab7ee330a"
    assert permissions[1].capabilities == {TSC.Permission.Capability.Write: TSC.Permission.Mode.Allow}
