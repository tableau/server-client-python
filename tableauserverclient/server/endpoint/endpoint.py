from email.message import Message
import io
import os
from contextlib import closing
from urllib.parse import ParseResult, urljoin, urlparse, urlunparse
from tableauserverclient import datetime_helpers as datetime

import abc
from packaging.version import Version
from functools import wraps
from xml.etree.ElementTree import ParseError
from collections.abc import Iterator
from typing import (
    Any,
    Callable,
    Concatenate,
    Generic,
    Optional,
    ParamSpec,
    TYPE_CHECKING,
    TypeVar,
    Union,
)
import requests
from requests.structures import CaseInsensitiveDict
from typing_extensions import Self

from tableauserverclient.config import BYTES_PER_MB, config
from tableauserverclient.models.pagination_item import PaginationItem
from tableauserverclient.server.request_options import RequestOptions, RequestOptionsBase
from tableauserverclient.filesys_helpers import make_download_path, open_new_file, to_download_filename, to_filename

from tableauserverclient.server.endpoint.exceptions import (
    FailedSignInError,
    ServerResponseError,
    InternalServerError,
    NonXMLResponseError,
    NotSignedInError,
    RedirectError,
)
from tableauserverclient.server.exceptions import EndpointUnavailableError

from tableauserverclient.server.query import QuerySet
from tableauserverclient import helpers, get_versions

from tableauserverclient.helpers.logging import logger

if TYPE_CHECKING:
    from tableauserverclient.server.server import Server
    from requests import Response


Success_codes = [200, 201, 202, 204]

# 301/302/303/307/308 all indicate the caller should re-request at a new URL.
# `requests`' default handler converts POST -> GET on 301/302/303, which drops
# the POST body and breaks sign-in / addusers / publish / any write endpoint
# whose target sits behind a redirect. We disable that and walk the chain
# manually, keeping the original method and body across every hop.
#
# RFC 7231 §6.4.4 says 303 SHOULD change the method to GET on retry. We do NOT
# follow that recommendation, deliberately: Tableau Server does not emit 303
# for POST endpoints in normal operation (writes redirect via 301/302 in
# proxy/HA setups), and preserving the method + body uniformly is the
# behavior that fixes the reported bug (#1127). If a Tableau deployment ever
# starts emitting 303 for writes, revisit; treating it identically today is
# a conscious deviation, not an oversight.
Redirect_codes = [301, 302, 303, 307, 308]

XML_CONTENT_TYPE = "text/xml"
JSON_CONTENT_TYPE = "application/json"

CONTENT_TYPE_HEADER = "content-type"
TABLEAU_AUTH_HEADER = "x-tableau-auth"
USER_AGENT_HEADER = "User-Agent"


def _normalized_host(parsed: ParseResult) -> str:
    # The host without brackets or user info, lowercased (RFC 3986) except for an IPv6 zone ID, which names a
    # network interface and can be case-sensitive. urlparse().hostname lowercases the zone ID, so read the host
    # from the netloc.
    host_and_port = parsed.netloc.rpartition("@")[2]
    if host_and_port.startswith("["):
        host = host_and_port[1:].partition("]")[0]
    else:
        host = host_and_port.partition(":")[0]
    name, percent, zone = host.partition("%")
    return name.lower() + percent + zone


def _http_host_and_port(parsed: ParseResult) -> tuple[str, int]:
    # Lowercased hostname (RFC 3986) and port, with an implicit port read as 80,
    # so http://host and http://host:80 compare equal. urlparse does not
    # normalize IDN, so a unicode and a punycode spelling of one host compare
    # as different; that only means the address is not promoted.
    return (_normalized_host(parsed), parsed.port or 80)


def _https_address(stored: ParseResult, target: ParseResult) -> str:
    # The stored http:// address with its scheme and host:port swapped for the
    # redirect target's, so a path prefix and any user info in the stored address
    # survive. An explicit :443 is dropped since it is the https default.
    host = _normalized_host(target)
    if ":" in host:  # IPv6 literal: urlparse strips the brackets
        host = f"[{host}]"
    port = f":{target.port}" if target.port and target.port != 443 else ""
    user_info = stored.netloc.rpartition("@")[0]
    netloc = f"{user_info}@{host}{port}" if user_info else f"{host}{port}"
    return urlunparse(stored._replace(scheme="https", netloc=netloc))


