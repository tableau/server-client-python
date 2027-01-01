import logging
import ssl
import threading

import certifi
import pytest
import requests
from requests.adapters import HTTPAdapter

import tableauserverclient as TSC
from tableauserverclient.server import server as server_module


@pytest.fixture(scope="function")
def server():
    """Fixture to create a TSC.Server instance for testing."""
    server = TSC.Server("http://test", False)

    # Fake signin
    server._site_id = "dad65087-b08b-4603-af4e-2887b8aafc67"
    server._auth_token = "j80k54ll2lfMZ0tv97mlPvvSCRyD0DOM"

    return server


@pytest.fixture
def set_ciphers_calls(monkeypatch):
    """Record the cipher strings given to SSLContext.set_ciphers while still applying them."""
    calls = []
    original = ssl.SSLContext.set_ciphers

    def spy(self, ciphers):
        calls.append(ciphers)
        return original(self, ciphers)

    monkeypatch.setattr(ssl.SSLContext, "set_ciphers", spy)
    return calls


def _request(url="https://test/"):
    return requests.Request("GET", url).prepare()


def test_default_ssl_config(server):
    """Test that by default, no custom SSL context is used"""
    assert server._ssl_context is None
    assert "verify" not in server.http_options
    adapter = server.session.get_adapter("https://test/")
    assert not isinstance(adapter, server_module._SSLContextAdapter)


def test_weak_dh_config(server, set_ciphers_calls):
    """Weak DH keys are allowed by lowering the security level of a real SSLContext"""
    server.configure_ssl(allow_weak_dh=True)

    assert isinstance(server._ssl_context, ssl.SSLContext)
    assert set_ciphers_calls == ["DEFAULT@SECLEVEL=1"]
    # requests only accepts a bool or a path for verify, so the context must not be passed that way
    assert "verify" not in server.http_options


def test_weak_dh_context_is_used_by_https_adapter(server):
    server.configure_ssl(allow_weak_dh=True)

    adapter = server.session.get_adapter("https://test/")
    assert isinstance(adapter, server_module._SSLContextAdapter)
    assert adapter.poolmanager.connection_pool_kw["ssl_context"] is server._ssl_context
    # plain http is untouched
    assert not isinstance(server.session.get_adapter("http://test/"), server_module._SSLContextAdapter)


@pytest.mark.parametrize("proxy", ["http://proxy.example:3128", "https://proxy.example:3128"])
def test_weak_dh_context_is_used_for_proxies(server, proxy):
    server.configure_ssl(allow_weak_dh=True)

    manager = server.session.get_adapter("https://test/").proxy_manager_for(proxy)
    assert manager.connection_pool_kw["ssl_context"] is server._ssl_context
    assert manager.proxy_ssl_context is server._ssl_context


def test_weak_dh_applies_to_session_that_already_exists(server):
    session = server.session
    assert not isinstance(session.get_adapter("https://test/"), server_module._SSLContextAdapter)

    server.configure_ssl(allow_weak_dh=True)

    assert server.session is session
    assert session.get_adapter("https://test/").poolmanager.connection_pool_kw["ssl_context"] is server._ssl_context


def test_weak_dh_applies_to_session_from_session_factory():
    custom = requests.Session()
    server = TSC.Server("https://test", session_factory=lambda: custom)
    server.configure_ssl(allow_weak_dh=True)

    assert server.session is custom
    assert custom.get_adapter("https://test/").poolmanager.connection_pool_kw["ssl_context"] is server._ssl_context


def test_weak_dh_applies_to_assigned_session(server):
    server.configure_ssl(allow_weak_dh=True)
    assigned = requests.Session()

    server.session  # create the default session first
    server._session = assigned

    assert server.session is assigned
    assert assigned.get_adapter("https://test/").poolmanager.connection_pool_kw["ssl_context"] is server._ssl_context


def test_weak_dh_applies_to_sessions_of_other_threads(server):
    server.configure_ssl(allow_weak_dh=True)
    found = []

    thread = threading.Thread(target=lambda: found.append(server.session.get_adapter("https://test/")))
    thread.start()
    thread.join()

    assert found[0].poolmanager.connection_pool_kw["ssl_context"] is server._ssl_context


def test_disable_weak_dh_config(server):
    """Test that SSL config can be reset to defaults"""
    # First enable weak DH
    server.configure_ssl(allow_weak_dh=True)
    session = server.session
    assert server._ssl_context is not None
    assert isinstance(session.get_adapter("https://test/"), server_module._SSLContextAdapter)

    # Then disable it
    server.configure_ssl(allow_weak_dh=False)
    assert server._ssl_context is None
    assert "verify" not in server.http_options
    adapter = session.get_adapter("https://test/")
    assert type(adapter) is HTTPAdapter
    assert "ssl_context" not in adapter.poolmanager.connection_pool_kw


