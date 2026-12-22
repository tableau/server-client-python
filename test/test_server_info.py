from pathlib import Path

import pytest
import requests_mock

import tableauserverclient as TSC
from tableauserverclient.server.endpoint.exceptions import NonXMLResponseError

TEST_ASSET_DIR = Path(__file__).parent / "assets"

SERVER_INFO_GET_XML = TEST_ASSET_DIR / "server_info_get.xml"
SERVER_INFO_25_XML = TEST_ASSET_DIR / "server_info_25.xml"
SERVER_INFO_404 = TEST_ASSET_DIR / "server_info_404.xml"
SERVER_INFO_WRONG_SITE = TEST_ASSET_DIR / "server_info_wrong_site.html"


@pytest.fixture(scope="function")
def server():
    """Fixture to create a TSC.Server instance for testing."""
    server = TSC.Server("http://test", False)

    # Fake signin
    server._site_id = "dad65087-b08b-4603-af4e-2887b8aafc67"
    server._auth_token = "j80k54ll2lfMZ0tv97mlPvvSCRyD0DOM"
    server.version = "3.0"

    return server


def test_server_info_get(server: TSC.Server) -> None:
    response_xml = SERVER_INFO_GET_XML.read_text()
    with requests_mock.mock() as m:
        m.get(server.server_info.baseurl, text=response_xml)
        actual = server.server_info.get()

        assert actual is not None
        assert "10.1.0" == actual.product_version
        assert "10100.16.1024.2100" == actual.build_number
        assert "3.10" == actual.rest_api_version


def test_server_info_use_highest_version_upgrades(server: TSC.Server) -> None:
    si_response_xml = SERVER_INFO_GET_XML.read_text()
    with requests_mock.mock() as m:
        m.get(server.server_address + "/api/2.8/serverInfo", text=si_response_xml)
        # Pretend we're old
        server.version = "2.8"
        server.use_server_version()
        # Did we upgrade to 3.10?
        assert server.version == "3.10"


def test_server_use_server_version_flag(server: TSC.Server) -> None:
    # use_server_version=True defers version detection to sign_in, so the
    # version is not updated at construction time
    server = TSC.Server("http://test", use_server_version=True)
    assert server._use_server_version is True
    assert server.version == "3.0"  # still at default until sign_in


def test_server_wrong_site(server: TSC.Server) -> None:
    response = SERVER_INFO_WRONG_SITE.read_text()
    with requests_mock.mock() as m:
        m.get(server.server_info.baseurl, text=response, status_code=404)
        with pytest.raises(NonXMLResponseError):
            server.server_info.get()


def test_use_server_version_server_info_not_found(server: TSC.Server, caplog: pytest.LogCaptureFixture) -> None:
    response_404 = SERVER_INFO_404.read_text()
    with requests_mock.mock() as m:
        m.get(server.server_info.baseurl, text=response_404, status_code=404)
        server.use_server_version()

        # no fallback to the removed legacy /auth?format=xml endpoint
        assert [server.server_info.baseurl] == [r.url for r in m.request_history]

    assert "3.0" == server.version
    assert "Could not get version info from server" in caplog.text


def test_use_server_version_endpoint_unavailable(server: TSC.Server, caplog: pytest.LogCaptureFixture) -> None:
    response_404001 = SERVER_INFO_404.read_text().replace("404003", "404001")
    with requests_mock.mock() as m:
        m.get(server.server_info.baseurl, text=response_404001, status_code=404)
        server.use_server_version()

    assert "3.0" == server.version
    assert any(r.levelname == "WARNING" and "Could not get version info" in r.message for r in caplog.records)