def _without_user_info(address: str) -> str:
    # The address with any user:password@ removed, for log messages.
    parsed = urlparse(address)
    return urlunparse(parsed._replace(netloc=parsed.netloc.rpartition("@")[2]))


_CREDENTIAL_HEADERS = {TABLEAU_AUTH_HEADER, "authorization", "cookie"}
_CREDENTIAL_PARAMETERS = ("cookies", "auth")


def _host_and_port(url: str) -> str:
    # hostname[:port] only: never userinfo, so URLs like https://user:pw@host stay out of logs
    parsed = urlparse(url)
    host = parsed.hostname or ""
    if ":" in host:
        host = f"[{host}]"  # IPv6 literal
    try:
        port = parsed.port
    except ValueError:
        port = None
    return f"{host}:{port}" if port else host


def _should_strip_credentials(session: Any, old_url: str, new_url: str) -> bool:
    """Return True when a redirect from old_url to new_url must not carry the session's credentials.

    Delegates to requests' Session.should_strip_auth, which does not read session state. A
    session_factory may return an object that is not a requests.Session, so use a plain
    Session for the decision in that case.
    """
    if not isinstance(session, requests.Session):
        session = requests.Session()
    return session.should_strip_auth(old_url, new_url)


def _without_credentials(parameters: dict[str, Any]) -> dict[str, Any]:
    stripped = {k: v for k, v in parameters.items() if k not in _CREDENTIAL_PARAMETERS}
    stripped["headers"] = {
        k: v for k, v in (parameters.get("headers") or {}).items() if k.lower() not in _CREDENTIAL_HEADERS
    }
    return stripped


