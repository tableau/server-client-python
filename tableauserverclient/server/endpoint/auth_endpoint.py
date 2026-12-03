import logging
from typing import TYPE_CHECKING, Any
from urllib.parse import urljoin, urlparse
import warnings

from defusedxml.ElementTree import fromstring

from tableauserverclient.server.endpoint.endpoint import Endpoint, XML_CONTENT_TYPE, api
from tableauserverclient.server.endpoint.exceptions import ServerResponseError
from tableauserverclient.server.request_factory import RequestFactory

from tableauserverclient.helpers.logging import logger

if TYPE_CHECKING:
    from tableauserverclient.models.site_item import SiteItem
    from tableauserverclient.models.tableau_auth import Credentials


class Auth(Endpoint):
    class contextmgr:
        def __init__(self, callback):
            self._callback = callback

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            self._callback()

    @property
    def baseurl(self) -> str:
        return f"{self.parent_srv.baseurl}/auth"

    @api(version="2.0")
    def sign_in(self, auth_req: "Credentials") -> contextmgr:
        """
        Sign in to a Tableau Server or Tableau Online using a credentials object.

        The credentials object can either be a TableauAuth object, a
        PersonalAccessTokenAuth object, or a JWTAuth object. This method now
        accepts them all. The object should be populated with the site_id and
        optionally a user_id to impersonate.

        Creates a context manager that will sign out of the server upon exit.

        When ``server_address`` is ``http``, sign-in first sends an
        unauthenticated ``GET`` of ``serverInfo``, using the same HTTP options
        as other requests (proxy, client certificate, headers, timeout,
        verify, and User-Agent) and no auth token. That probe does not follow
        redirects. A redirect to ``https`` on the same host and port, or an
        http refusal followed by a successful https probe, changes
        ``server.server_address`` from ``http`` to ``https`` before the
        credentials are posted. The new address keeps the original host and
        port and only changes the scheme. A redirect to another host or
        another port, including ``https`` on port 443 when the original URL
        had no port, leaves the address on ``http``. Read ``server_address``
        again after sign-in if you cached it. If either probe fails, sign-in
        continues at the original ``http`` address.

        Parameters
        ----------
        auth_req : Credentials
            The credentials object to use for signing in. Can be a TableauAuth,
            PersonalAccessTokenAuth, or JWTAuth object.

        Returns
        -------
        contextmgr
            A context manager that will sign out of the server upon exit.

        Examples
        --------
        >>> import tableauserverclient as TSC

        >>> # create an auth object
        >>> tableau_auth = TSC.TableauAuth('USERNAME', 'PASSWORD')

        >>> # create an instance for your server
        >>> server = TSC.Server('https://SERVER_URL')

        >>> # call the sign-in method with the auth object
        >>> server.auth.sign_in(tableau_auth)
        """
        self._use_https_if_the_server_requires_it()
        url = f"{self.baseurl}/signin"
        signin_req = RequestFactory.Auth.signin_req(auth_req)
        # Route through _make_request so signin gets the same redirect handling
        # (multi-hop, HTTPS->HTTP scheme guard, missing-Location diagnostic,
        # hop limit) that every other endpoint uses. Explicit auth_token=None
        # because we don't have one yet -- and self.parent_srv.auth_token
        # raises NotSignedInError pre-signin, so post_request can't help here.
        server_response = self._make_request(
            self.parent_srv.session.post,
            url,
            content=signin_req,
            auth_token=None,
            content_type=XML_CONTENT_TYPE,
        )
        parsed_response = fromstring(server_response.content)
        site_id = parsed_response.find(".//t:site", namespaces=self.parent_srv.namespace).get("id", None)
        site_url = parsed_response.find(".//t:site", namespaces=self.parent_srv.namespace).get("contentUrl", None)
        user_id = parsed_response.find(".//t:user", namespaces=self.parent_srv.namespace).get("id", None)
        auth_token = parsed_response.find("t:credentials", namespaces=self.parent_srv.namespace).get("token", None)
        self.parent_srv._set_auth(site_id, user_id, auth_token, site_url)
        logger.info(f"Signed into {self.parent_srv.server_address} as user with id {user_id}")
        if self.parent_srv._use_server_version:
            self.parent_srv.use_server_version()
        return Auth.contextmgr(self.sign_out)

    def _probe_parameters(self) -> dict[str, Any]:
        options = dict(self.parent_srv.http_options)
        headers = options.get("headers")
        if isinstance(headers, dict):
            options["headers"] = dict(headers)
        parameters = Endpoint.set_parameters(options, None, None, None, {"allow_redirects": False})
        # The probe has to see the redirect itself. A caller's allow_redirects
        # setting would hide it inside requests.
        parameters["allow_redirects"] = False
        return parameters

    def _use_https_if_the_server_requires_it(self) -> None:
        """Switch an http address to https before the sign-in POST.

        An http sign-in against a server that requires https is rejected with
        405, after the credentials have already been sent in cleartext. Probe
        the unauthenticated serverInfo endpoint first, with the same HTTP
        options as the sign-in request and no auth token. A redirect to https
        on the same host and port, or an http refusal that succeeds over
        https, updates the stored address. The new address keeps that host
        and port and only changes the scheme, matching the redirect walker.
        A different host or port is left on http. An http-only server is left
        unchanged. A failed probe is logged and sign-in continues over http.
        """
        address = self.parent_srv.server_address
        parsed = urlparse(address)
        if parsed.scheme != "http":
            return
        parameters = self._probe_parameters()
        probe_url = f"{address}/api/{self.parent_srv.version}/serverInfo"
        try:
            response = self.parent_srv.session.get(probe_url, **parameters)
        except Exception as exc:
            logger.warning(
                "Could not probe %s before sign-in (%s). Signing in continues over HTTP.",
                probe_url,
                exc,
            )
            return

        https_address = "https://" + address[len("http://") :]
        if response.is_redirect or response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get("Location") or ""
            target = urlparse(urljoin(probe_url, location))
            if target.scheme == "https" and target.netloc == parsed.netloc:
                self.parent_srv._server_address = https_address
                logger.info("Server requires HTTPS; signing in at %s", https_address)
            return
        if response.status_code not in (400, 403, 405):
            return
        https_probe = f"{https_address}/api/{self.parent_srv.version}/serverInfo"
        try:
            https_response = self.parent_srv.session.get(https_probe, **parameters)
        except Exception as exc:
            logger.warning(
                "HTTPS probe %s was not reachable (%s). Signing in continues over HTTP.",
                https_probe,
                exc,
            )
            return
        if https_response.status_code == 200:
            self.parent_srv._server_address = https_address
            logger.info("Server requires HTTPS; signing in at %s", https_address)

    # We use the same request that username/password login uses for all auth types.
    # The distinct methods are mostly useful for explicitly showing api version support for each auth type
    @api(version="3.6")
    def sign_in_with_personal_access_token(self, auth_req: "Credentials") -> contextmgr:
        """Passthrough to sign_in method"""
        return self.sign_in(auth_req)

    @api(version="3.17")
    def sign_in_with_json_web_token(self, auth_req: "Credentials") -> contextmgr:
        """Passthrough to sign_in method"""
        return self.sign_in(auth_req)

    @api(version="2.0")
    def sign_out(self) -> None:
        """Sign out of current session."""
        url = f"{self.baseurl}/signout"
        # If there are no auth tokens you're already signed out. No-op
        if not self.parent_srv.is_signed_in():
            return
        self.post_request(url, "")
        self.parent_srv._clear_auth()
        logger.info("Signed out")

    @api(version="2.6")
    def switch_site(self, site_item: "SiteItem") -> contextmgr:
        """
        Switch to a different site on the server. This will sign out of the
        current site and sign in to the new site. If used as a context manager,
        will sign out of the new site upon exit.

        Parameters
        ----------
        site_item : SiteItem
            The site to switch to.

        Returns
        -------
        contextmgr
            A context manager that will sign out of the new site upon exit.

        Examples
        --------
        >>> import tableauserverclient as TSC

        >>> # Find the site you want to switch to
        >>> new_site = server.sites.get_by_id("9a8b7c6d-5e4f-3a2b-1c0d-9e8f7a6b5c4d")
        >>> # switch to the new site
        >>> with server.auth.switch_site(new_site):
        >>>     # do something on the new site
        >>>     pass

        """
        url = f"{self.baseurl}/switchSite"
        switch_req = RequestFactory.Auth.switch_req(site_item.content_url)
        try:
            server_response = self.post_request(url, switch_req)
        except ServerResponseError as e:
            if e.code == "403070":
                return Auth.contextmgr(self.sign_out)
            else:
                raise e
        self.parent_srv._namespace.detect(server_response.content)
        self._check_status(server_response, url)
        parsed_response = fromstring(server_response.content)
        site_id = parsed_response.find(".//t:site", namespaces=self.parent_srv.namespace).get("id", None)
        site_url = parsed_response.find(".//t:site", namespaces=self.parent_srv.namespace).get("contentUrl", None)
        user_id = parsed_response.find(".//t:user", namespaces=self.parent_srv.namespace).get("id", None)
        auth_token = parsed_response.find("t:credentials", namespaces=self.parent_srv.namespace).get("token", None)
        self.parent_srv._set_auth(site_id, user_id, auth_token, site_url)
        logger.info(f"Signed into {self.parent_srv.server_address} as user with id {user_id}")
        return Auth.contextmgr(self.sign_out)

    @api(version="3.10")
    def revoke_all_server_admin_tokens(self) -> None:
        """
        Revokes all personal access tokens for all server admins on the server.
        """
        url = f"{self.baseurl}/revokeAllServerAdminTokens"
        self.post_request(url, "")
        logger.info("Revoked all tokens for all server admins")
