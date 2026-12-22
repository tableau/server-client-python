import uuid
from typing import Protocol, TYPE_CHECKING
from urllib.parse import quote

from tableauserverclient.models.bridge_item import BridgeClientItem, BridgeDomainItem, BridgePoolItem
from tableauserverclient.server.endpoint.endpoint import Endpoint, api
from tableauserverclient.server.request_factory import RequestFactory

if TYPE_CHECKING:
    from tableauserverclient.server.server import Server


class HasId(Protocol):
    @property
    def id(self) -> str | None: ...


class HasName(Protocol):
    @property
    def name(self) -> str | None: ...


PoolIdentifier = str | HasId
ClientIdentifier = str | HasId
DomainIdentifier = str | HasName


def _path_id(target: object) -> str:
    """Return ``target`` URL-encoded for use as a single path segment.

    Rejects None / empty values and encodes ``/`` so an id can't escape its
    path segment.
    """
    if not target or not isinstance(target, str):
        raise ValueError(f"Invalid id: {target!r}")
    return quote(target, safe="")


def _coerce_uuid(target: object) -> str:
    """Validate ``target`` is a UUID and return its canonical string form.

    The REST API documents pool, routing rule and project ids as UUIDs and
    answers anything else with HTTP 400, so reject them here. Also guards
    against path injection. Bridge client ids are *not* validated this way:
    the documented examples are not UUIDs (for example ``12345``).
    """
    try:
        return str(uuid.UUID(str(target)))
    except (ValueError, AttributeError, TypeError) as e:
        raise ValueError(f"Invalid UUID: {target!r}") from e


def _id_of(target: PoolIdentifier | ClientIdentifier) -> str:
    return _path_id(target if isinstance(target, str) else target.id)


def _pool_id_value(pool: PoolIdentifier) -> str:
    """Return the pool's id in canonical UUID form, or raise ValueError."""
    value = pool if isinstance(pool, str) else pool.id
    if not value:
        raise ValueError(f"Invalid pool id: {value!r}")
    return _coerce_uuid(value)


def _domain_name(domain: DomainIdentifier) -> str:
    value = domain if isinstance(domain, str) else domain.name
    if not value:
        raise ValueError(f"Invalid domain name: {value!r}")
    return value


class BridgePools(Endpoint):
    """
    Tableau Bridge pools for a Tableau Cloud site. Requires REST API version
    3.28 or later; the caller must be a site administrator.

    REST API reference: https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm
    """

    def __init__(self, server: "Server") -> None:
        self.parent_srv = server

    @property
    def baseurl(self) -> str:
        return f"{self.parent_srv.baseurl}/sites/{self.parent_srv.site_id}/bridge-pools"

    @api(version="3.28")
    def get(self) -> list[BridgePoolItem]:
        """
        List the site's Bridge pools, each with the domains routed to it.

        Returns
        -------
        list[BridgePoolItem]

        Notes
        -----
        REST API: *List Bridge Pools*, ``GET /sites/{site-luid}/bridge-pools``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#list_bridge_pools
        """
        response = self.get_request(self.baseurl)
        return BridgePoolItem.list_from_response(response.content, self.parent_srv.namespace)

    @api(version="3.28")
    def create(self, pool: BridgePoolItem) -> None:
        """
        Create a Bridge pool named ``pool.name``. The server returns no body,
        so the new pool's id is not returned; call ``get()`` to look it up.

        Parameters
        ----------
        pool : BridgePoolItem

        Notes
        -----
        REST API: *Create Bridge Pool*, ``POST /sites/{site-luid}/bridge-pools``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#create_bridge_pool
        """
        req = RequestFactory.BridgePool.name_req(pool)
        self.post_request(self.baseurl, req)

    @api(version="3.28")
    def update(self, pool: BridgePoolItem) -> None:
        """
        Rename the pool ``pool.id`` to ``pool.name``.

        Parameters
        ----------
        pool : BridgePoolItem

        Notes
        -----
        REST API: *Update Bridge Pool*, ``PATCH /sites/{site-luid}/bridge-pools/{pool-id}``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#update_bridge_pool
        """
        url = f"{self.baseurl}/{_pool_id_value(pool)}"
        req = RequestFactory.BridgePool.name_req(pool)
        self.patch_request(url, req)

    @api(version="3.28")
    def delete(self, pool: PoolIdentifier) -> None:
        """
        Delete a Bridge pool. The server returns HTTP 400 for reserved system
        pools.

        Parameters
        ----------
        pool : str | BridgePoolItem
            The pool id, or an item whose ``id`` is set.

        Notes
        -----
        REST API: *Delete Bridge Pool*, ``DELETE /sites/{site-luid}/bridge-pools/{pool-id}``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#delete_bridge_pool
        """
        self.delete_request(f"{self.baseurl}/{_pool_id_value(pool)}")