class Endpoint:
    def __init__(self, parent_srv: "Server"):
        self.parent_srv = parent_srv

    async_response = None

    @staticmethod
    def set_parameters(http_options, auth_token, content, content_type, parameters) -> dict[str, Any]:
        parameters = parameters or {}
        parameters.update(http_options)
        if "headers" not in parameters:
            parameters["headers"] = {}

        if auth_token is not None:
            parameters["headers"][TABLEAU_AUTH_HEADER] = auth_token
        if content_type is not None:
            parameters["headers"][CONTENT_TYPE_HEADER] = content_type

        Endpoint.set_user_agent(parameters)
        if content is not None:
            parameters["data"] = content
        return parameters or {}

    @staticmethod
    def set_user_agent(parameters):
        if "headers" not in parameters:
            parameters["headers"] = {}
        if USER_AGENT_HEADER not in parameters["headers"]:
            if USER_AGENT_HEADER in parameters:
                parameters["headers"][USER_AGENT_HEADER] = parameters[USER_AGENT_HEADER]
            else:
                # only set the TSC user agent if not already populated
                _client_version: str | None = get_versions()["version"]
                parameters["headers"][USER_AGENT_HEADER] = f"Tableau Server Client/{_client_version}"

        # result: parameters["headers"]["User-Agent"] is set
        # return explicitly for testing only
        return parameters

    def _blocking_request(self, method, url, parameters={}) -> "Response | Exception | None":
        response = None
        logger.debug(f"[{datetime.timestamp()}] Begin blocking request to {url}")
        try:
            response = method(url, **parameters)
            logger.debug(f"[{datetime.timestamp()}] Call finished")
        except Exception as e:
            logger.debug(f"Error making request to server: {e}")
            raise e
        return response

    def _blocking_request_without_session_credentials(self, method, url, parameters) -> "Response":
        """Send one request on the method's session without the session's credentials.

        Session.request merges session.auth, session.headers and the session cookie jar into
        every request, which would put them back after _without_credentials removed them from
        the per-request parameters. Build the prepared request directly instead (Request.prepare
        does not consult the session) and hand it to Session.send. The session's adapters,
        proxies, verify and cert settings still apply; its auth, cookie jar and credential
        headers are not used. Non-credential session headers (for example Accept) are kept.
        Session.send stores the response's cookies in the session cookie jar, so the jar can
        gain the other host's cookies. The jar matches on domain and path, not port, so a
        later request to the original host sends them when the redirect only changed the
        port or scheme of the same host; they stay out of requests to the original host
        when the redirect went to a different hostname.
        Session-level params and hooks are not applied on this path (TSC uses neither).
        """
        session = getattr(method, "__self__", None)
        if not isinstance(session, requests.Session):
            session = self.parent_srv.session
        method_name = getattr(method, "__name__", "REQUEST").upper()
        options = dict(parameters)
        headers = CaseInsensitiveDict(
            {k: v for k, v in session.headers.items() if k.lower() not in _CREDENTIAL_HEADERS}
        )
        headers.update({k: v for k, v in (options.pop("headers", None) or {}).items() if v is not None})
        request = requests.Request(
            method_name,
            url,
            headers=headers,
            files=options.pop("files", None),
            data=options.pop("data", None),
            json=options.pop("json", None),
            params=options.pop("params", None),
            hooks=options.pop("hooks", None),
        )
        prepared = request.prepare()
        send_kwargs: dict[str, Any] = dict(
            session.merge_environment_settings(
                prepared.url,
                options.pop("proxies", None) or {},
                options.pop("stream", None),
                options.pop("verify", None),
                options.pop("cert", None),
            )
        )
        send_kwargs["timeout"] = options.pop("timeout", None)
        send_kwargs["allow_redirects"] = False
        options.pop("allow_redirects", None)
        if options:
            raise TypeError(f"Unsupported request option(s) on a redirect hop: {', '.join(sorted(options))}")
        logger.debug(
            f"[{datetime.timestamp()}] Begin blocking request to {_host_and_port(url)} without session credentials"
        )
        return session.send(prepared, **send_kwargs)

    def send_request_while_show_progress_threaded(
        self, method, url, parameters={}, request_timeout=None
    ) -> "Response | Exception | None":
        return self._blocking_request(method, url, parameters)

    def _make_request(
        self,
        method: Callable[..., "Response"],
        url: str,
        content: bytes | None = None,
        auth_token: str | None = None,
        content_type: str | None = None,
        parameters: dict[str, Any] | None = None,
    ) -> "Response":
        parameters = Endpoint.set_parameters(
            self.parent_srv.http_options, auth_token, content, content_type, parameters
        )
        # Manual redirect handling: see Redirect_codes comment. `requests`
        # follows 301/302/303 by converting POST to GET (RFC-conforming but
        # loses the body). We default it off here and re-issue the same
        # method ourselves in _follow_redirect_if_any. Use setdefault so a
        # caller who has a specific reason to override (e.g. a security
        # policy that says "fail loudly on any redirect, don't silently
        # follow it") can pass allow_redirects=True or =False on their
        # http_options and have it respected -- the manual redirect walk
        # is a default, not a mandate.
        parameters.setdefault("allow_redirects", False)

        logger.debug(f"request method {method.__name__}, url: {url}")
        if content:
            redacted = helpers.strings.redact_xml(content[:200])
            # this needs to be under a trace or something, it's a LOT
            # logger.debug("request content: {}".format(redacted))

        # a request can, for stuff like publishing, spin for ages waiting for a response.
        # we need some user-facing activity so they know it's not dead.
        request_timeout = self.parent_srv.http_options.get("timeout") or 0
        server_response: "Response | Exception | None" = self.send_request_while_show_progress_threaded(
            method, url, parameters, request_timeout
        )
        logger.debug(f"[{datetime.timestamp()}] Async request returned: received {server_response}")
        # is this blocking retry really necessary? I guess if it was just the threading messing it up?
        if server_response is None:
            logger.debug(server_response)
            logger.debug(f"[{datetime.timestamp()}] Async request failed: retrying")
            server_response = self._blocking_request(method, url, parameters)
        if server_response is None:
            logger.debug(f"[{datetime.timestamp()}] Request failed")
            raise RuntimeError
        if isinstance(server_response, Exception):
            raise server_response
        server_response, url = self._follow_redirect_if_any(method, url, parameters, server_response)
        self._check_status(server_response, url)

        loggable_response = self.log_response_safely(server_response, stream=bool(parameters.get("stream")))
        logger.debug(f"Server response from {url}")
        # uncomment the following to log full responses in debug mode
        # BE CAREFUL WHEN SHARING THESE RESULTS - MAY CONTAIN YOUR SENSITIVE DATA
        # logger.debug(loggable_response)

        return server_response

    def _follow_redirect_if_any(
        self,
        method: Callable[..., "Response"],
        url: str,
        parameters: dict[str, Any],
        server_response: "Response",
    ) -> tuple["Response", str]:
        # Walk a 301/302/303/307/308 chain up to session.max_redirects hops,
        # preserving method and body. Rejects HTTPS -> HTTP scheme downgrades
        # (silent security regression). Raises RedirectError on a missing
        # Location header instead of the KeyError requests emits deep in its
        # internals, and on exceeding the session hop limit.
        try:
            max_hops = int(self.parent_srv.session.max_redirects)
        except (AttributeError, TypeError):
            max_hops = 30  # requests' library default
        current_url = url
        response = server_response
        # Not a redirect? Return immediately regardless of max_hops (including 0).
        if response.status_code not in Redirect_codes:
            return response, current_url
        # Preserve requests' `response.history` semantics: the intermediate 3xx
        # responses in receipt order, with the final non-3xx response as the
        # returned value. Callers doing forensic debugging on `.history` see
        # the same shape they would from requests' native follower.
        history: list["Response"] = []
        left_original_host = False
        method_name = getattr(method, "__name__", "REQUEST").upper()
        for _ in range(max_hops):
            location = response.headers.get("Location")
            if not location:
                raise RedirectError(
                    f"{method_name} {current_url} returned HTTP {response.status_code} "
                    f"without a Location header; can't follow the redirect."
                )
            # Support relative Locations per RFC 7231. urlparse raises ValueError
            # when asked for a port that is not a number in 0-65535.
            try:
                next_url = urljoin(current_url, location)
                urlparse(next_url).port
            except ValueError as e:
                raise RedirectError(
                    f"{method_name} {urlparse(current_url).hostname} returned HTTP {response.status_code} "
                    f"with a Location header that is not a valid URL ({e}); can't follow the redirect."
                ) from e
            current_scheme = urlparse(current_url).scheme
            next_scheme = urlparse(next_url).scheme
            if current_scheme == "https" and next_scheme == "http":
                raise RedirectError(
                    f"Refusing to follow redirect from {current_url} to {next_url}: "
                    f"HTTPS -> HTTP scheme downgrade would send request data over plaintext."
                )
            # http -> https upgrade on the same host: promote the stored server
            # address so subsequent requests skip this redirect round-trip.
            # Two comparisons here:
            #   * current vs next: same hostname across schemes, compared
            #     case-insensitively (RFC 3986). The port is not compared
            #     because the scheme default differs; the promoted address
            #     takes the target's port (for example https on 8443).
            #   * old_address vs current: the stored address and the request
            #     that was redirected are the same http host and port.
            #     http://host and http://host:80 compare equal.
            # The promoted address keeps the stored address's path prefix.
            if current_scheme == "http" and next_scheme == "https":
                current_parsed = urlparse(current_url)
                next_parsed = urlparse(next_url)
                current_host = _normalized_host(current_parsed)
                next_host = _normalized_host(next_parsed)
                if current_host and current_host == next_host:
                    old_address = self.parent_srv._server_address
                    old_parsed = urlparse(old_address)
                    if old_parsed.scheme == "http" and _http_host_and_port(old_parsed) == _http_host_and_port(
                        current_parsed
                    ):
                        new_address = _https_address(old_parsed, next_parsed)
                        self.parent_srv._server_address = new_address
                        logger.info(
                            f"Server redirected to HTTPS; updated server address to {_without_user_info(new_address)}"
                        )
            # Method and body follow every redirect, so a sign_in redirected to
            # another host sends its credentials there. The downgrade check above
            # refuses https -> http, so a request that started on https never goes
            # out over plaintext; a request that started on http can follow an
            # http redirect to another host in the clear. Credentials that belong to
            # the session (the X-Tableau-Auth token, Authorization and Cookie headers,
            # cookies and auth options, session.auth, session.headers and the session
            # cookie jar) are only sent while the redirect stays on the same host.
            # Once a hop leaves it, every later hop of the chain is sent without them.
            # The decision is requests' own Session.should_strip_auth: it strips on a
            # hostname, port or scheme change, except http:80 -> https:443. So a
            # same-host redirect to or from a non-standard port (http://h:8080 ->
            # https://h, http://h -> https://h:8443) stops sending session credentials,
            # even though the server address promotion above still happens and later
            # requests use the new address.
            # The two checks are separate on purpose: the promotion above only moves
            # an http address to its https form, while should_strip_auth gates credentials.
            if not left_original_host and _should_strip_credentials(self.parent_srv.session, current_url, next_url):
                logger.warning(
                    f"Following redirect from host {_host_and_port(current_url)} to a different host "
                    f"{_host_and_port(next_url)}; not sending session credentials"
                )
                parameters = _without_credentials(parameters)
                left_original_host = True
            logger.debug(f"Following {response.status_code} redirect: {current_url} -> {next_url}")
            history.append(response)
            current_url = next_url
            next_response: "Response | Exception | None"
            if left_original_host:
                next_response = self._blocking_request_without_session_credentials(method, current_url, parameters)
            else:
                next_response = self._blocking_request(method, current_url, parameters)
            if next_response is None:
                raise RuntimeError(f"No response after redirect to {current_url}")
            if isinstance(next_response, Exception):
                # _blocking_request already re-raises via except -> raise, so this
                # branch is defensive; keep it to satisfy the Response|Exception|None
                # return type.
                raise next_response
            response = next_response
            if response.status_code not in Redirect_codes:
                response.history = history
                return response, current_url
        # Still a redirect after max_hops hops -> loop / misconfiguration.
        raise RedirectError(
            f"Exceeded {max_hops} redirect hops starting from {url}; last URL attempted was {current_url}. "
            f"Increase session.max_redirects if this is legitimate."
        )

    def _check_status(self, server_response: "Response", url: str | None = None):
        logger.debug(f"Response status: {server_response}")
        if not hasattr(server_response, "status_code"):
            raise OSError("Response is not a http response?")
        if server_response.status_code >= 500:
            raise InternalServerError(server_response, url)
        elif server_response.status_code not in Success_codes:
            try:
                if server_response.status_code == 401:
                    # TODO: catch this in server.py and attempt to sign in again, in case it's a session expiry
                    raise FailedSignInError.from_response(server_response.content, self.parent_srv.namespace, url)

                raise ServerResponseError.from_response(server_response.content, self.parent_srv.namespace, url)
            except ParseError:
                # This will happen if we get a non-success HTTP code that doesn't return an xml error object
                # e.g. metadata endpoints, 503 pages, totally different servers
                # we convert this to a better exception and pass through the raw response body
                raise NonXMLResponseError(server_response.content)
            except Exception:
                # anything else re-raise here
                raise

    def log_response_safely(self, server_response: "Response", stream: bool = False) -> str:
        # Checking the content type header prevents eager evaluation of streaming requests.
        content_type = server_response.headers.get("Content-Type")

        # Response.content is a property. Calling it will load the entire response into memory. Checking if the
        # content-type is an octet-stream accomplishes the same goal without eagerly loading content.
        # This check is to determine if the response is a text response (xml or otherwise)
        # so that we do not attempt to log bytes and other binary data.
        loggable_response = f"Content type `{content_type}`"
        if stream:
            # Don't touch .content on a streamed response: it buffers the whole body.
            return loggable_response
        if content_type == "application/octet-stream":
            loggable_response = f"A stream of type {content_type} [Truncated File Contents]"
        elif server_response.encoding and len(server_response.content) > 0:
            loggable_response = helpers.strings.redact_xml(server_response.content.decode(server_response.encoding))
        return loggable_response

    def get_unauthenticated_request(self, url):
        return self._make_request(self.parent_srv.session.get, url)

    def get_request(self, url, request_object=None, parameters=None):
        if request_object is not None:
            try:
                # Query param delimiters don't need to be encoded for versions before 3.7 (2020.1)
                self.parent_srv.assert_at_least_version("3.7", "Query param encoding")
                parameters = parameters or {}
                parameters["params"] = request_object.get_query_params()
            except EndpointUnavailableError:
                url = request_object.apply_query_params(url)

        return self._make_request(
            self.parent_srv.session.get,
            url,
            auth_token=self.parent_srv.auth_token,
            parameters=parameters,
        )

    def delete_request(self, url):
        # We don't return anything for a delete request
        self._make_request(self.parent_srv.session.delete, url, auth_token=self.parent_srv.auth_token)

    def put_request(self, url, xml_request=None, content_type=XML_CONTENT_TYPE, parameters=None):
        return self._make_request(
            self.parent_srv.session.put,
            url,
            content=xml_request,
            auth_token=self.parent_srv.auth_token,
            content_type=content_type,
            parameters=parameters,
        )

    def post_request(self, url, xml_request, content_type=XML_CONTENT_TYPE, parameters=None):
        return self._make_request(
            self.parent_srv.session.post,
            url,
            content=xml_request,
            auth_token=self.parent_srv.auth_token,
            content_type=content_type,
            parameters=parameters,
        )

    def patch_request(self, url, xml_request, content_type=XML_CONTENT_TYPE, parameters=None):
        return self._make_request(
            self.parent_srv.session.patch,
            url,
            content=xml_request,
            auth_token=self.parent_srv.auth_token,
            content_type=content_type,
            parameters=parameters,
        )


