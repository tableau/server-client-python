"""Tests for manual redirect handling in Endpoint._make_request.

`requests` follows 301/302/303 by converting POST to GET (dropping the body).
We disable auto-redirect and re-issue the same method ourselves inside
`Endpoint._make_request`. These tests drive real endpoint calls (sign_in,
workbooks.get, etc.) through a `requests_mock` transport, so they exercise
the same code path production traffic takes -- not the helper in isolation.
"""

import logging
from pathlib import Path

import pytest
import requests
import requests_mock

import tableauserverclient as TSC
from tableauserverclient.server.endpoint.exceptions import RedirectError

TEST_ASSET_DIR = Path(__file__).parent / "assets"
SIGN_IN_XML = TEST_ASSET_DIR / "auth_sign_in.xml"
GET_XML = TEST_ASSET_DIR / "workbook_get.xml"


@pytest.fixture
def server() -> TSC.Server:
    s = TSC.Server("http://test", False)
    return s


@pytest.fixture
def signed_in_server() -> TSC.Server:
    s = TSC.Server("http://test", False)
    s.version = "3.10"
    s._set_auth("site-id", "user-id", "auth-token", "")
    return s


def _sign_in_xml() -> str:
    return SIGN_IN_XML.read_text()


def _workbooks_get_xml() -> str:
    return GET_XML.read_text()


# --- Body / method preservation ---------------------------------------------


def test_post_body_preserved_across_redirect(server: TSC.Server) -> None:
    # Regression for tableau/tabcmd#309: POST -> 302 previously turned into GET
    # and dropped the body. Sign-in is the load-bearing POST path; drive it
    # end-to-end and verify (a) the body reaches the final URL intact, and
    # (b) sign_in still parses the response and sets auth state.
    xml = _sign_in_xml()
    seen_bodies: list[bytes | None] = []

    def record_final(request, context):
        seen_bodies.append(request.body)
        context.status_code = 200
        return xml

    with requests_mock.mock() as m:
        m.post(
            server.auth.baseurl + "/signin",
            status_code=302,
            headers={"Location": "http://test/api/3.6/auth/signin"},
        )
        m.post("http://test/api/3.6/auth/signin", text=record_final)

        tableau_auth = TSC.TableauAuth("u", "p", site_id="Samples")
        server.auth.sign_in(tableau_auth)

    assert server.auth_token is not None, "sign_in did not complete"
    assert len(seen_bodies) == 1
    assert seen_bodies[0] is not None
    assert b"<credentials" in seen_bodies[0], "signin XML body was lost across redirect"


def test_post_body_preserved_across_multi_hop_chain(server: TSC.Server) -> None:
    xml = _sign_in_xml()
    with requests_mock.mock() as m:
        m.post(server.auth.baseurl + "/signin", status_code=301, headers={"Location": "http://test/b"})
        m.post("http://test/b", status_code=302, headers={"Location": "http://test/c"})
        m.post("http://test/c", status_code=303, headers={"Location": "http://test/d"})
        m.post("http://test/d", text=xml)

        server.auth.sign_in(TSC.TableauAuth("u", "p"))

    assert server.auth_token is not None


def test_headers_survive_redirect(signed_in_server: TSC.Server) -> None:
    # Regression: the whole point of the PR is method+body+*headers*
    # preservation. Verify X-Tableau-Auth reaches the redirect target.
    seen_headers: list[dict] = []

    def capture(request, context):
        seen_headers.append(dict(request.headers))
        context.status_code = 200
        return _workbooks_get_xml()

    baseurl = signed_in_server.workbooks.baseurl
    with requests_mock.mock() as m:
        m.get(baseurl, status_code=302, headers={"Location": baseurl + "?redirected=1"})
        m.get(baseurl + "?redirected=1", text=capture)
        signed_in_server.workbooks.get()

    # Last hop was the terminal 200 -- inspect its headers.
    assert seen_headers, "final GET never fired"
    final = seen_headers[-1]
    assert final.get("x-tableau-auth") == "auth-token" or final.get("X-Tableau-Auth") == "auth-token", final


def test_get_redirect_still_works(signed_in_server: TSC.Server) -> None:
    baseurl = signed_in_server.workbooks.baseurl
    with requests_mock.mock() as m:
        m.get(baseurl, status_code=301, headers={"Location": baseurl + "?v=2"})
        m.get(baseurl + "?v=2", text=_workbooks_get_xml())
        result = signed_in_server.workbooks.get()
    assert result[0] is not None


# --- Redirect codes ---------------------------------------------------------


