from tableauserverclient.helpers.logging import logger

import os
import requests
import threading
import ssl
import weakref

from typing import Any, Callable, NamedTuple, Optional

from packaging.version import Version
from requests.adapters import HTTPAdapter
from tableauserverclient.server.endpoint import (
    Sites,
    Views,
    Users,
    Groups,
    Workbooks,
    Datasources,
    Projects,
    Auth,
    AuthFederation,
    Schedules,
    ServerInfo,
    Tasks,
    Subscriptions,
    Jobs,
    Metadata,
    Databases,
    Tables,
    Flows,
    FlowTasks,
    Webhooks,
    DataAccelerationReport,
    Favorites,
    DataAlerts,
    Fileuploads,
    FlowRuns,
    McpSiteSettings,
    Metrics,
    Endpoint,
    CustomViews,
    LinkedTasks,
    GroupSets,
    Tags,
    VirtualConnections,
    OIDC,
    Extensions,
)
from tableauserverclient.server.exceptions import (
    ServerInfoEndpointNotFoundError,
    EndpointUnavailableError,
)
from tableauserverclient.server.endpoint.exceptions import NotSignedInError

minimum_supported_server_version = "3.0"
default_server_version = "3.0"  # matches minimum_supported_server_version

# The REST API has used the "http://tableau.com/api" XML namespace since Tableau
# Server 8.3 (2015). Callers on older servers are unsupported.
NAMESPACE = "http://tableau.com/api"
_NAMESPACE_MAP = {"t": NAMESPACE}


def _weak_dh_context(verify=True) -> ssl.SSLContext:
    """
    Build the client context used by ``Server.configure_ssl(allow_weak_dh=True)``.

    ``verify`` follows the meaning it has in ``requests``: True uses the default trusted CAs, a string is
    the path of a CA bundle file or directory to trust instead, and False turns verification off. Only the
    OpenSSL security level differs from ``ssl.create_default_context()``.
    """
    if isinstance(verify, str) and os.path.isdir(verify):
        context = ssl.create_default_context(capath=verify)
    elif isinstance(verify, str):
        context = ssl.create_default_context(cafile=verify)
    else:
        context = ssl.create_default_context()
    if verify is False:
        context.check_hostname = False  # must come first, CERT_NONE is refused while it is on
        context.verify_mode = ssl.CERT_NONE
    # Python has no setting for the DH minimum size, so lower the security level instead
    context.set_ciphers("DEFAULT@SECLEVEL=1")
    return context


class _SSLContextAdapter(HTTPAdapter):
    """
    HTTPAdapter that hands an ``ssl.SSLContext`` to urllib3.

    ``requests`` only accepts a bool or a CA bundle path for ``verify``, so a context cannot be passed through
    ``http_options``. ``verify`` is still sent with every request and keeps its meaning: ``ssl_context`` serves
    ``verify=True``, and ``context_factory(verify)`` builds one for ``verify=False`` or a CA bundle path,
    because urllib3 would otherwise change the trust settings of the shared context.
    """

    def __init__(self, ssl_context: ssl.SSLContext, context_factory: Callable[[Any], ssl.SSLContext], *args, **kwargs):
        # must be set before super().__init__(), which calls init_poolmanager()
        self._ssl_context = ssl_context
        self._context_factory = context_factory
        self._contexts: dict[Any, ssl.SSLContext] = {True: ssl_context}
        super().__init__(*args, **kwargs)

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = self._ssl_context
        super().init_poolmanager(*args, **kwargs)

    def proxy_manager_for(self, proxy, **proxy_kwargs):
        # ssl_context covers the connection to the server through the proxy,
        # proxy_ssl_context the TLS connection to an HTTPS proxy itself.
        proxy_kwargs["ssl_context"] = self._ssl_context
        proxy_kwargs["proxy_ssl_context"] = self._ssl_context
        return super().proxy_manager_for(proxy, **proxy_kwargs)

    def build_connection_pool_key_attributes(self, request, verify, cert=None):
        host_params, pool_kwargs = super().build_connection_pool_key_attributes(request, verify, cert)
        if verify is False or isinstance(verify, str):
            if verify not in self._contexts:
                self._contexts[verify] = self._context_factory(verify)
            pool_kwargs["ssl_context"] = self._contexts[verify]
        return host_params, pool_kwargs