E = TypeVar("E", bound="Endpoint")
P = ParamSpec("P")
R = TypeVar("R")


def api(version: str) -> Callable[[Callable[Concatenate[E, P], R]], Callable[Concatenate[E, P], R]]:
    """Annotate the minimum supported version for an endpoint.

    Checks the version on the server object and compares normalized versions.
    It will raise an exception if the server version is > the version specified.

    Args:
        `version` minimum version that supports the endpoint. String.
    Raises:
        EndpointUnavailableError
    Returns:
        None

    Example:
    >>> @api(version="2.3")
    >>> def get(self, req_options=None):
    >>>     ...
    """

    def _decorator(func: Callable[Concatenate[E, P], R]) -> Callable[Concatenate[E, P], R]:
        @wraps(func)
        def wrapper(self: E, *args: P.args, **kwargs: P.kwargs) -> R:
            self.parent_srv.assert_at_least_version(version, self.__class__.__name__)
            return func(self, *args, **kwargs)

        return wrapper

    return _decorator


def parameter_added_in(**params: str) -> Callable[[Callable[Concatenate[E, P], R]], Callable[Concatenate[E, P], R]]:
    """Annotate minimum versions for new parameters or request options on an endpoint.

    The api decorator documents when an endpoint was added, this decorator annotates
    keyword arguments on endpoints that may control functionality added after an endpoint was introduced.

    The REST API will ignore invalid parameters in most cases, so this raises a warning instead of throwing
    an exception.

    Args:
        Key/value pairs of the form `parameter`=`version`. Kwargs.
    Raises:
        UserWarning
    Returns:
        None

    Example:
    >>> @api(version="2.0")
    >>> @parameter_added_in(no_extract='2.5')
    >>> def download(self, workbook_id, filepath=None, extract_only=False):
    >>>     ...
    """

    def _decorator(func: Callable[Concatenate[E, P], R]) -> Callable[Concatenate[E, P], R]:
        @wraps(func)
        def wrapper(self: E, *args: P.args, **kwargs: P.kwargs) -> R:
            import warnings

            server_ver = Version(self.parent_srv.version or "0.0")
            params_to_check = set(params) & set(kwargs)
            for p in params_to_check:
                min_ver = Version(str(params[p]))
                if server_ver < min_ver:
                    error = f"{p!r} not available in {server_ver}, it will be ignored. Added in {min_ver}"
                    warnings.warn(error)
            return func(self, *args, **kwargs)

        return wrapper

    return _decorator