def _settings(adapter):
    return (adapter.max_retries.total, adapter._pool_connections, adapter._pool_maxsize, adapter._pool_block)


def test_weak_dh_keeps_retry_and_pool_settings():
    """The settings of an adapter from session_factory survive enabling, enabling again and disabling"""
    custom = requests.Session()
    custom.mount("https://", HTTPAdapter(max_retries=3, pool_connections=4, pool_maxsize=5, pool_block=True))
    server = TSC.Server("https://test", session_factory=lambda: custom)

    for _ in range(2):
        server.configure_ssl(allow_weak_dh=True)
        adapter = server.session.get_adapter("https://test/")
        assert isinstance(adapter, server_module._SSLContextAdapter)
        assert adapter.poolmanager.connection_pool_kw["ssl_context"] is server._ssl_context
        assert adapter.poolmanager.connection_pool_kw["maxsize"] == 5
        assert _settings(adapter) == (3, 4, 5, True)

    server.configure_ssl(allow_weak_dh=False)
    adapter = server.session.get_adapter("https://test/")
    assert type(adapter) is HTTPAdapter
    assert _settings(adapter) == (3, 4, 5, True)


def test_weak_dh_leaves_custom_adapter_alone(server, caplog):
    class CustomAdapter(HTTPAdapter):
        pass

    custom = CustomAdapter()
    server.session.mount("https://", custom)

    with caplog.at_level(logging.WARNING):
        server.configure_ssl(allow_weak_dh=True)

    assert server.session.get_adapter("https://test/") is custom
    assert "custom CustomAdapter for https://" in caplog.text


def test_disable_weak_dh_keeps_other_adapters(server):
    custom = HTTPAdapter(max_retries=3)
    server.session.mount("https://", custom)

    server.configure_ssl(allow_weak_dh=False)

    assert server.session.get_adapter("https://test/") is custom


def test_verify_option_keeps_its_meaning(server):
    server.add_http_options({"verify": False})
    server.configure_ssl(allow_weak_dh=True)

    assert server.http_options["verify"] is False
    server.configure_ssl(allow_weak_dh=False)
    assert server.http_options["verify"] is False


def test_adapter_verifies_certificates_by_default(server):
    server.configure_ssl(allow_weak_dh=True)
    adapter = server.session.get_adapter("https://test/")

    _, pool_kwargs = adapter.build_connection_pool_key_attributes(_request(), True)

    assert pool_kwargs.get("ssl_context", server._ssl_context) is server._ssl_context
    assert server._ssl_context.verify_mode == ssl.CERT_REQUIRED
    assert server._ssl_context.check_hostname


def test_adapter_without_verification_uses_unverified_context(server):
    """urllib3 cannot set CERT_NONE on a context that checks hostnames, so verify=False needs its own context"""
    server.configure_ssl(allow_weak_dh=True)
    adapter = server.session.get_adapter("https://test/")

    _, pool_kwargs = adapter.build_connection_pool_key_attributes(_request(), False)

    context = pool_kwargs["ssl_context"]
    assert context is not server._ssl_context
    assert context.verify_mode == ssl.CERT_NONE
    assert not context.check_hostname
    # the shared context keeps verifying
    assert server._ssl_context.verify_mode == ssl.CERT_REQUIRED
    assert server._ssl_context.check_hostname


def test_adapter_with_ca_bundle_trusts_only_that_bundle(server, set_ciphers_calls):
    bundle = certifi.where()
    server.configure_ssl(allow_weak_dh=True)
    adapter = server.session.get_adapter("https://test/")

    _, pool_kwargs = adapter.build_connection_pool_key_attributes(_request(), bundle)

    context = pool_kwargs["ssl_context"]
    assert context is not server._ssl_context
    assert context.cert_store_stats() == ssl.create_default_context(cafile=bundle).cert_store_stats()
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname
    assert set_ciphers_calls[-1] == "DEFAULT@SECLEVEL=1"


def test_warning_on_weak_dh(server, caplog):
    """Test that a warning is logged when enabling weak DH keys"""
    with caplog.at_level(logging.WARNING):
        server.configure_ssl(allow_weak_dh=True)

    assert any(
        "Allowing weak Diffie-Hellman keys" in record.getMessage() for record in caplog.records
    ), "Expected warning about weak DH keys was not logged"