def test_response_history_populated_across_multi_hop_chain(server: TSC.Server) -> None:
    # Regression: `requests` normally populates `response.history` with the
    # intermediate 3xx responses when it follows a redirect chain. TSC's
    # manual walker took over that job, so we have to populate .history
    # ourselves for callers doing forensic debugging.
    from unittest.mock import patch

    xml = _sign_in_xml()
    captured: list = []
    original_check = TSC.server.endpoint.Endpoint._check_status  # type: ignore[attr-defined]

    def capture(self, response, url=None):
        captured.append(response)
        return original_check(self, response, url)

    with requests_mock.mock() as m:
        m.post(server.auth.baseurl + "/signin", status_code=301, headers={"Location": "http://test/b"})
        m.post("http://test/b", status_code=302, headers={"Location": "http://test/c"})
        m.post("http://test/c", text=xml)
        with patch.object(TSC.server.endpoint.Endpoint, "_check_status", capture):  # type: ignore[attr-defined]
            server.auth.sign_in(TSC.TableauAuth("u", "p"))

    assert len(captured) == 1, f"Expected one final response, got {len(captured)}"
    final = captured[0]
    assert final.status_code == 200
    assert len(final.history) == 2, f"Expected 2 intermediate hops in history, got {len(final.history)}"
    assert final.history[0].status_code == 301
    assert final.history[1].status_code == 302


def test_response_history_empty_when_no_redirect(signed_in_server: TSC.Server) -> None:
    # When there's no redirect, .history stays as whatever requests set it
    # (empty list). We don't overwrite it in the no-redirect short-circuit.
    from unittest.mock import patch

    captured: list = []
    original_check = TSC.server.endpoint.Endpoint._check_status  # type: ignore[attr-defined]

    def capture(self, response, url=None):
        captured.append(response)
        return original_check(self, response, url)

    baseurl = signed_in_server.workbooks.baseurl
    with requests_mock.mock() as m:
        m.get(baseurl, text=_workbooks_get_xml())
        with patch.object(TSC.server.endpoint.Endpoint, "_check_status", capture):  # type: ignore[attr-defined]
            signed_in_server.workbooks.get()

    assert len(captured) == 1
    assert captured[0].status_code == 200
    assert captured[0].history == []


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
def test_all_supported_redirect_codes_preserve_post_body(server: TSC.Server, code: int) -> None:
    # Uniform method preservation across all five supported codes -- 303 is
    # a deliberate deviation from RFC 7231 section 6.4.4 (which says 303
    # SHOULD convert POST to GET). Tableau Server has historically returned
    # 303s that expect the original method/body, so we preserve rather than
    # convert. If a future refactor "helpfully" converts 303 to GET, this
    # test fails on the 303 param.
    xml = _sign_in_xml()
    seen_bodies: list[bytes | None] = []

    def capture(request, context):
        seen_bodies.append(request.body)
        context.status_code = 200
        return xml

    with requests_mock.mock() as m:
        m.post(server.auth.baseurl + "/signin", status_code=code, headers={"Location": "http://test/new"})
        m.post("http://test/new", text=capture)
        server.auth.sign_in(TSC.TableauAuth("u", "p"))

    assert len(seen_bodies) == 1
    assert seen_bodies[0] is not None
    assert b"<credentials" in seen_bodies[0]


@pytest.mark.parametrize("code", [300, 304, 305, 306])
def test_non_followed_3xx_codes_pass_through(signed_in_server: TSC.Server, code: int) -> None:
    # Only 301/302/303/307/308 are in Redirect_codes. Others should reach
    # _check_status unchanged and surface as ServerResponseError or similar.
    baseurl = signed_in_server.workbooks.baseurl
    with requests_mock.mock() as m:
        m.get(
            baseurl,
            status_code=code,
            text="<tsResponse xmlns='http://tableau.com/api'><error code='foo'><summary>x</summary><detail>y</detail></error></tsResponse>",
        )
        with pytest.raises(TSC.ServerResponseError):
            signed_in_server.workbooks.get()


# --- Scheme handling --------------------------------------------------------


def test_https_to_http_downgrade_rejected() -> None:
    s = TSC.Server("https://secure.test", False)
    with requests_mock.mock() as m:
        m.post(
            s.auth.baseurl + "/signin",
            status_code=301,
            headers={"Location": "http://insecure.test/api/3.6/auth/signin"},
        )
        with pytest.raises(RedirectError, match="HTTPS -> HTTP"):
            s.auth.sign_in(TSC.TableauAuth("u", "p"))


