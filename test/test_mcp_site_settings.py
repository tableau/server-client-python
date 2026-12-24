import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import requests_mock

import tableauserverclient as TSC
from tableauserverclient.server.exceptions import EndpointUnavailableError

assets = Path(__file__).parent / "assets"
MCP_SETTINGS_GET = assets / "mcp_site_settings_get.xml"
MCP_SETTINGS_GET_EMPTY = assets / "mcp_site_settings_get_empty.xml"
MCP_SETTINGS_CREATE = assets / "mcp_site_settings_create.xml"
MCP_SETTINGS_UPDATE = assets / "mcp_site_settings_update.xml"


@pytest.fixture(scope="function")
def server() -> TSC.Server:
    """Fixture to create a TSC.Server instance for testing."""
    server = TSC.Server("http://test", False)

    # Fake signin
    server._site_id = "dad65087-b08b-4603-af4e-2887b8aafc67"
    server._auth_token = "j80k54ll2lfMZ0tv97mlPvvSCRyD0DOM"
    server.version = "3.29"

    return server


class TestMcpSiteSettingsModel:
    """Tests for the McpSiteSettingsItem model dict-like interface."""

    def test_init_empty(self):
        settings = TSC.McpSiteSettingsItem()
        assert len(settings) == 0
        assert list(settings.keys()) == []

    def test_init_with_dict(self):
        settings = TSC.McpSiteSettingsItem({"KEY1": "val1", "KEY2": "val2"})
        assert len(settings) == 2
        assert settings["KEY1"] == "val1"
        assert settings["KEY2"] == "val2"

    def test_setitem_getitem(self):
        settings = TSC.McpSiteSettingsItem()
        settings["INCLUDE_TOOLS"] = "datasource"
        assert settings["INCLUDE_TOOLS"] == "datasource"

    def test_contains(self):
        settings = TSC.McpSiteSettingsItem({"KEY1": "val1"})
        assert "KEY1" in settings
        assert "MISSING" not in settings

    def test_delitem(self):
        settings = TSC.McpSiteSettingsItem({"KEY1": "val1", "KEY2": "val2"})
        del settings["KEY1"]
        assert "KEY1" not in settings
        assert len(settings) == 1
        assert "KEY1" in settings.keys_to_remove

    def test_delitem_missing_raises(self):
        settings = TSC.McpSiteSettingsItem()
        with pytest.raises(KeyError):
            del settings["MISSING"]

    def test_getitem_missing_raises(self):
        settings = TSC.McpSiteSettingsItem()
        with pytest.raises(KeyError):
            _ = settings["MISSING"]

    def test_iter(self):
        settings = TSC.McpSiteSettingsItem({"A": "1", "B": "2"})
        assert set(settings) == {"A", "B"}

    def test_len(self):
        settings = TSC.McpSiteSettingsItem({"A": "1", "B": "2", "C": "3"})
        assert len(settings) == 3

    def test_keys_values_items(self):
        settings = TSC.McpSiteSettingsItem({"A": "1", "B": "2"})
        assert set(settings.keys()) == {"A", "B"}
        assert set(settings.values()) == {"1", "2"}
        assert set(settings.items()) == {("A", "1"), ("B", "2")}

    def test_get_existing(self):
        settings = TSC.McpSiteSettingsItem({"KEY1": "val1"})
        assert settings.get("KEY1") == "val1"

    def test_get_missing_returns_default(self):
        settings = TSC.McpSiteSettingsItem()
        assert settings.get("MISSING") is None
        assert settings.get("MISSING", "fallback") == "fallback"

    def test_mark_for_removal(self):
        settings = TSC.McpSiteSettingsItem({"KEY1": "val1", "KEY2": "val2"})
        settings.mark_for_removal("KEY1")
        assert "KEY1" not in settings
        assert len(settings) == 1
        assert "KEY1" in settings.keys_to_remove

    def test_mark_for_removal_nonexistent_key(self):
        settings = TSC.McpSiteSettingsItem()
        settings.mark_for_removal("GHOST")
        assert "GHOST" in settings.keys_to_remove
        assert len(settings) == 0

    def test_setitem_unmarks_removal(self):
        settings = TSC.McpSiteSettingsItem()
        settings.mark_for_removal("KEY1")
        assert "KEY1" in settings.keys_to_remove
        settings["KEY1"] = "new_value"
        assert "KEY1" not in settings.keys_to_remove
        assert settings["KEY1"] == "new_value"

    def test_repr(self):
        settings = TSC.McpSiteSettingsItem({"A": "1"})
        assert "McpSiteSettingsItem" in repr(settings)
        assert "'A'" in repr(settings)

    def test_repr_shows_pending_removals(self):
        settings = TSC.McpSiteSettingsItem()
        settings.mark_for_removal("INCLUDE_TOOLS")
        assert "keys_to_remove=['INCLUDE_TOOLS']" in repr(settings)

    def test_from_response_missing_mcp_site_settings_raises(self, server: TSC.Server):
        response = b'<tsResponse xmlns="http://tableau.com/api"/>'
        with pytest.raises(ValueError, match="Missing mcpSiteSettings"):
            TSC.McpSiteSettingsItem.from_response(response, server.namespace)