def _adapter_settings(adapter: HTTPAdapter) -> dict[str, Any]:
    """Return the retry and pool settings of ``adapter`` as arguments for a new ``HTTPAdapter``."""
    return {
        "pool_connections": adapter._pool_connections,  # type: ignore[attr-defined]
        "pool_maxsize": adapter._pool_maxsize,  # type: ignore[attr-defined]
        "max_retries": adapter.max_retries,
        "pool_block": adapter._pool_block,  # type: ignore[attr-defined]
    }


class _AuthState(NamedTuple):
    """
    Immutable bundle of the auth fields that must change together.

    The whole state is swapped by assigning a new instance, and a single
    reference assignment or read is atomic on every CPython build,
    free-threaded (no-GIL) builds included. Readers take one snapshot of
    ``Server._auth_state`` and destructure it, so they can never observe a
    token paired with the site or user of a different sign in.
    """

    site_id: Optional[str] = None
    user_id: Optional[str] = None
    auth_token: Optional[str] = None
    site_url: Optional[str] = None


class Server:
    """
    In the Tableau REST API, the server (https://MY-SERVER/) is the base or core
    of the URI that makes up the various endpoints or methods for accessing
    resources on the server (views, workbooks, sites, users, data sources, etc.)
    The TSC library provides a Server class that represents the server. You
    create a server instance to sign in to the server and to call the various
    methods for accessing resources.

    The Server class contains the attributes that represent the server on
    Tableau Server. After you create an instance of the Server class, you can
    sign in to the server and call methods to access all of the resources on the
    server.

    Parameters
    ----------
    server_address : str
        Specifies the address of the Tableau Server or Tableau Cloud (for
        example, https://MY-SERVER/).

    use_server_version : bool
        Specifies the version of the REST API to use (for example, '2.5'). When
        you use the TSC library to call methods that access Tableau Server, the
        version is passed to the endpoint as part of the URI
        (https://MY-SERVER/api/2.5/). Each release of Tableau Server supports
        specific versions of the REST API. New versions of the REST API are
        released with Tableau Server. By default, the value of version is set to
        '3.0', which corresponds to Tableau Server 2018.1. You can view or set
        this value. You might need to set this to a different value, for
        example, if you want to access features that are supported by the server
        and a later version of the REST API. For more information, see REST API
        Versions.

    http_options : dict, optional
        Additional options to pass to the requests library when making HTTP requests.

    session_factory : callable, optional
        A factory function that returns a requests.Session object. If not provided,
        requests.session is used.

    Examples
    --------
    >>> import tableauserverclient as TSC

    >>> # create a instance of server
    >>> server = TSC.Server('https://MY-SERVER')

    >>> # sign in, etc.

    >>> # change the REST API version to match the server
    >>> server.use_server_version()

    >>> # or change the REST API version to match a specific version
    >>> # for example, 2.8
    >>> # server.version = '2.8'

    >>> # if connecting to an older Tableau Server with weak DH keys (Python 3.12+ only)
    >>> server.configure_ssl(allow_weak_dh=True)  # Note: reduces security

    Notes
    -----
    A single Server instance may be shared across threads (for example with
    ``concurrent.futures.ThreadPoolExecutor``). Authentication state (the auth
    token, site and user IDs, and API version) is shared by all threads, while
    each thread transparently gets its own ``requests.Session`` for HTTP calls,
    since ``requests.Session`` itself is not guaranteed to be thread-safe. Sign
    in, and call ``use_server_version()`` if you need it, before spawning
    worker threads; signing out invalidates the sessions of all threads.
    ``session_factory`` may be called once per thread, so a custom factory
    should be safe to call concurrently. Call ``close()`` (or use the Server
    as a context manager) after worker threads finish to release the pooled
    HTTP connections of every thread's session.

    When using Python 3.12 or later with older versions of Tableau Server, you may encounter
    SSL errors related to weak Diffie-Hellman keys. This is because newer Python versions
    enforce stronger security requirements. You can temporarily work around this using
    configure_ssl(allow_weak_dh=True), but this reduces security and should only be used
    as a temporary measure until the server can be upgraded.

    TSC does not implement TLS itself; it relies on ``requests``, ``urllib3`` and
    Python's ``ssl`` module. Tableau services are moving to post-quantum TLS (TLS 1.3
    with ML-KEM key exchange), which requires a Python built against OpenSSL 3.5 or
    later. See https://tableau.github.io/server-client-python/docs/troubleshooting#tls-13-and-post-quantum-ml-kem-requirements
    for how to check your Python and what to do if the connection fails.
    """

    class PublishMode:
        """
        Enumerates the options that specify what happens when you publish a
        workbook or data source. The options are Overwrite, Append, or
        CreateNew.
        """

        Append = "Append"
        Overwrite = "Overwrite"
        CreateNew = "CreateNew"
        Replace = "Replace"

    def __init__(self, server_address, use_server_version=False, http_options=None, session_factory=None):
        self._auth_state = _AuthState()
        self._ssl_context = None

        # TODO: this needs to change to default to https, but without breaking existing code
        if not server_address.startswith("http://") and not server_address.startswith("https://"):
            server_address = "http://" + server_address

        self._server_address: str = server_address
        self._session_factory = session_factory or requests.session

        # Thread-safety machinery. requests.Session is not guaranteed to be
        # thread-safe (see psf/requests#2766), so each thread that makes calls
        # through this Server instance gets its own Session object, created
        # lazily from session_factory. The epoch counter invalidates every
        # thread's cached session when auth state is cleared (sign out). The
        # lock guards the epoch counter and the session WeakSet; auth state
        # itself is an immutable _AuthState swapped by reference and needs
        # no lock.
        self._session_lock = threading.Lock()
        self._session_epoch = 0
        self._thread_sessions = threading.local()
        # Weak references to every session created for any thread, so close()
        # can release their pooled connections. Weak so that sessions belonging
        # to threads that have exited can still be garbage collected.
        self._all_sessions: "weakref.WeakSet[requests.Session]" = weakref.WeakSet()

        self.auth = Auth(self)
        self.views = Views(self)
        self.users = Users(self)
        self.sites = Sites(self)
        self.groups = Groups(self)
        self.jobs = Jobs(self)
        self.workbooks = Workbooks(self)
        self.datasources = Datasources(self)
        self.favorites = Favorites(self)
        self.flows = Flows(self)
        self.flow_tasks = FlowTasks(self)
        self.projects = Projects(self)
        self.schedules = Schedules(self)
        self.server_info = ServerInfo(self)
        self.tasks = Tasks(self)
        self.subscriptions = Subscriptions(self)
        self.metadata = Metadata(self)
        self.databases = Databases(self)
        self.tables = Tables(self)
        self.webhooks = Webhooks(self)
        self.data_acceleration_report = DataAccelerationReport(self)
        self.data_alerts = DataAlerts(self)
        self.fileuploads = Fileuploads(self)
        self.flow_runs = FlowRuns(self)
        self.metrics = Metrics(self)
        self.mcp_site_settings = McpSiteSettings(self)
        self.custom_views = CustomViews(self)
        self.linked_tasks = LinkedTasks(self)
        self.group_sets = GroupSets(self)
        self.tags = Tags(self)
        self.virtual_connections = VirtualConnections(self)
        self.oidc = OIDC(self)
        self.auth_federation = AuthFederation(self)
        self.extensions = Extensions(self)

        self._http_options = dict()  # must set this before making a server call
        if http_options:
            self.add_http_options(http_options)

        self.validate_connection_settings()  # does not make an actual outgoing request

        # The constructor default is not a claim about the server. Site
        # attributes are version-gated only after this is set explicitly or
        # use_server_version() replaces it.
        self._version = default_server_version
        self._version_is_explicit = False
        self._use_server_version = use_server_version

    def validate_connection_settings(self):
        try:
            params = Endpoint(self).set_parameters(self._http_options, None, None, None, None)
            Endpoint.set_user_agent(params)
            if not self._server_address.startswith("http://") and not self._server_address.startswith("https://"):
                self._server_address = "http://" + self._server_address
            self.session.prepare_request(requests.Request("GET", url=self._server_address, params=self._http_options))
        except Exception as req_ex:
            raise ValueError("Server connection settings not valid", req_ex)

    def __repr__(self):
        return f"<TableauServerClient [Connection: {self.baseurl}, {self.server_info.serverInfo}]>"

    def add_http_options(self, options_dict: dict):
        try:
            options_dict.keys()  # reject non-mappings that dict.update would accept, such as lists of pairs
            self._http_options.update(options_dict)
        except Exception as be:
            # expected errors on invalid input:
            # 'set' object has no attribute 'keys', 'list' object has no attribute 'keys'
            # TypeError: cannot convert dictionary update sequence element #0 to a sequence (input is a tuple)
            raise ValueError(f"Invalid http options given: {options_dict}")

    def clear_http_options(self):
        self._http_options = dict()

    def _clear_auth(self):
        # swapping the whole immutable state in one assignment is atomic on
        # every CPython build, free-threaded (no-GIL) builds included
        self._auth_state = _AuthState()
        with self._session_lock:
            # Invalidate the cached session of every thread so state such as
            # cookies does not leak into a later sign in. Sessions are replaced
            # lazily on next use rather than closed here, so requests already
            # in flight on other threads are not disrupted (this matches the
            # previous behavior of re-assigning the shared session). The lock
            # guards the epoch increment, which is not atomic without the GIL.
            self._session_epoch += 1

    def _set_auth(self, site_id, user_id, auth_token, site_url=None):
        # swapping the whole immutable state in one assignment is atomic on
        # every CPython build, free-threaded (no-GIL) builds included, so
        # readers can never observe a partially-updated state
        self._auth_state = _AuthState(site_id, user_id, auth_token, site_url)

    # Backwards-compatible access to the individual auth fields. Existing code
    # (including this project's tests) reads and assigns these directly as a
    # sign-in shortcut. Each assignment swaps in a fully-formed state, so
    # readers never see torn fields; assigning fields one at a time is not
    # atomic as a group, though, so concurrent writers should use _set_auth.
    @property
    def _auth_token(self):
        return self._auth_state.auth_token

    @_auth_token.setter
    def _auth_token(self, value) -> None:
        self._auth_state = self._auth_state._replace(auth_token=value)

    @property
    def _site_id(self):
        return self._auth_state.site_id

    @_site_id.setter
    def _site_id(self, value) -> None:
        self._auth_state = self._auth_state._replace(site_id=value)

    @property
    def _user_id(self):
        return self._auth_state.user_id

    @_user_id.setter
    def _user_id(self, value) -> None:
        self._auth_state = self._auth_state._replace(user_id=value)

    @property
    def _site_url(self):
        return self._auth_state.site_url

    @_site_url.setter
    def _site_url(self, value) -> None:
        self._auth_state = self._auth_state._replace(site_url=value)

    def _determine_highest_version(self):
        old_version = self.version
        try:
            version = self.server_info.get().rest_api_version
        except (ServerInfoEndpointNotFoundError, EndpointUnavailableError) as e:
            logger.warning(
                f"Could not get version info from server: {e.__class__}{e}. "
                f"Servers older than REST API {minimum_supported_server_version} are not supported; "
                f"keeping version {old_version}."
            )
            version = None
        except Exception as e:
            logger.info(f"Could not get version info from server: {e.__class__}{e}")
            version = None
        logger.info(f"versions: {version}, {old_version}")
        return version or old_version

    def use_server_version(self):
        self.version = self._determine_highest_version()

    def use_highest_version(self):
        self.use_server_version()
        logger.info("use use_server_version instead")

    @property
    def version(self) -> str:
        return self._version

    @version.setter
    def version(self, value: str) -> None:
        self._version = value
        self._version_is_explicit = True

    def check_at_least_version(self, target: str):
        server_version = Version(self.version or default_server_version)
        target_version = Version(target)
        return server_version >= target_version

    def assert_at_least_version(self, comparison: str, reason: str):
        if not self.check_at_least_version(comparison):
            error = f"{reason} is not available in API version {self.version}. Requires {comparison}"
            raise EndpointUnavailableError(error)

    @property
    def baseurl(self):
        return f"{self._server_address}/api/{str(self.version)}"

    @property
    def namespace(self):
        return dict(_NAMESPACE_MAP)

    @property
    def auth_token(self):
        # read the state once: a second self._auth_state read could observe
        # a concurrent sign out and return None instead of raising
        token = self._auth_state.auth_token
        if token is None:
            error = "Missing authentication token. You must sign in first."
            raise NotSignedInError(error)
        return token

    @property
    def site_id(self):
        site_id = self._auth_state.site_id
        if site_id is None:
            error = "Missing site ID. You must sign in first."
            raise NotSignedInError(error)
        return site_id

    @property
    def site_url(self):
        site_url = self._auth_state.site_url
        if site_url is None:
            error = "Missing site URL. You must sign in first."
            raise NotSignedInError(error)
        return site_url

    @property
    def user_id(self):
        user_id = self._auth_state.user_id
        if user_id is None:
            error = "Missing user ID. You must sign in first."
            raise NotSignedInError(error)
        return user_id

    @property
    def server_address(self):
        return self._server_address

    @property
    def http_options(self):
        return self._http_options

    @property
    def session(self) -> requests.Session:
        """
        The requests.Session used for HTTP calls made by the current thread.

        requests.Session is not guaranteed to be thread-safe (see
        psf/requests#2766), so each thread that makes calls through this Server
        instance transparently gets its own Session object, created from
        ``session_factory``. Sessions are cached per thread, so a thread pool
        worker reuses its session (and its connection pool) across tasks.
        Signing out invalidates the cached sessions of all threads.
        """
        local = self._thread_sessions
        epoch = self._session_epoch
        if getattr(local, "session", None) is None or local.epoch != epoch:
            session = self._session_factory()
            self._mount_ssl_adapter(session)
            with self._session_lock:
                self._all_sessions.add(session)
            local.session = session
            # `epoch` was read before the factory ran: if a sign out happened
            # in between, local.epoch is already stale and the session will be
            # replaced on the next access.
            local.epoch = epoch
        return local.session

    # Backwards-compatible access to the pre-thread-safety private attribute.
    # Reading returns the current thread's session; assigning replaces the
    # CURRENT thread's session only (other threads keep sessions created by
    # session_factory), which preserves the common single-threaded pattern of
    # injecting a prepared session before making calls. The injected session
    # is registered so close() still reaches it.
    @property
    def _session(self) -> requests.Session:
        return self.session

    @_session.setter
    def _session(self, value: requests.Session) -> None:
        local = self._thread_sessions
        self._mount_ssl_adapter(value)
        with self._session_lock:
            self._all_sessions.add(value)
        local.session = value
        local.epoch = self._session_epoch

    def is_signed_in(self):
        return self._auth_state.auth_token is not None

    def _mount_ssl_adapter(self, session: requests.Session) -> None:
        """Make ``session`` use the context from configure_ssl(), or the default adapter if there is none."""
        current = session.adapters.get("https://")
        if isinstance(current, _SSLContextAdapter):
            if current._ssl_context is self._ssl_context:
                return
        elif self._ssl_context is None:
            return
        elif current is not None and type(current) is not HTTPAdapter:
            # replacing it would drop whatever the custom adapter does
            logger.warning(
                "The session has a custom %s for https://, so allow_weak_dh does not apply to it.",
                type(current).__name__,
            )
            return

        settings = _adapter_settings(current) if isinstance(current, HTTPAdapter) else {}
        if self._ssl_context is not None:
            session.mount("https://", _SSLContextAdapter(self._ssl_context, _weak_dh_context, **settings))
        else:
            session.mount("https://", HTTPAdapter(**settings))
        if current is not None:
            current.close()

    def configure_ssl(self, *, allow_weak_dh=False):
        """Configure SSL/TLS settings for the server connection.

        Parameters
        ----------
        allow_weak_dh : bool, optional
            If True, allows connections to servers with DH keys that are considered too small by modern Python versions.
            WARNING: This reduces security and should only be used as a temporary workaround.

        Notes
        -----
        Enabling this lowers OpenSSL's security level to 1 (``DEFAULT@SECLEVEL=1``). Python offers no
        setting for the DH key size alone, so the lower level applies to every algorithm and key size,
        not just Diffie-Hellman. It is applied to the HTTPS connections of every session of this server,
        including the connection to an HTTPS proxy, and is removed again by ``allow_weak_dh=False``.
        Call it before sending requests; connections that are already open keep their old settings.

        It replaces the adapter mounted on ``https://`` and keeps its ``max_retries`` and pool settings. If
        that adapter is a custom subclass of ``HTTPAdapter``, it stays in place, a warning is logged and the
        lower level does not apply. The same is true, without a warning, for a more specific mount such as
        ``session.mount("https://myserver.example/", ...)``, because requests prefers it over ``https://``.

        While it is enabled, the client also trusts the certificate store of the operating system, in
        addition to the CA bundle that requests uses.

        The context is built with ``ssl.create_default_context()``, so ``verify`` in ``http_options``
        keeps its usual meaning and the TLS version and key exchange group negotiation are left at
        their defaults. If you supply your own ``ssl.SSLContext`` instead, do not cap the TLS version
        or override the key exchange groups, or connections to services that require TLS 1.3 with
        ML-KEM will fail.
        """
        if allow_weak_dh:
            logger.warning(
                "WARNING: Allowing weak Diffie-Hellman keys. This reduces security and should only be used temporarily."
            )
            self._ssl_context = _weak_dh_context()
        else:
            # Remove any custom SSL context if we're reverting to default settings
            self._ssl_context = None
        with self._session_lock:
            sessions = list(self._all_sessions)
        for session in sessions:
            self._mount_ssl_adapter(session)

    def close(self) -> None:
        """
        Release the pooled HTTP connections held by every thread's session.

        Call this when you are done with the server, after any worker threads
        have finished their requests. Closing is a transport-level operation:
        it does not sign out, so the auth token remains valid on the server
        (use ``auth.sign_out()`` for that). The Server object remains usable
        after close; any subsequent call transparently creates a new session.
        """
        with self._session_lock:
            sessions = list(self._all_sessions)
            self._all_sessions.clear()
            # Invalidate every thread's cached (now closed) session so later
            # use creates a fresh one instead of hitting closed pools.
            self._session_epoch += 1
        for session in sessions:
            session.close()

    def __enter__(self) -> "Server":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        # Note: does not sign out. server.auth.sign_in() already returns a
        # context manager that signs out; nesting the two composes cleanly:
        #     with TSC.Server(...) as server:
        #         with server.auth.sign_in(auth):
        #             ...
        self.close()