def test_https_to_http_downgrade_rejected_on_later_hop() -> None:
    # First hop is https->https (safe), second hop tries to downgrade.
    # Regression coverage that the guard runs each iteration, not just once.
    s = TSC.Server("https://a.test", False)
    with requests_mock.mock() as m:
        m.post(s.auth.baseurl + "/signin", status_code=301, headers={"Location": "https://b.test/signin"})
        m.post("https://b.test/signin", status_code=301, headers={"Location": "http://c.test/signin"})
        with pytest.raises(RedirectError, match="HTTPS -> HTTP"):
            s.auth.sign_in(TSC.TableauAuth("u", "p"))


def test_http_to_https_upgrade_allowed(server: TSC.Server) -> None:
    # Not a security concern -- the whole point of #309 is that
    # http://.../signin -> https://.../signin should work.
    xml = _sign_in_xml()
    with requests_mock.mock() as m:
        m.post(
            server.auth.baseurl + "/signin", status_code=301, headers={"Location": "https://test/api/3.6/auth/signin"}
        )
        m.post("https://test/api/3.6/auth/signin", text=xml)
        server.auth.sign_in(TSC.TableauAuth("u", "p"))
    assert server.auth_token is not None


def test_http_to_https_upgrade_promotes_stored_server_address(server: TSC.Server) -> None:
    # When the server redirects http://host -> https://host on the same host,
    # promote server._server_address so subsequent requests skip the redirect.
    assert server._server_address == "http://test"
    xml = _sign_in_xml()
    with requests_mock.mock() as m:
        m.post(
            server.auth.baseurl + "/signin", status_code=301, headers={"Location": "https://test/api/3.6/auth/signin"}
        )
        m.post("https://test/api/3.6/auth/signin", text=xml)
        server.auth.sign_in(TSC.TableauAuth("u", "p"))
    assert server._server_address == "https://test"


def test_http_to_https_upgrade_preserves_explicit_target_port(server: TSC.Server) -> None:
    # Enterprise on-prem installs commonly run HTTPS on a non-default port
    # (e.g. 8443). If the redirect target carries an explicit port, the
    # promoted server address must keep it -- otherwise every subsequent
    # request goes to :443 and fails.
    assert server._server_address == "http://test"
    xml = _sign_in_xml()
    with requests_mock.mock() as m:
        m.post(
            server.auth.baseurl + "/signin",
            status_code=301,
            headers={"Location": "https://test:8443/api/3.6/auth/signin"},
        )
        m.post("https://test:8443/api/3.6/auth/signin", text=xml)
        server.auth.sign_in(TSC.TableauAuth("u", "p"))
    assert server._server_address == "https://test:8443"


def test_http_to_https_upgrade_normalizes_default_ports() -> None:
    # http://host:80 -> https://host:443 with both ports at their scheme
    # defaults should collapse to "https://host" (no port suffix), matching
    # how a user would type it.
    s = TSC.Server("http://test:80", False)
    assert s._server_address == "http://test:80"
    xml = _sign_in_xml()
    with requests_mock.mock() as m:
        m.post(
            s.auth.baseurl + "/signin",
            status_code=301,
            headers={"Location": "https://test:443/api/3.6/auth/signin"},
        )
        m.post("https://test:443/api/3.6/auth/signin", text=xml)
        s.auth.sign_in(TSC.TableauAuth("u", "p"))
    assert s._server_address == "https://test"


@pytest.mark.parametrize(
    "stored, location, expected",
    [
        # IPv6 literals keep their brackets, with and without a target port.
        ("http://[::1]", "https://[::1]/api/3.6/auth/signin", "https://[::1]"),
        ("http://[::1]:8080", "https://[::1]:8443/api/3.6/auth/signin", "https://[::1]:8443"),
        # A path prefix on the stored address (a proxy mounted under /tableau) survives.
        ("http://test/tableau", "https://test/tableau/api/3.6/auth/signin", "https://test/tableau"),
        ("http://test:8080/tableau", "https://test:8443/tableau/api/3.6/auth/signin", "https://test:8443/tableau"),
        # Hostnames compare case-insensitively; the promoted host is lowercase.
        ("http://TEST", "https://test/api/3.6/auth/signin", "https://test"),
        # User info in the stored address is kept, since requests uses it for basic auth.
        ("http://user:pw@test", "https://test/api/3.6/auth/signin", "https://user:pw@test"),
    ],
)
def test_http_to_https_upgrade_rebuilds_the_stored_address(stored: str, location: str, expected: str) -> None:
    s = TSC.Server(stored, False)
    assert s._server_address == stored
    with requests_mock.mock() as m:
        m.post(s.auth.baseurl + "/signin", status_code=301, headers={"Location": location})
        m.post(location, text=_sign_in_xml())
        s.auth.sign_in(TSC.TableauAuth("u", "p"))
    assert s._server_address == expected


