import copy
from typing import Any
from pathlib import Path

import requests
import requests.structures
import requests_mock
from requests.auth import HTTPBasicAuth

import tableauserverclient as TSC
from tableauserverclient.server.endpoint.endpoint import TABLEAU_AUTH_HEADER, Endpoint

SIGN_IN_XML = (Path(__file__).parent / "assets" / "auth_sign_in.xml").read_text()
TOKEN_A = "eIX6mvFsqyansa4KqEI1UwOpS8ggRs2l"


def _shared_options() -> dict:
    return {"headers": {"X-Corp": "1"}, "timeout": 30}


def _sign_in_and_call(server: TSC.Server, m: requests_mock.Mocker) -> None:
    m.post(server.auth.baseurl + "/signin", text=SIGN_IN_XML)
    server.auth.sign_in(TSC.TableauAuth("user", "password", site_id="Samples"))
    m.get(server.workbooks.baseurl, text="<tsResponse/>")
    server.workbooks.get_request(server.workbooks.baseurl)


def test_sign_in_does_not_mutate_caller_http_options() -> None:
    shared = _shared_options()
    original = copy.deepcopy(shared)
    server_a = TSC.Server("http://a.example", http_options=shared)
    server_b = TSC.Server("http://b.example", http_options=shared)

    with requests_mock.mock() as m:
        _sign_in_and_call(server_a, m)

    assert shared == original
    assert TABLEAU_AUTH_HEADER not in server_a.http_options["headers"]
    assert TABLEAU_AUTH_HEADER not in server_b.http_options["headers"]
    assert server_a.http_options["headers"]["X-Corp"] == "1"


def test_sign_in_to_second_server_does_not_send_first_server_token() -> None:
    shared = _shared_options()
    server_a = TSC.Server("http://a.example", http_options=shared)
    server_b = TSC.Server("http://b.example", http_options=shared)

    with requests_mock.mock() as m:
        _sign_in_and_call(server_a, m)
        assert m.last_request.headers[TABLEAU_AUTH_HEADER] == TOKEN_A
        m.post(server_b.auth.baseurl + "/signin", text=SIGN_IN_XML)
        server_b.auth.sign_in(TSC.TableauAuth("user", "password", site_id="Samples"))
        sign_in_b = m.last_request

    assert sign_in_b.hostname == "b.example"
    assert TABLEAU_AUTH_HEADER not in sign_in_b.headers
    assert sign_in_b.headers["X-Corp"] == "1"


def test_requests_after_sign_out_carry_no_token() -> None:
    server = TSC.Server("http://a.example", http_options=_shared_options())

    with requests_mock.mock() as m:
        _sign_in_and_call(server, m)
        m.post(server.auth.baseurl + "/signout", text="")
        server.auth.sign_out()
        m.post(server.auth.baseurl + "/signin", text=SIGN_IN_XML)
        server.auth.sign_in(TSC.TableauAuth("user", "password", site_id="Samples"))
        sign_in_again = m.last_request

    assert TABLEAU_AUTH_HEADER not in sign_in_again.headers


def test_set_parameters_does_not_mutate_its_inputs() -> None:
    http_options: dict[str, Any] = {
        "headers": {"X-Corp": "1"},
        "proxies": {"https": "http://proxy.example"},
        "timeout": 30,
    }
    parameters = {"headers": {"Accept": "text/csv"}, "stream": True}
    original_options = copy.deepcopy(http_options)
    original_parameters = copy.deepcopy(parameters)

    result = Endpoint.set_parameters(http_options, "token", None, None, parameters)

    assert http_options == original_options
    assert parameters == original_parameters
    assert result["headers"]["Accept"] == "text/csv"
    assert result["headers"]["X-Corp"] == "1"
    assert result["headers"][TABLEAU_AUTH_HEADER] == "token"
    assert result["stream"] is True
    result["proxies"]["http"] = "http://other.example"
    assert "http" not in http_options["proxies"]


def test_set_parameters_passes_non_dict_options_through_unchanged() -> None:
    cookie_jar = requests.cookies.RequestsCookieJar()
    auth = HTTPBasicAuth("user", "password")
    http_options: dict[str, Any] = {"cookies": cookie_jar, "auth": auth, "timeout": 30}

    result = Endpoint.set_parameters(http_options, None, None, None, None)

    assert result["cookies"] is cookie_jar
    assert result["auth"] is auth
    assert result["timeout"] == 30


def test_header_names_merge_case_insensitively() -> None:
    http_options = {"headers": {"Content-Type": "application/json", "X-Corp": "1"}}
    call_headers = requests.structures.CaseInsensitiveDict({"x-corp": "call", "Accept": "text/xml"})

    result = Endpoint.set_parameters(http_options, "token", None, "text/xml", {"headers": call_headers})

    headers = result["headers"]
    assert headers["content-type"] == "text/xml"
    assert headers["x-corp"] == "1"
    assert headers["accept"] == "text/xml"
    assert sum(name.lower() == "content-type" for name in headers) == 1
    assert sum(name.lower() == "x-corp" for name in headers) == 1
    assert call_headers == {"x-corp": "call", "Accept": "text/xml"}
    assert http_options == {"headers": {"Content-Type": "application/json", "X-Corp": "1"}}


def test_user_agent_set_by_the_caller_is_kept_in_any_case() -> None:
    result = Endpoint.set_parameters({}, None, None, None, {"headers": {"user-agent": "mine"}})

    headers = result["headers"]
    assert headers["User-Agent"] == "mine"
    assert sum(name.lower() == "user-agent" for name in headers) == 1