class BridgeClients(Endpoint):
    """
    Tableau Bridge clients registered on a Tableau Cloud site. Requires REST
    API version 3.28 or later; the caller must be a site administrator.

    REST API reference: https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm
    """

    def __init__(self, server: "Server") -> None:
        self.parent_srv = server

    @property
    def baseurl(self) -> str:
        return f"{self.parent_srv.baseurl}/sites/{self.parent_srv.site_id}/bridge-clients"

    @api(version="3.28")
    def get(
        self,
        pool: PoolIdentifier | None = None,
        only_default_pool: bool = False,
        only_unassigned: bool = False,
    ) -> list[BridgeClientItem]:
        """
        List Bridge clients. At most one filter may be given; the server
        returns HTTP 400 for several, so this raises ``ValueError`` first.

        Parameters
        ----------
        pool : str | BridgePoolItem | None
            Only clients in this pool.

        only_default_pool : bool
            Only clients assigned to the default pool.

        only_unassigned : bool
            Only clients not assigned to any pool.

        Returns
        -------
        list[BridgeClientItem]

        Notes
        -----
        REST API: *List Bridge Clients*, ``GET /sites/{site-luid}/bridge-clients``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#list_bridge_clients
        """
        params: dict[str, str] = {}
        if pool is not None:
            params["poolId"] = _pool_id_value(pool)
        if only_default_pool:
            params["onlyDefaultPool"] = "true"
        if only_unassigned:
            params["onlyUnassigned"] = "true"
        if len(params) > 1:
            raise ValueError("Only one of pool, only_default_pool, and only_unassigned may be given.")
        response = self.get_request(self.baseurl, parameters={"params": params} if params else None)
        return BridgeClientItem.list_from_response(response.content, self.parent_srv.namespace)

    @api(version="3.28")
    def get_by_id(self, client: ClientIdentifier) -> BridgeClientItem:
        """
        Get a single Bridge client.

        Parameters
        ----------
        client : str | BridgeClientItem
            The client id, or an item whose ``id`` is set.

        Returns
        -------
        BridgeClientItem

        Notes
        -----
        REST API: *Get Bridge Client*, ``GET /sites/{site-luid}/bridge-clients/{bridge-client-id}``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#get_bridge_client
        """
        response = self.get_request(f"{self.baseurl}/{_id_of(client)}")
        return BridgeClientItem.from_response(response.content, self.parent_srv.namespace)

    @api(version="3.28")
    def move_to_pool(self, client: ClientIdentifier, pool: PoolIdentifier) -> None:
        """
        Move a Bridge client to a named pool.

        Parameters
        ----------
        client : str | BridgeClientItem

        pool : str | BridgePoolItem

        Notes
        -----
        REST API: *Move Bridge Client*, ``PATCH /sites/{site-luid}/bridge-clients/{bridge-client-id}``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#move_bridge_client
        """
        req = RequestFactory.BridgeClient.move_to_pool_req(_pool_id_value(pool))
        self.patch_request(f"{self.baseurl}/{_id_of(client)}", req)

    @api(version="3.28")
    def move_to_default_pool(self, client: ClientIdentifier) -> None:
        """
        Move a Bridge client to the default pool.

        Parameters
        ----------
        client : str | BridgeClientItem

        Notes
        -----
        REST API: *Move Bridge Client*, ``PATCH /sites/{site-luid}/bridge-clients/{bridge-client-id}``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#move_bridge_client
        """
        req = RequestFactory.BridgeClient.move_req("moveToDefaultPool")
        self.patch_request(f"{self.baseurl}/{_id_of(client)}", req)

    @api(version="3.28")
    def move_to_unassigned(self, client: ClientIdentifier) -> None:
        """
        Remove a Bridge client from its pool, leaving it unassigned.

        Parameters
        ----------
        client : str | BridgeClientItem

        Notes
        -----
        REST API: *Move Bridge Client*, ``PATCH /sites/{site-luid}/bridge-clients/{bridge-client-id}``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#move_bridge_client
        """
        req = RequestFactory.BridgeClient.move_req("moveToUnassigned")
        self.patch_request(f"{self.baseurl}/{_id_of(client)}", req)

    @api(version="3.28")
    def delete(self, client: ClientIdentifier) -> None:
        """
        Delete a Bridge client. This cannot be undone.

        Parameters
        ----------
        client : str | BridgeClientItem

        Notes
        -----
        REST API: *Delete Bridge Client*, ``DELETE /sites/{site-luid}/bridge-clients/{bridge-client-id}``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#delete_bridge_client
        """
        self.delete_request(f"{self.baseurl}/{_id_of(client)}")