def test_http_to_https_upgrade_log_omits_user_info(caplog: pytest.LogCaptureFixture) -> None:
    s = TSC.Server("http://user:secretpw@test", False)
    location = "https://test/api/3.6/auth/signin"
    with caplog.at_level(logging.INFO, logger="TSC"), requests_mock.mock() as m:
        m.post(s.auth.baseurl + "/signin", status_code=301, headers={"Location": location})
        m.post(location, text=_sign_in_xml())
        s.auth.sign_in(TSC.TableauAuth("u", "p"))
    assert s._server_address == "https://user:secretpw@test"
    messages = [record.getMessage() for record in caplog.records if "updated server address" in record.getMessage()]
    assert messages == ["Server redirected to HTTPS; updated server address to https://test"]


def test_http_to_https_upgrade_does_not_promote_to_different_host_with_port(server: TSC.Server) -> None:
    # Cross-host redirect: even to an https:8443 endpoint, do NOT rewrite
    # the stored server address. Same non-promotion contract as the
    # port-less different-host case; guards against a scenario where the
    # port-preserving fix accidentally widens the same-host check.
    assert server._server_address == "http://test"
    xml = _sign_in_xml()
    with requests_mock.mock() as m:
        m.post(
            server.auth.baseurl + "/signin",
            status_code=301,
            headers={"Location": "https://other-host:8443/api/3.6/auth/signin"},
        )
        m.post("https://other-host:8443/api/3.6/auth/signin", text=xml)
        server.auth.sign_in(TSC.TableauAuth("u", "p"))
    assert server._server_address == "http://test"


def test_http_to_https_upgrade_does_not_promote_on_different_host(server: TSC.Server) -> None:
    # If the redirect target is on a different host, do NOT rewrite the stored
    # server address -- the redirect might be to a completely unrelated server
    # and rewriting would silently point every future call at it.
    assert server._server_address == "http://test"
    xml = _sign_in_xml()
    with requests_mock.mock() as m:
        m.post(
            server.auth.baseurl + "/signin",
            status_code=301,
            headers={"Location": "https://other-host/api/3.6/auth/signin"},
        )
        m.post("https://other-host/api/3.6/auth/signin", text=xml)
        server.auth.sign_in(TSC.TableauAuth("u", "p"))
    assert server._server_address == "http://test"


def test_cross_host_redirect_followed(server: TSC.Server) -> None:
    # e.g. http://online.tableau.com -> http://east.online.tableau.com.
    # This is the scenario in the original inline signin comment.
    xml = _sign_in_xml()
    with requests_mock.mock() as m:
        m.post(
            server.auth.baseurl + "/signin",
            status_code=301,
            headers={"Location": "http://east.test/api/3.6/auth/signin"},
        )
        m.post("http://east.test/api/3.6/auth/signin", text=xml)
        server.auth.sign_in(TSC.TableauAuth("u", "p"))
    assert server.auth_token is not None


def _capture_into(seen: list, body: str):
    def capture(request, context):
        seen.append(request)
        context.status_code = 200
        return body

    return capture


def test_cross_host_redirect_drops_auth_header(signed_in_server: TSC.Server) -> None:
    seen: list = []
    with requests_mock.mock() as m:
        m.get(
            signed_in_server.workbooks.baseurl,
            status_code=302,
            headers={"Location": "http://other.test/api/3.10/sites/site-id/workbooks"},
        )
        m.get("http://other.test/api/3.10/sites/site-id/workbooks", text=_capture_into(seen, _workbooks_get_xml()))
        signed_in_server.workbooks.get()
    assert len(seen) == 1
    assert "x-tableau-auth" not in seen[0].headers


def test_cross_host_redirect_drops_credential_headers_and_cookies() -> None:
    s = TSC.Server(
        "http://test", False, http_options={"headers": {"Authorization": "Basic abc"}, "cookies": {"c": "1"}}
    )
    s.version = "3.10"
    s._set_auth("site-id", "user-id", "auth-token", "")
    seen: list = []
    with requests_mock.mock() as m:
        m.get(s.workbooks.baseurl, status_code=302, headers={"Location": "http://other.test/wb"})
        m.get("http://other.test/wb", text=_capture_into(seen, _workbooks_get_xml()))
        s.workbooks.get()
    assert len(seen) == 1
    assert "Authorization" not in seen[0].headers
    assert "Cookie" not in seen[0].headers


def test_cross_host_sign_in_redirect_keeps_body(server: TSC.Server) -> None:
    seen: list = []
    with requests_mock.mock() as m:
        m.post(
            server.auth.baseurl + "/signin",
            status_code=307,
            headers={"Location": "https://east.test/api/3.6/auth/signin"},
        )
        m.post("https://east.test/api/3.6/auth/signin", text=_capture_into(seen, _sign_in_xml()))
        server.auth.sign_in(TSC.TableauAuth("u", "p"))
    assert len(seen) == 1
    assert b"<credentials" in seen[0].body
    assert server.auth_token is not None