T = TypeVar("T")

_io_types_w = (io.BytesIO, io.BufferedWriter)

FilePath = str | os.PathLike
FileObjectW = io.BufferedWriter | io.BytesIO
PathOrFileW = FilePath | FileObjectW


class DownloadableMixin:
    """Mixin for endpoints whose resources can be downloaded as binary files.

    Provides two private helpers, avoiding copy-paste of the streaming loop
    across endpoints:

    - _download_content streams a response to a file path or writable object
      (used by Workbooks, Datasources, Flows).
    - _stream_content yields chunks for callers that want to materialize the
      body in-memory or process it lazily (used by Views, CustomViews).
    """

    def _download_content(
        self,
        url: str,
        filepath: PathOrFileW | None,
        allowed_extensions: tuple[str, ...],
    ) -> PathOrFileW:
        """Stream content at url to filepath and return the resolved path.

        Parameters
        ----------
        url : str
            Fully-qualified URL whose response body should be saved.
        filepath : PathOrFileW | None
            Destination file path or writable file object.  When None the file
            is saved to the current working directory using the server-supplied
            filename from the Content-Disposition header. An existing file is
            not overwritten; " (1)", " (2)", ... is added to the name instead.
        allowed_extensions : tuple[str, ...]
            Extensions accepted from the server-supplied filename when filepath
            is None, without the leading dot. Any other extension is replaced by
            the first entry.

        Returns
        -------
        PathOrFileW
            The absolute file path written, or the caller-supplied file object.
        """
        with closing(self.get_request(url, parameters={"stream": True})) as server_response:  # type: ignore[attr-defined]
            m = Message()
            m["Content-Disposition"] = server_response.headers["Content-Disposition"]
            filename = m.get_filename(failobj="")
            chunk_size = config.DOWNLOAD_CHUNK_SIZE_MB * BYTES_PER_MB
            if isinstance(filepath, _io_types_w):
                for chunk in server_response.iter_content(chunk_size):
                    filepath.write(chunk)
                return filepath
            else:
                if filepath is None:
                    f, download_path = open_new_file(to_download_filename(filename, allowed_extensions))
                else:
                    download_path = make_download_path(filepath, to_filename(os.path.basename(filename)))
                    f = open(download_path, "wb")
                with f:
                    for chunk in server_response.iter_content(chunk_size):
                        f.write(chunk)
                return os.path.abspath(download_path)

    def _stream_content(
        self,
        url: str,
        request_object: RequestOptionsBase | None = None,
    ) -> Iterator[bytes]:
        """Stream content at url as chunks.

        Suitable for callers that want to materialize the body in-memory
        (e.g. b"".join(iterator)) or process it lazily as a stream, rather than
        write it to a file. Complements _download_content, which writes to disk.
        """
        chunk_size = config.DOWNLOAD_CHUNK_SIZE_MB * BYTES_PER_MB
        with closing(
            self.get_request(url, request_object=request_object, parameters={"stream": True})  # type: ignore[attr-defined]
        ) as server_response:
            yield from server_response.iter_content(chunk_size)


