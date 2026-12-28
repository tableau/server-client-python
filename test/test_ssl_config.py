import logging
import socket
import ssl
import threading
from unittest.mock import MagicMock

import pytest
import requests

import tableauserverclient as TSC


@pytest.fixture(scope="function")
def server():
    """Fixture to create a TSC.Server instance for testing."""
    server = TSC.Server("http://test", False)

    # Fake signin
    server._site_id = "dad65087-b08b-4603-af4e-2887b8aafc67"
    server._auth_token = "j80k54ll2lfMZ0tv97mlPvvSCRyD0DOM"

    return server


def _https_adapter(server):
    return server.session.get_adapter("https://example.com")


def _accept_one() -> int:
    """Accept one TCP connection so the client gets far enough to start TLS."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    port = sock.getsockname()[1]

    def run():
        try:
            connection, _ = sock.accept()
            try:
                connection.recv(16)
            finally:
                connection.close()
        finally:
            sock.close()

    threading.Thread(target=run, daemon=True).start()
    return port


def test_default_ssl_config(server):
    """Test that by default, no custom SSL context is used"""
    assert server._ssl_context is None
    assert "verify" not in server.http_options
    assert not hasattr(_https_adapter(server), "ssl_context")


def test_weak_dh_config(server, monkeypatch):
    """Test that weak DH keys can be allowed when configured"""
    mock_context = MagicMock()
    mock_create_context = MagicMock(return_value=mock_context)
    monkeypatch.setattr("ssl.create_default_context", mock_create_context)

    server.configure_ssl(allow_weak_dh=True)

    mock_create_context.assert_called_once()
    mock_context.set_ciphers.assert_called_once_with("DEFAULT@SECLEVEL=1")
    adapter = _https_adapter(server)
    assert isinstance(adapter.ssl_context, ssl.SSLContext)
    assert adapter.ssl_context.check_hostname is False
    assert 0 == adapter.ssl_context.cert_store_stats()["x509"]
    assert mock_context == adapter.proxy_ssl_context
    assert adapter.ssl_context == adapter.poolmanager.connection_pool_kw["ssl_context"]
    assert "verify" not in server.http_options


def test_weak_dh_config_real_context(server, monkeypatch):
    """The weak-DH path must succeed against a real SSLContext, not only a mock."""
    calls = []
    real_set_ciphers = ssl.SSLContext.set_ciphers

    def record_set_ciphers(self, cipher_string):
        calls.append(cipher_string)
        return real_set_ciphers(self, cipher_string)

    monkeypatch.setattr(ssl.SSLContext, "set_ciphers", record_set_ciphers)

    server.configure_ssl(allow_weak_dh=True)

    adapter = _https_adapter(server)
    context = adapter.ssl_context
    proxy_context = adapter.proxy_ssl_context
    assert ["DEFAULT@SECLEVEL=1", "DEFAULT@SECLEVEL=1"] == calls
    assert isinstance(context, ssl.SSLContext)
    assert context.check_hostname is False
    assert ssl.create_default_context().verify_flags == context.verify_flags
    assert 0 == context.cert_store_stats()["x509"]
    assert context.get_ciphers()
    assert isinstance(proxy_context, ssl.SSLContext)
    assert context is not proxy_context
    assert 0 < proxy_context.cert_store_stats()["x509"]
    assert "verify" not in server.http_options


def test_weak_dh_https_request_does_not_use_context_as_verify(server):
    """An HTTPS call must reach the socket, not fail treating the context as a CA path."""
    server.configure_ssl(allow_weak_dh=True)

    with pytest.raises(requests.exceptions.ConnectionError):
        server.session.get("https://127.0.0.1:1", timeout=1)


def test_weak_dh_verify_false_reaches_the_handshake(server):
    """verify=False must not raise because the context still has hostname checking on."""
    server.configure_ssl(allow_weak_dh=True)
    port = _accept_one()

    with pytest.raises(requests.exceptions.RequestException):
        server.session.get(f"https://127.0.0.1:{port}", timeout=2, verify=False)


def test_weak_dh_verify_path_replaces_trust_store(server):
    """A custom CA bundle is the origin context's only trust store."""
    bundle = requests.certs.where()
    reference = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    reference.check_hostname = False
    reference.load_verify_locations(bundle)
    system_roots = ssl.create_default_context().cert_store_stats()["x509"]

    server.configure_ssl(allow_weak_dh=True)
    context = server._ssl_context
    assert 0 == context.cert_store_stats()["x509"]
    port = _accept_one()
    with pytest.raises(requests.exceptions.RequestException):
        server.session.get(f"https://127.0.0.1:{port}", timeout=2, verify=bundle)

    loaded = context.cert_store_stats()["x509"]
    assert reference.cert_store_stats()["x509"] == loaded
    assert loaded < system_roots


def test_weak_dh_proxy_manager_uses_separate_contexts(server):
    """The origin and the HTTPS proxy keep separate contexts at security level 1."""
    server.configure_ssl(allow_weak_dh=True)

    adapter = _https_adapter(server)
    manager = adapter.proxy_manager_for("http://127.0.0.1:9")
    assert server._ssl_context == manager.connection_pool_kw["ssl_context"]
    assert server._proxy_ssl_context == manager.proxy_ssl_context
    assert server._ssl_context is not server._proxy_ssl_context


def test_weak_dh_preserves_verify_option(server):
    """Certificate checking stays under the caller's verify setting."""
    server.add_http_options({"verify": False})

    server.configure_ssl(allow_weak_dh=True)
    assert False is server.http_options["verify"]

    server.configure_ssl(allow_weak_dh=False)
    assert False is server.http_options["verify"]
    assert server._ssl_context is None
    assert server._proxy_ssl_context is None


def test_weak_dh_applies_to_sessions_created_later(server):
    """Sessions created after configuration, including injected ones, get the adapter."""
    server.configure_ssl(allow_weak_dh=True)
    context = server._ssl_context

    server._session_epoch += 1
    assert context == _https_adapter(server).ssl_context

    server._session = requests.Session()
    assert context == _https_adapter(server).ssl_context


def test_disable_weak_dh_config(server, monkeypatch):
    """Test that SSL config can be reset to defaults"""
    mock_context = MagicMock()
    mock_create_context = MagicMock(return_value=mock_context)
    monkeypatch.setattr("ssl.create_default_context", mock_create_context)

    # First enable weak DH
    server.configure_ssl(allow_weak_dh=True)
    assert server._ssl_context is not None
    assert hasattr(_https_adapter(server), "ssl_context")

    # Then disable it
    server.configure_ssl(allow_weak_dh=False)
    assert server._ssl_context is None
    assert server._proxy_ssl_context is None
    assert "verify" not in server.http_options
    assert not hasattr(_https_adapter(server), "ssl_context")


def test_warning_on_weak_dh(server, monkeypatch, caplog):
    """Test that a warning is logged when enabling weak DH keys"""
    mock_context = MagicMock()
    mock_create_context = MagicMock(return_value=mock_context)
    monkeypatch.setattr("ssl.create_default_context", mock_create_context)

    with caplog.at_level(logging.WARNING):
        server.configure_ssl(allow_weak_dh=True)

    assert any(
        "Allowing weak Diffie-Hellman keys" in record.getMessage() for record in caplog.records
    ), "Expected warning about weak DH keys was not logged"