class BridgeDomains(Endpoint):
    """
    Domain-to-pool mappings for Tableau Bridge on a Tableau Cloud site.
    Requires REST API version 3.28 or later; the caller must be a site
    administrator. For per-project routing, see ``bridge_routing_rules``.

    REST API reference: https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm
    """

    def __init__(self, server: "Server") -> None:
        self.parent_srv = server

    @property
    def baseurl(self) -> str:
        return f"{self.parent_srv.baseurl}/sites/{self.parent_srv.site_id}/bridge-domain-maps"

    @api(version="3.28")
    def get(self) -> list[BridgeDomainItem]:
        """
        Get the site's domain mappings.

        Returns
        -------
        list[BridgeDomainItem]

        Notes
        -----
        REST API: *Get Domain Mapping*, ``GET /sites/{site-luid}/bridge-domain-maps``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#get_domain_mapping
        """
        response = self.get_request(self.baseurl)
        return BridgeDomainItem.list_from_response(response.content, self.parent_srv.namespace)

    @api(version="3.28")
    def add(self, domain: DomainIdentifier, pool: PoolIdentifier) -> None:
        """
        Route a domain to a pool.

        Parameters
        ----------
        domain : str | BridgeDomainItem
            The domain name.

        pool : str | BridgePoolItem
            The pool to route the domain to.

        Notes
        -----
        REST API: *Add Domain to Pool*, ``POST /sites/{site-luid}/bridge-domain-maps``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#add_domain_to_pool
        """
        req = RequestFactory.BridgeDomain.req(existingDomainName=_domain_name(domain), newPoolLuid=_pool_id_value(pool))
        self.post_request(self.baseurl, req)

    @api(version="3.28")
    def move(self, domain: DomainIdentifier, pool: PoolIdentifier) -> None:
        """
        Move a domain from its current pool to another pool.

        Parameters
        ----------
        domain : str | BridgeDomainItem

        pool : str | BridgePoolItem

        Notes
        -----
        REST API: *Update Domain Among Pools*, ``PATCH /sites/{site-luid}/bridge-domain-maps/change-pool-assignment``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#update_domain_among_pools
        """
        req = RequestFactory.BridgeDomain.req(existingDomainName=_domain_name(domain), newPoolLuid=_pool_id_value(pool))
        self.patch_request(f"{self.baseurl}/change-pool-assignment", req)

    @api(version="3.28")
    def rename(self, domain: DomainIdentifier, new_name: str) -> None:
        """
        Rename a mapped domain.

        Parameters
        ----------
        domain : str | BridgeDomainItem
            The current domain name.

        new_name : str

        Notes
        -----
        REST API: *Update Domain Name*, ``PATCH /sites/{site-luid}/bridge-domain-maps/update-domain-name``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#update_domain_name
        """
        if not new_name:
            raise ValueError("new_name is required.")
        req = RequestFactory.BridgeDomain.req(existingDomainName=_domain_name(domain), newDomainName=new_name)
        self.patch_request(f"{self.baseurl}/update-domain-name", req)

    @api(version="3.28")
    def block(self, domain: DomainIdentifier) -> None:
        """
        Block a domain so Bridge stops routing its traffic.

        Parameters
        ----------
        domain : str | BridgeDomainItem

        Notes
        -----
        REST API: *Block Domain*, ``PATCH /sites/{site-luid}/bridge-domain-maps/block-domain``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#block_domain
        """
        req = RequestFactory.BridgeDomain.req(existingDomainName=_domain_name(domain), isBlocked="true")
        self.patch_request(f"{self.baseurl}/block-domain", req)

    @api(version="3.28")
    def unblock(self, domain: DomainIdentifier) -> None:
        """
        Unblock a previously blocked domain. The server removes the domain from
        the blocked list; it does not restore any earlier pool mapping, so the
        domain no longer appears in ``get()`` until it is added to a pool again.

        Parameters
        ----------
        domain : str | BridgeDomainItem

        Notes
        -----
        REST API: *Block Domain*, ``PATCH /sites/{site-luid}/bridge-domain-maps/block-domain``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#block_domain
        """
        req = RequestFactory.BridgeDomain.req(existingDomainName=_domain_name(domain), isBlocked="false")
        self.patch_request(f"{self.baseurl}/block-domain", req)

    @api(version="3.28")
    def remove(self, domain: DomainIdentifier) -> None:
        """
        Remove a domain mapping. This is a ``PATCH`` on the server, not a
        ``DELETE``.

        Parameters
        ----------
        domain : str | BridgeDomainItem

        Notes
        -----
        REST API: *Delete Domain*, ``PATCH /sites/{site-luid}/bridge-domain-maps/remove-domain``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#delete_domain
        """
        req = RequestFactory.BridgeDomain.req(existingDomainName=_domain_name(domain))
        self.patch_request(f"{self.baseurl}/remove-domain", req)
