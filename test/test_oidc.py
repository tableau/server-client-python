import requests_mock
from pathlib import Path

from defusedxml.ElementTree import fromstring
import pytest

import tableauserverclient as TSC

assets = Path(__file__).parent / "assets"
OIDC_GET = assets / "oidc_get.xml"
OIDC_GET_BY_ID = assets / "oidc_get_by_id.xml"
OIDC_UPDATE = assets / "oidc_update.xml"
OIDC_CREATE = assets / "oidc_create.xml"

# The attributes for the values that test_oidc_update and test_oidc_create set
REQUEST_ATTRIBUTES = {
    "idpConfigurationName": "GoogleOIDC",
    "enabled": "true",
    "clientId": "ICcGeDt3XHwzZ1D0nCZt",
    "clientSecret": "omit",
    "authorizationEndpoint": "https://myidp.com/oauth2/v1/authorize",
    "tokenEndpoint": "https://myidp.com/oauth2/v1/token",
    "userinfoEndpoint": "https://myidp.com/oauth2/v1/userinfo",
    "jwksUri": "https://myidp.com/oauth2/v1/keys",
    "allowEmbeddedAuthentication": "false",
    "useFullName": "false",
}


@pytest.fixture(scope="function")
def server():
    """Fixture to create a TSC.Server instance for testing."""
    server = TSC.Server("http://test", False)

    # Fake signin
    server._site_id = "dad65087-b08b-4603-af4e-2887b8aafc67"
    server._auth_token = "j80k54ll2lfMZ0tv97mlPvvSCRyD0DOM"
    server.version = "3.24"

    return server


def request_attributes(body: bytes) -> dict[str, str]:
    element = fromstring(body).find("siteOIDCConfiguration")
    assert element is not None
    return dict(element.attrib)


def test_oidc_get_by_id(server: TSC.Server) -> None:
    luid = "6561daa3-20e8-407f-ba09-709b178c0b4a"
    with requests_mock.mock() as m:
        m.get(f"{server.oidc.baseurl}?idpConfigurationId={luid}", text=OIDC_GET.read_text())
        oidc = server.oidc.get_by_id(luid)

    assert oidc.enabled is True
    assert (
        oidc.test_login_url
        == "https://sso.online.tableau.com/public/testLogin?alias=8a04d825-e5d4-408f-bbc2-1042b8bb4818&authSetting=OIDC&idpConfigurationId=78c985b4-5494-4436-bcee-f595e287ba4a"
    )
    assert oidc.known_provider_alias == "Google"
    assert oidc.allow_embedded_authentication is False
    assert oidc.use_full_name is False
    assert oidc.idp_configuration_name == "GoogleOIDC"
    assert oidc.idp_configuration_id == "78c985b4-5494-4436-bcee-f595e287ba4a"
    assert oidc.client_id == "ICcGeDt3XHwzZ1D0nCZt"
    assert oidc.client_secret == "omit"
    assert oidc.authorization_endpoint == "https://myidp.com/oauth2/v1/authorize"
    assert oidc.token_endpoint == "https://myidp.com/oauth2/v1/token"
    assert oidc.userinfo_endpoint == "https://myidp.com/oauth2/v1/userinfo"
    assert oidc.jwks_uri == "https://myidp.com/oauth2/v1/keys"
    assert oidc.end_session_endpoint == "https://myidp.com/oauth2/v1/logout"
    assert oidc.custom_scope == "openid, email, profile"
    assert oidc.prompt == "login,consent"
    assert oidc.client_authentication == "client_secret_basic"
    assert oidc.essential_acr_values == "phr"
    assert oidc.email_mapping == "email"
    assert oidc.first_name_mapping == "given_name"
    assert oidc.last_name_mapping == "family_name"
    assert oidc.full_name_mapping == "name"


def test_oidc_delete(server: TSC.Server) -> None:
    luid = "6561daa3-20e8-407f-ba09-709b178c0b4a"
    with requests_mock.mock() as m:
        m.put(f"{server.baseurl}/sites/{server.site_id}/disable-site-oidc-configuration")
        server.oidc.delete_configuration(luid)
        history = m.request_history[0]

    assert "idpconfigurationid" in history.qs
    assert history.qs["idpconfigurationid"][0] == luid