def test_https_to_http_downgrade_rejected_on_same_host() -> None:
    s = TSC.Server("https://secure.test", False)
    with requests_mock.mock() as m:
        m.post(s.auth.baseurl + "/signin", status_code=301, headers={"Location": "http://secure.test/signin"})
        with pytest.raises(RedirectError, match="HTTPS -> HTTP"):
            s.auth.sign_in(TSC.TableauAuth("u", "p"))


def test_redirect_to_different_port_drops_auth_header() -> None:
    s = TSC.Server("http://test:8000", False)
    s.version = "3.10"
    s._set_auth("site-id", "user-id", "auth-token", "")
    seen: list = []
    with requests_mock.mock() as m:
        m.get(s.workbooks.baseurl, status_code=302, headers={"Location": "http://test:9000/wb"})
        m.get("http://test:9000/wb", text=_capture_into(seen, _workbooks_get_xml()))
        s.workbooks.get()
    assert "x-tableau-auth" not in seen[0].headers


def test_credentials_stay_dropped_after_returning_to_original_host(signed_in_server: TSC.Server) -> None:
    seen: list = []
    baseurl = signed_in_server.workbooks.baseurl
    with requests_mock.mock() as m:
        m.get(baseurl, status_code=302, headers={"Location": "http://other.test/wb"})
        m.get("http://other.test/wb", status_code=302, headers={"Location": baseurl + "?back=1"})
        m.get(baseurl + "?back=1", text=_capture_into(seen, _workbooks_get_xml()))
        signed_in_server.workbooks.get()
    assert "x-tableau-auth" not in seen[0].headers


def test_same_host_redirect_keeps_auth_header_and_body(server: TSC.Server) -> None:
    seen: list = []
    with requests_mock.mock() as m:
        m.post(server.auth.baseurl + "/signin", status_code=307, headers={"Location": "http://TEST/new"})
        m.post("http://test/new", text=_capture_into(seen, _sign_in_xml()))
        server.auth.sign_in(TSC.TableauAuth("u", "p"))
    assert b"<credentials" in seen[0].body


def test_same_host_https_upgrade_keeps_auth_header(signed_in_server: TSC.Server) -> None:
    seen: list = []
    with requests_mock.mock() as m:
        m.get(signed_in_server.workbooks.baseurl, status_code=301, headers={"Location": "https://test/wb"})
        m.get("https://test/wb", text=_capture_into(seen, _workbooks_get_xml()))
        signed_in_server.workbooks.get()
    assert seen[0].headers.get("x-tableau-auth") == "auth-token"


def test_cross_host_redirect_does_not_mutate_http_options() -> None:
    s = TSC.Server("http://test", False, http_options={"headers": {"Authorization": "Basic abc"}})
    s.version = "3.10"
    s._set_auth("site-id", "user-id", "auth-token", "")
    with requests_mock.mock() as m:
        m.get(s.workbooks.baseurl, status_code=302, headers={"Location": "http://other.test/wb"})
        m.get("http://other.test/wb", text=_workbooks_get_xml())
        s.workbooks.get()
    assert s.http_options["headers"]["Authorization"] == "Basic abc"


def _server_with_session_credentials() -> TSC.Server:
    def factory():
        session = requests.Session()
        session.auth = ("session-user", "session-pw")
        session.headers["Authorization-Proxy-Test"] = "kept"
        session.headers["X-Tableau-Auth"] = "session-header-token"
        session.headers["Cookie"] = "header_cookie=1"
        session.headers["Accept"] = "application/xml"
        session.cookies.set("jar_cookie", "1", domain="test", path="/")
        session.cookies.set("other_jar_cookie", "1", domain="other.test", path="/")
        return session

    s = TSC.Server("http://test", False, session_factory=factory)
    s.version = "3.10"
    s._set_auth("site-id", "user-id", "auth-token", "")
    return s


def _credentials_on(request) -> dict:
    return {
        k.lower(): v for k, v in request.headers.items() if k.lower() in ("authorization", "x-tableau-auth", "cookie")
    }


def test_session_credentials_are_sent_to_the_original_host() -> None:
    # precondition for the tests below: the session credentials do reach the first host
    s = _server_with_session_credentials()
    seen: list = []
    with requests_mock.mock() as m:
        m.get(s.workbooks.baseurl, text=_capture_into(seen, _workbooks_get_xml()))
        s.workbooks.get()
    assert set(_credentials_on(seen[0])) == {"authorization", "x-tableau-auth", "cookie"}