class QuerysetEndpoint(Endpoint, Generic[T]):
    @api(version="2.0")
    def all(self, *args, page_size: int | None = None, **kwargs) -> QuerySet[T]:
        if args or kwargs:
            raise ValueError(".all method takes no arguments.")
        queryset = QuerySet(self, page_size=page_size)
        return queryset

    @api(version="2.0")
    def filter(self, *_, page_size: int | None = None, **kwargs) -> QuerySet[T]:
        if _:
            raise RuntimeError("Only keyword arguments accepted.")
        queryset = QuerySet(self, page_size=page_size).filter(**kwargs)
        return queryset

    @api(version="2.0")
    def order_by(self, *args, **kwargs) -> QuerySet[T]:
        if kwargs:
            raise ValueError(".order_by does not accept keyword arguments.")
        queryset = QuerySet(self).order_by(*args)
        return queryset

    @api(version="2.0")
    def paginate(self, **kwargs) -> QuerySet[T]:
        queryset = QuerySet(self).paginate(**kwargs)
        return queryset

    @abc.abstractmethod
    def get(self, request_options: RequestOptions | None = None) -> tuple[list[T], PaginationItem]:
        raise NotImplementedError(f".get has not been implemented for {self.__class__.__qualname__}")

    def fields(self: Self, *fields: str) -> QuerySet:
        """
        Add fields to the request options. If no fields are provided, the
        default fields will be used. If fields are provided, the default fields
        will be used in addition to the provided fields.

        Parameters
        ----------
        fields : str
            The fields to include in the request options.

        Returns
        -------
        QuerySet
        """
        queryset = QuerySet(self)
        queryset.request_options.fields |= set(fields) | set(("_default_",))
        return queryset

    def find_by_name(self, name: str) -> list[T]:
        return list(self.filter(name=name))

    def only_fields(self: Self, *fields: str) -> QuerySet:
        """
        Add fields to the request options. If no fields are provided, the
        default fields will be used. If fields are provided, the default fields
        will be replaced by the provided fields.

        Parameters
        ----------
        fields : str
            The fields to include in the request options.

        Returns
        -------
        QuerySet
        """
        queryset = QuerySet(self)
        queryset.request_options.fields |= set(fields)
        return queryset
