from tableauserverclient.helpers.logging import logger

import requests
import threading
import ssl
import weakref

from typing import Any, NamedTuple, Optional

from defusedxml.ElementTree import fromstring, ParseError
from packaging.version import Version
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

_PRODUCT_TO_REST_VERSION = {
    "10.0": "2.3",
    "9.3": "2.2",
    "9.2": "2.1",
    "9.1": "2.0",
    "9.0": "2.0",
}

minimum_supported_server_version = "2.3"
default_server_version = "2.4"  # first version that dropped the legacy auth endpoint

# The REST API has used the "http://tableau.com/api" XML namespace since Tableau
# Server 8.3 (2015). Callers on older servers are unsupported.
NAMESPACE = "http://tableau.com/api"
_NAMESPACE_MAP = {"t": NAMESPACE}


def _origin_context_for_weak_dh() -> ssl.SSLContext:
    """Client context at security level 1, with no CA certificates loaded.

    ``check_hostname`` is off so urllib3 can set ``CERT_NONE`` when the caller
    passes ``verify=False``. With verification left on, urllib3 checks the
    hostname itself. Trust roots are left empty: urllib3 adds only the CA
    bundle selected by ``verify``, instead of appending it to the system store.
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    # Match create_default_context()'s chain-building flags. The constructor
    # does not set them, and skipping them would accept chains the default
    # context rejects.
    partial_chain = getattr(ssl, "VERIFY_X509_PARTIAL_CHAIN", 0)
    strict = getattr(ssl, "VERIFY_X509_STRICT", 0)
    if partial_chain or strict:
        context.verify_flags |= partial_chain | strict
    context.set_ciphers("DEFAULT@SECLEVEL=1")
    return context


def _proxy_context_for_weak_dh() -> ssl.SSLContext:
    """Default client context at security level 1, for the TLS hop to an HTTPS proxy.

    urllib3 does not load CA certificates into a caller-supplied proxy context,
    so this one keeps the system trust store from ``create_default_context()``.
    """
    context = ssl.create_default_context()
    context.set_ciphers("DEFAULT@SECLEVEL=1")
    return context


class _SSLContextAdapter(requests.adapters.HTTPAdapter):
    """Use caller-supplied SSL contexts for HTTPS requests and HTTPS proxies.

    ``requests`` accepts only a boolean or a CA-bundle path as ``verify``. The
    contexts have to be installed on the connection pool instead. The origin
    and the proxy each get their own context so a custom CA bundle or
    ``verify=False`` on the origin does not change how the proxy is trusted.
    """

    def __init__(self, ssl_context: ssl.SSLContext, proxy_ssl_context: ssl.SSLContext, **kwargs: Any) -> None:
        self.ssl_context = ssl_context
        self.proxy_ssl_context = proxy_ssl_context
        super().__init__(**kwargs)

    def init_poolmanager(self, connections: int, maxsize: int, block: bool = False, **pool_kwargs: Any) -> None:
        pool_kwargs["ssl_context"] = self.ssl_context
        super().init_poolmanager(connections, maxsize, block, **pool_kwargs)

    def proxy_manager_for(self, proxy: str, **proxy_kwargs: Any) -> Any:
        proxy_kwargs["ssl_context"] = self.ssl_context
        proxy_kwargs["proxy_ssl_context"] = self.proxy_ssl_context
        return super().proxy_manager_for(proxy, **proxy_kwargs)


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
        '2.3', which corresponds to Tableau Server 10.0. You can view or set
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
        self._proxy_ssl_context = None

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

    def _get_legacy_version(self):
        # the serverInfo call was introduced in 2.4, earlier than that we have this different call
        response = self.session.get(self.server_address + "/auth?format=xml")
        try:
            info_xml = fromstring(response.content)
        except ParseError as parseError:
            logger.info(parseError)
            logger.info("Could not read server version info. The server may not be running or configured.")
            return self.version
        prod_version = info_xml.find(".//product_version").text
        version = _PRODUCT_TO_REST_VERSION.get(prod_version, minimum_supported_server_version)
        return version

    def _determine_highest_version(self):
        try:
            old_version = self.version
            version = self.server_info.get().rest_api_version
        except ServerInfoEndpointNotFoundError as e:
            logger.info(f"Could not get version info from server: {e.__class__}{e}")
            version = self._get_legacy_version()
        except EndpointUnavailableError as e:
            logger.info(f"Could not get version info from server: {e.__class__}{e}")
            version = self._get_legacy_version()
        except Exception as e:
            logger.info(f"Could not get version info from server: {e.__class__}{e}")
            version = None
        logger.info(f"versions: {version}, {old_version}")
        return version or old_version

    def use_server_version(self):
        self.version = self._determine_highest_version()

    def use_highest_version(self):
        self.use_server_version()
        logger.info("use use_server_version instead", DeprecationWarning)

    @property
    def version(self) -> str:
        return self._version

    @version.setter
    def version(self, value: str) -> None:
        self._version = value
        self._version_is_explicit = True

    def check_at_least_version(self, target: str):
        server_version = Version(self.version or "2.4")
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
            with self._session_lock:
                self._all_sessions.add(session)
                self._install_ssl_adapter(session)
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
        with self._session_lock:
            self._all_sessions.add(value)
            self._install_ssl_adapter(value)
        local.session = value
        local.epoch = self._session_epoch

    def is_signed_in(self):
        return self._auth_state.auth_token is not None

    def configure_ssl(self, *, allow_weak_dh=False):
        """Configure SSL/TLS settings for the server connection.

        Parameters
        ----------
        allow_weak_dh : bool, optional
            If True, build a context at OpenSSL security level 1 so connections succeed
            against servers whose Diffie-Hellman key is shorter than OpenSSL 3's default
            (2048 bits). This also lowers the minimum strength required of other algorithms.
            WARNING: This reduces security and should only be used as a temporary workaround.

        Notes
        -----
        The origin context uses the same TLS version and key-exchange defaults as
        ``ssl.SSLContext(PROTOCOL_TLS_CLIENT)`` and only lowers the OpenSSL security
        level. It starts with no CA certificates, so ``verify`` still decides the trust
        store: ``True`` uses the default bundle, a path uses that bundle alone, and
        ``False`` turns verification off. A separate context, with the system trust
        store, is used for the TLS connection to an HTTPS proxy. If you supply your
        own ``ssl.SSLContext`` instead, do not cap the TLS version or override the key
        exchange groups, or connections to services that require TLS 1.3 with ML-KEM
        will fail.
        """
        if allow_weak_dh:
            logger.warning(
                "WARNING: Allowing weak Diffie-Hellman keys. This reduces security and should only be used temporarily."
            )
            # OpenSSL 3's default security level rejects DH keys under 2048 bits
            # (ssl.SSLError: DH_KEY_TOO_SMALL on older Tableau Server). Level 1
            # allows 1024-bit DH. It does not change the TLS version or groups.
            context = _origin_context_for_weak_dh()
            proxy_context = _proxy_context_for_weak_dh()
        else:
            context = None
            proxy_context = None
        # Hold the session lock while publishing the contexts so a session created
        # concurrently is mounted with the same contexts it observes.
        with self._session_lock:
            self._ssl_context = context
            self._proxy_ssl_context = proxy_context
            for session in list(self._all_sessions):
                self._install_ssl_adapter(session)

    def _install_ssl_adapter(self, session: requests.Session) -> None:
        """Mount the weak-DH adapter, or restore the default HTTPS adapter.

        The caller holds ``_session_lock``. Sessions that never received this
        adapter are left alone, so a custom ``session_factory`` keeps its own
        HTTPS adapter until weak DH is enabled.
        """
        https_prefix = "https://"
        if self._ssl_context is not None and self._proxy_ssl_context is not None:
            session.mount(https_prefix, _SSLContextAdapter(self._ssl_context, self._proxy_ssl_context))
            return
        if isinstance(session.get_adapter(https_prefix), _SSLContextAdapter):
            session.mount(https_prefix, requests.adapters.HTTPAdapter())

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