def test_cross_host_redirect_does_not_send_session_auth_headers_or_cookies() -> None:
    s = _server_with_session_credentials()
    seen: list = []
    baseurl = s.workbooks.baseurl
    with requests_mock.mock() as m:
        m.get(baseurl, status_code=302, headers={"Location": "https://other.test/wb"})
        m.get("https://other.test/wb", text=_capture_into(seen, _workbooks_get_xml()))
        s.workbooks.get()
    assert len(seen) == 1
    assert _credentials_on(seen[0]) == {}
    # non-credential session headers still apply
    assert seen[0].headers["Accept"] == "application/xml"


def test_cookie_jar_alone_is_not_sent_across_hosts() -> None:
    # no Cookie header on the session, so any Cookie header comes from the cookie jar
    def factory():
        session = requests.Session()
        session.cookies.set("jar_cookie", "1", domain="other.test", path="/")
        session.cookies.set("jar_cookie2", "1", domain="test", path="/")
        return session

    s = TSC.Server("http://test", False, session_factory=factory)
    s.version = "3.10"
    s._set_auth("site-id", "user-id", "auth-token", "")
    seen: list = []
    with requests_mock.mock() as m:
        m.get(s.workbooks.baseurl, status_code=302, headers={"Location": "http://other.test/wb"})
        m.get("http://other.test/wb", text=_capture_into(seen, _workbooks_get_xml()))
        s.workbooks.get()
    assert "Cookie" not in seen[0].headers


def test_session_credentials_stay_dropped_on_return_hop_and_different_port() -> None:
    s = _server_with_session_credentials()
    seen: list = []
    baseurl = s.workbooks.baseurl
    with requests_mock.mock() as m:
        m.get(baseurl, status_code=302, headers={"Location": "http://other.test/wb"})
        m.get("http://other.test/wb", status_code=302, headers={"Location": baseurl + "?back=1"})
        m.get(baseurl + "?back=1", status_code=302, headers={"Location": "http://test:8443/wb"})
        m.get("http://test:8443/wb", text=_capture_into(seen, _workbooks_get_xml()))
        s.workbooks.get()
        history = [r for r in m.request_history]
    assert len(seen) == 1
    assert _credentials_on(seen[0]) == {}
    # the return hop to the original host also went out without credentials
    assert _credentials_on(history[2]) == {}
    # only the first request carried them
    assert _credentials_on(history[0]) != {}


def test_cross_host_redirect_does_not_send_session_auth_on_port_change() -> None:
    s = _server_with_session_credentials()
    seen: list = []
    with requests_mock.mock() as m:
        m.get(s.workbooks.baseurl, status_code=302, headers={"Location": "http://test:8443/wb"})
        m.get("http://test:8443/wb", text=_capture_into(seen, _workbooks_get_xml()))
        s.workbooks.get()
    assert _credentials_on(seen[0]) == {}


def test_same_host_redirect_still_sends_session_credentials() -> None:
    s = _server_with_session_credentials()
    seen: list = []
    with requests_mock.mock() as m:
        m.get(s.workbooks.baseurl, status_code=302, headers={"Location": "https://test/wb"})
        m.get("https://test/wb", text=_capture_into(seen, _workbooks_get_xml()))
        s.workbooks.get()
    assert seen[0].headers["x-tableau-auth"] == "auth-token"
    assert "Authorization" in seen[0].headers


# The credential decision is requests' Session.should_strip_auth: credentials are kept for a redirect
# on the same hostname and port, and for http:80 -> https:443. A same-host redirect to or from a
# non-standard port stops sending them, even though the http -> https server address promotion
# still happens.
@pytest.mark.parametrize(
    "stored, location",
    [
        ("http://test", "https://test/wb"),
        ("http://test:80", "https://test:443/wb"),
        ("http://test", "https://test:443/wb"),
        ("http://test:80", "https://test/wb"),
        ("https://test", "https://test/wb2"),
        ("http://test:8080", "http://test:8080/wb2"),
    ],
)
def test_same_host_standard_port_redirect_keeps_session_credentials(stored: str, location: str) -> None:
    s = _server_with_session_credentials()
    s._server_address = stored
    seen: list = []
    with requests_mock.mock() as m:
        m.get(s.workbooks.baseurl, status_code=302, headers={"Location": location})
        m.get(location, text=_capture_into(seen, _workbooks_get_xml()))
        s.workbooks.get()
    assert set(_credentials_on(seen[0])) == {"authorization", "x-tableau-auth", "cookie"}