def test_oidc_update(server: TSC.Server) -> None:
    luid = "6561daa3-20e8-407f-ba09-709b178c0b4a"
    oidc = TSC.SiteOIDCConfiguration()
    oidc.idp_configuration_id = luid

    # Only include the required fields for updates
    oidc.enabled = True
    oidc.idp_configuration_name = "GoogleOIDC"
    oidc.client_id = "ICcGeDt3XHwzZ1D0nCZt"
    oidc.client_secret = "omit"
    oidc.authorization_endpoint = "https://myidp.com/oauth2/v1/authorize"
    oidc.token_endpoint = "https://myidp.com/oauth2/v1/token"
    oidc.userinfo_endpoint = "https://myidp.com/oauth2/v1/userinfo"
    oidc.jwks_uri = "https://myidp.com/oauth2/v1/keys"

    with requests_mock.mock() as m:
        m.put(server.oidc.baseurl, text=OIDC_UPDATE.read_text())
        oidc = server.oidc.update(oidc)

    assert request_attributes(m.last_request.body) == {"idpConfigurationId": luid, **REQUEST_ATTRIBUTES}
    assert oidc.enabled is True
    assert (
        oidc.test_login_url
        == "https://sso.online.tableau.com/public/testLogin?alias=8a04d825-e5d4-408f-bbc2-1042b8bb4818&authSetting=OIDC&idpConfigurationId=78c985b4-5494-4436-bcee-f595e287ba4a"
    )
    assert oidc.known_provider_alias == "Google"
    assert oidc.allow_embedded_authentication is False
    assert oidc.use_full_name is False
    assert oidc.idp_configuration_name == "GoogleOIDC"
    assert oidc.idp_configuration_id == "78c985b4-5494-4436-bcee-f595e287ba4a"
    assert oidc.client_id == "ICcGeDt3XHwzZ1D0nCZt"
    assert oidc.client_secret == "omit"
    assert oidc.authorization_endpoint == "https://myidp.com/oauth2/v1/authorize"
    assert oidc.token_endpoint == "https://myidp.com/oauth2/v1/token"
    assert oidc.userinfo_endpoint == "https://myidp.com/oauth2/v1/userinfo"
    assert oidc.jwks_uri == "https://myidp.com/oauth2/v1/keys"
    assert oidc.end_session_endpoint == "https://myidp.com/oauth2/v1/logout"
    assert oidc.custom_scope == "openid, email, profile"
    assert oidc.prompt == "login,consent"
    assert oidc.client_authentication == "client_secret_basic"
    assert oidc.essential_acr_values == "phr"
    assert oidc.email_mapping == "email"
    assert oidc.first_name_mapping == "given_name"
    assert oidc.last_name_mapping == "family_name"
    assert oidc.full_name_mapping == "name"


def test_oidc_create(server: TSC.Server) -> None:
    oidc = TSC.SiteOIDCConfiguration()

    # Only include the required fields for creation
    oidc.enabled = True
    oidc.idp_configuration_name = "GoogleOIDC"
    oidc.client_id = "ICcGeDt3XHwzZ1D0nCZt"
    oidc.client_secret = "omit"
    oidc.authorization_endpoint = "https://myidp.com/oauth2/v1/authorize"
    oidc.token_endpoint = "https://myidp.com/oauth2/v1/token"
    oidc.userinfo_endpoint = "https://myidp.com/oauth2/v1/userinfo"
    oidc.jwks_uri = "https://myidp.com/oauth2/v1/keys"

    with requests_mock.mock() as m:
        m.put(server.oidc.baseurl, text=OIDC_CREATE.read_text())
        oidc = server.oidc.create(oidc)

    assert request_attributes(m.last_request.body) == REQUEST_ATTRIBUTES
    assert oidc.enabled is True
    assert (
        oidc.test_login_url
        == "https://sso.online.tableau.com/public/testLogin?alias=8a04d825-e5d4-408f-bbc2-1042b8bb4818&authSetting=OIDC&idpConfigurationId=78c985b4-5494-4436-bcee-f595e287ba4a"
    )
    assert oidc.known_provider_alias == "Google"
    assert oidc.allow_embedded_authentication is False
    assert oidc.use_full_name is False
    assert oidc.idp_configuration_name == "GoogleOIDC"
    assert oidc.idp_configuration_id == "78c985b4-5494-4436-bcee-f595e287ba4a"
    assert oidc.client_id == "ICcGeDt3XHwzZ1D0nCZt"
    assert oidc.client_secret == "omit"
    assert oidc.authorization_endpoint == "https://myidp.com/oauth2/v1/authorize"
    assert oidc.token_endpoint == "https://myidp.com/oauth2/v1/token"
    assert oidc.userinfo_endpoint == "https://myidp.com/oauth2/v1/userinfo"
    assert oidc.jwks_uri == "https://myidp.com/oauth2/v1/keys"
    assert oidc.end_session_endpoint == "https://myidp.com/oauth2/v1/logout"
    assert oidc.custom_scope == "openid, email, profile"
    assert oidc.prompt == "login,consent"
    assert oidc.client_authentication == "client_secret_basic"
    assert oidc.essential_acr_values == "phr"
    assert oidc.email_mapping == "email"
    assert oidc.first_name_mapping == "given_name"
    assert oidc.last_name_mapping == "family_name"
    assert oidc.full_name_mapping == "name"


def test_oidc_update_sends_all_fetched_values(server: TSC.Server) -> None:
    """Partial updates are not supported, so a value that is left out would be lost."""
    luid = "78c985b4-5494-4436-bcee-f595e287ba4a"
    with requests_mock.mock() as m:
        m.get(f"{server.oidc.baseurl}?idpConfigurationId={luid}", text=OIDC_GET.read_text())
        m.put(server.oidc.baseurl, text=OIDC_UPDATE.read_text())
        server.oidc.update(server.oidc.get_by_id(luid))

    fetched = fromstring(OIDC_GET.read_text()).find("{http://tableau.com/api}siteOIDCConfiguration")
    assert fetched is not None
    read_only = {"testLoginUrl", "knownProviderAlias"}
    expected = {name: value for name, value in fetched.attrib.items() if name not in read_only}
    assert request_attributes(m.last_request.body) == expected