class TestMcpSiteSettingsEndpoint:
    """Tests for the McpSiteSettings endpoint HTTP operations."""

    def test_get(self, server: TSC.Server) -> None:
        with requests_mock.mock() as m:
            m.get(server.mcp_site_settings.baseurl, text=MCP_SETTINGS_GET.read_text())
            settings = server.mcp_site_settings.get()

            assert m.last_request.method == "GET"
            assert m.last_request.url == server.mcp_site_settings.baseurl

        assert len(settings) == 3
        assert settings["INCLUDE_TOOLS"] == "datasource"
        assert settings["MAX_RESULT_LIMIT"] == "100"
        assert settings["DISABLE_METADATA_API_REQUESTS"] == "true"

    def test_get_empty(self, server: TSC.Server) -> None:
        with requests_mock.mock() as m:
            m.get(server.mcp_site_settings.baseurl, text=MCP_SETTINGS_GET_EMPTY.read_text())
            settings = server.mcp_site_settings.get()

        assert len(settings) == 0

    def test_create(self, server: TSC.Server) -> None:
        settings = TSC.McpSiteSettingsItem()
        settings["INCLUDE_TOOLS"] = "datasource"
        settings["MAX_RESULT_LIMIT"] = "100"

        with requests_mock.mock() as m:
            m.post(server.mcp_site_settings.baseurl, text=MCP_SETTINGS_CREATE.read_text())
            result = server.mcp_site_settings.create(settings)

            assert m.last_request.method == "POST"
            assert m.last_request.url == server.mcp_site_settings.baseurl
            assert m.last_request.headers["content-type"] == "text/xml"

        assert result["INCLUDE_TOOLS"] == "datasource"
        assert result["MAX_RESULT_LIMIT"] == "100"

        # Verify the exact REST API key/value element hierarchy.
        request_body = m.last_request.body
        request_xml = ET.fromstring(request_body)
        settings_elements = request_xml.findall("./mcpSiteSettings/settings")
        assert [(element.findtext("key"), element.findtext("value")) for element in settings_elements] == [
            ("INCLUDE_TOOLS", "datasource"),
            ("MAX_RESULT_LIMIT", "100"),
        ]

    def test_create_empty_raises(self, server: TSC.Server) -> None:
        settings = TSC.McpSiteSettingsItem()
        with pytest.raises(ValueError, match="empty"):
            server.mcp_site_settings.create(settings)

    def test_update(self, server: TSC.Server) -> None:
        settings = TSC.McpSiteSettingsItem()
        settings["MAX_RESULT_LIMIT"] = "200"

        with requests_mock.mock() as m:
            m.put(server.mcp_site_settings.baseurl, text=MCP_SETTINGS_UPDATE.read_text())
            result = server.mcp_site_settings.update(settings)

            assert m.last_request.method == "PUT"
            assert m.last_request.url == server.mcp_site_settings.baseurl
            assert m.last_request.headers["content-type"] == "text/xml"

        assert result["MAX_RESULT_LIMIT"] == "200"
        assert result["DISABLE_METADATA_API_REQUESTS"] == "true"
        assert "INCLUDE_TOOLS" not in result

    def test_update_with_removal(self, server: TSC.Server) -> None:
        settings = TSC.McpSiteSettingsItem({"INCLUDE_TOOLS": "datasource"})
        settings["MAX_RESULT_LIMIT"] = "200"
        del settings["INCLUDE_TOOLS"]

        with requests_mock.mock() as m:
            m.put(server.mcp_site_settings.baseurl, text=MCP_SETTINGS_UPDATE.read_text())
            result = server.mcp_site_settings.update(settings)

        # Verify a removal has a key child and no value child.
        request_body = m.last_request.body
        request_xml = ET.fromstring(request_body)
        settings_elements = request_xml.findall("./mcpSiteSettings/settings")
        keys_with_values = [e for e in settings_elements if e.find("value") is not None]
        keys_without_values = [e for e in settings_elements if e.find("value") is None]
        assert len(keys_with_values) == 1
        assert keys_with_values[0].findtext("key") == "MAX_RESULT_LIMIT"
        assert keys_with_values[0].findtext("value") == "200"
        assert len(keys_without_values) == 1
        assert keys_without_values[0].findtext("key") == "INCLUDE_TOOLS"

    def test_update_removal_only(self, server: TSC.Server) -> None:
        settings = TSC.McpSiteSettingsItem()
        settings.mark_for_removal("INCLUDE_TOOLS")

        with requests_mock.mock() as m:
            m.put(server.mcp_site_settings.baseurl, text=MCP_SETTINGS_GET_EMPTY.read_text())
            result = server.mcp_site_settings.update(settings)

        (entry,) = ET.fromstring(m.last_request.body).findall("./mcpSiteSettings/settings")
        assert entry.findtext("key") == "INCLUDE_TOOLS"
        assert entry.find("value") is None
        assert len(result) == 0

    def test_update_empty_string_preserves_override(self, server: TSC.Server) -> None:
        settings = TSC.McpSiteSettingsItem({"MAX_RESULT_LIMIT": ""})
        response = (
            '<tsResponse xmlns="http://tableau.com/api"><mcpSiteSettings>'
            "<settings><key>MAX_RESULT_LIMIT</key><value /></settings>"
            "</mcpSiteSettings></tsResponse>"
        )
        with requests_mock.mock() as m:
            m.put(server.mcp_site_settings.baseurl, text=response)
            result = server.mcp_site_settings.update(settings)

        (entry,) = ET.fromstring(m.last_request.body).findall("./mcpSiteSettings/settings")
        assert entry.findtext("key") == "MAX_RESULT_LIMIT"
        assert entry.findtext("value") == ""
        assert result["MAX_RESULT_LIMIT"] == ""

    def test_update_empty_raises(self, server: TSC.Server) -> None:
        settings = TSC.McpSiteSettingsItem()
        with pytest.raises(ValueError, match="no changes"):
            server.mcp_site_settings.update(settings)

    def test_baseurl(self, server: TSC.Server) -> None:
        expected = f"{server.baseurl}/sites/{server.site_id}/settings/mcp"
        assert server.mcp_site_settings.baseurl == expected

    @pytest.mark.parametrize("operation", ["get", "create", "update"])
    def test_requires_api_version_3_29(self, server: TSC.Server, operation: str) -> None:
        server.version = "3.28"
        settings = TSC.McpSiteSettingsItem({"KEY": "value"})

        with pytest.raises(EndpointUnavailableError):
            if operation == "get":
                server.mcp_site_settings.get()
            elif operation == "create":
                server.mcp_site_settings.create(settings)
            else:
                server.mcp_site_settings.update(settings)