@pytest.mark.parametrize(
    "stored, location",
    [
        ("http://test:8080", "https://test/wb"),
        ("http://test", "https://test:8443/wb"),
        ("http://test:8080", "https://test:8443/wb"),
        ("http://test:8080", "http://test:9090/wb"),
        ("https://test:8443", "https://test/wb"),
        ("https://test", "https://test:8443/wb"),
    ],
)
def test_same_host_port_change_drops_session_credentials(stored: str, location: str) -> None:
    s = _server_with_session_credentials()
    s._server_address = stored
    seen: list = []
    with requests_mock.mock() as m:
        m.get(s.workbooks.baseurl, status_code=302, headers={"Location": location})
        m.get(location, text=_capture_into(seen, _workbooks_get_xml()))
        s.workbooks.get()
    assert _credentials_on(seen[0]) == {}


def test_same_host_http_to_https_on_non_standard_port_promotes_address_but_drops_credentials() -> None:
    s = _server_with_session_credentials()
    s._server_address = "http://test:8080"
    seen: list = []
    with requests_mock.mock() as m:
        m.get(s.workbooks.baseurl, status_code=302, headers={"Location": "https://test/wb"})
        m.get("https://test/wb", text=_capture_into(seen, _workbooks_get_xml()))
        s.workbooks.get()
    assert _credentials_on(seen[0]) == {}
    assert s._server_address == "https://test"
    # later requests use the promoted address and send credentials to it
    later: list = []
    with requests_mock.mock() as m:
        m.get(s.workbooks.baseurl, text=_capture_into(later, _workbooks_get_xml()))
        s.workbooks.get()
    assert later[0].url.startswith("https://test/")
    assert later[0].headers["x-tableau-auth"] == "auth-token"


def test_cross_host_redirect_does_not_modify_the_session() -> None:
    s = _server_with_session_credentials()
    session = s.session
    with requests_mock.mock() as m:
        m.get(s.workbooks.baseurl, status_code=302, headers={"Location": "https://other.test/wb"})
        m.get("https://other.test/wb", text=_workbooks_get_xml())
        s.workbooks.get()
    assert s.session is session
    assert session.auth == ("session-user", "session-pw")
    assert session.headers["Cookie"] == "header_cookie=1"
    assert session.headers["X-Tableau-Auth"] == "session-header-token"
    assert session.cookies.get("jar_cookie", domain="test", path="/") == "1"


def test_cross_host_redirect_keeps_http_options_and_body() -> None:
    proxies = {"https": "http://proxy.test:3128"}
    s = TSC.Server("http://test", False, http_options={"timeout": 7, "proxies": proxies, "verify": False})
    s.version = "3.10"
    s._set_auth("site-id", "user-id", "auth-token", "")
    seen: list = []
    with requests_mock.mock() as m:
        m.post(s.workbooks.baseurl, status_code=307, headers={"Location": "https://other.test/wb"})
        m.post("https://other.test/wb", text=_capture_into(seen, _workbooks_get_xml()))
        s.workbooks._make_request(
            s.session.post, s.workbooks.baseurl, content=b"<body/>", auth_token="auth-token", content_type="text/xml"
        )
    assert seen[0].body == b"<body/>"
    assert seen[0].headers["Content-Type"] == "text/xml"
    assert seen[0].timeout == 7
    assert seen[0].verify is False
    assert seen[0].proxies.get("https") == "http://proxy.test:3128"
    assert "x-tableau-auth" not in seen[0].headers


def test_cross_host_redirect_warning_omits_userinfo(caplog: pytest.LogCaptureFixture) -> None:
    s = TSC.Server("http://user:secretpw@test", False)
    s.version = "3.10"
    s._set_auth("site-id", "user-id", "auth-token", "")
    with requests_mock.mock() as m:
        m.get(requests_mock.ANY, text=_workbooks_get_xml())
        m.get(
            s.workbooks.baseurl,
            status_code=302,
            headers={"Location": "https://other-user:otherpw@other.test:8443/wb"},
        )
        with caplog.at_level(logging.WARNING, logger="TSC"):
            s.workbooks.get()
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("test to a different host other.test:8443" in w for w in warnings)
    assert "secretpw" not in caplog.text
    assert "otherpw" not in caplog.text
    assert "other-user" not in caplog.text


# --- Location edge cases ----------------------------------------------------


def test_relative_location_header(server: TSC.Server) -> None:
    # RFC 7231 allows relative Location values; urljoin against request URL.
    xml = _sign_in_xml()
    with requests_mock.mock() as m:
        m.post(server.auth.baseurl + "/signin", status_code=302, headers={"Location": "/api/3.6/auth/signin"})
        m.post("http://test/api/3.6/auth/signin", text=xml)
        server.auth.sign_in(TSC.TableauAuth("u", "p"))
    assert server.auth_token is not None


def test_missing_location_header_raises_redirecterror(server: TSC.Server) -> None:
    # `requests`' internal resolve_redirects raises KeyError('location') with no
    # context. We raise RedirectError with URL, method, status code.
    with requests_mock.mock() as m:
        m.post(server.auth.baseurl + "/signin", status_code=302)  # no Location header
        with pytest.raises(RedirectError, match="without a Location header"):
            server.auth.sign_in(TSC.TableauAuth("u", "p"))


@pytest.mark.parametrize(
    "location",
    [
        "https://test:abc/api/3.6/auth/signin",  # same host as the request
        "https://test:99999/api/3.6/auth/signin",  # port out of range
        "https://other-host:abc/api/3.6/auth/signin",  # different host
    ],
)
def test_location_with_invalid_port_raises_redirecterror(server: TSC.Server, location: str) -> None:
    # urlparse raises ValueError when asked for these ports. The walker reports them
    # as RedirectError, like the other redirects it cannot follow, and does not put
    # the target URL in the message.
    with requests_mock.mock() as m:
        m.post(server.auth.baseurl + "/signin", status_code=301, headers={"Location": location})
        with pytest.raises(RedirectError, match="not a valid URL") as excinfo:
            server.auth.sign_in(TSC.TableauAuth("u", "p"))
    assert location not in str(excinfo.value)


# --- Hop limits -------------------------------------------------------------


def test_redirect_loop_hits_max_hops(server: TSC.Server) -> None:
    server.session.max_redirects = 3
    with requests_mock.mock() as m:
        m.post(server.auth.baseurl + "/signin", status_code=302, headers={"Location": "http://test/loop"})
        m.post("http://test/loop", status_code=302, headers={"Location": "http://test/loop"})
        with pytest.raises(RedirectError, match="Exceeded 3 redirect hops"):
            server.auth.sign_in(TSC.TableauAuth("u", "p"))


def test_max_redirects_zero_passes_non_redirect_response(signed_in_server: TSC.Server) -> None:
    # Regression for the review finding: with the loop bounded by
    # `range(max_hops)`, max_redirects=0 previously fell straight into the
    # "exceeded" error even for a 200 response.
    signed_in_server.session.max_redirects = 0
    baseurl = signed_in_server.workbooks.baseurl
    with requests_mock.mock() as m:
        m.get(baseurl, text=_workbooks_get_xml())
        result = signed_in_server.workbooks.get()
    assert result[0] is not None


def test_max_redirects_one_rejects_second_hop(signed_in_server: TSC.Server) -> None:
    # max_redirects=1 allows one non-redirect response but errors on a second
    # 3xx. (max_redirects=0 is not tested because `requests` itself refuses to
    # complete any request that returns 3xx when max_redirects=0, regardless of
    # allow_redirects; the response never reaches _make_request.)
    signed_in_server.session.max_redirects = 1
    baseurl = signed_in_server.workbooks.baseurl
    with requests_mock.mock() as m:
        m.get(baseurl, status_code=302, headers={"Location": baseurl + "?v=2"})
        m.get(baseurl + "?v=2", status_code=302, headers={"Location": baseurl + "?v=3"})
        with pytest.raises(RedirectError, match="Exceeded 1 redirect hops"):
            signed_in_server.workbooks.get()


def test_should_strip_credentials_does_not_need_a_requests_session() -> None:
    from tableauserverclient.server.endpoint.endpoint import _should_strip_credentials

    assert _should_strip_credentials(object(), "http://h/a", "https://other/a")
    assert not _should_strip_credentials(object(), "http://h/a", "https://h/a")


@pytest.mark.parametrize(
    "stored, target, expected",
    [
        ("http://[fe80::1%25ETH0]/x", "https://[fe80::1%25ETH0]/x", "https://[fe80::1%25ETH0]/x"),
        ("http://[FE80::1%25Eth0]:8080/x", "https://[FE80::1%25Eth0]:8443/x", "https://[fe80::1%25Eth0]:8443/x"),
        ("http://HOST.Example/x", "https://HOST.Example/x", "https://host.example/x"),
    ],
)
def test_https_address_keeps_ipv6_zone_id_case(stored: str, target: str, expected: str) -> None:
    from urllib.parse import urlparse

    from tableauserverclient.server.endpoint.endpoint import _http_host_and_port, _https_address

    assert _https_address(urlparse(stored), urlparse(target)) == expected
    assert _http_host_and_port(urlparse(stored))[0] == _http_host_and_port(urlparse(target))[0]
