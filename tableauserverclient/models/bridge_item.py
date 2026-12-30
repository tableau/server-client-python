from datetime import datetime
from xml.etree.ElementTree import Element

from defusedxml.ElementTree import fromstring

from tableauserverclient.datetime_helpers import parse_datetime
from tableauserverclient.helpers.strings import nullable_str_to_bool


class BridgeDomainItem:
    """
    A domain's routing in a Bridge site: ``status`` is ``ALLOWED`` or
    ``BLOCKED``, and ``pool_id`` is the pool an allowed domain routes to
    (the server reports ``BLOCKED`` here for a blocked domain).
    """

    def __init__(self, name: str | None = None) -> None:
        self.name: str | None = name
        self.pool_id: str | None = None
        self.status: str | None = None

    def __str__(self) -> str:
        return f"{self.__class__.__qualname__}(name={self.name}, status={self.status}, pool_id={self.pool_id})"

    def __repr__(self) -> str:
        return f"<{str(self)}>"

    @classmethod
    def from_element(cls, elem: Element) -> "BridgeDomainItem":
        domain = cls(elem.get("name"))
        domain.pool_id = elem.get("poolId")
        domain.status = elem.get("status")
        return domain

    @classmethod
    def list_from_response(cls, raw_xml: bytes, ns: dict[str, str]) -> list["BridgeDomainItem"]:
        root = fromstring(raw_xml)
        list_elem = root.find("t:bridgeDomain", namespaces=ns)
        if list_elem is None:
            raise ValueError("No bridgeDomain element found in the XML.")
        return [cls.from_element(d) for d in list_elem.findall("t:domain", namespaces=ns)]


class BridgePoolItem:
    """
    A Bridge pool. Create a pool with ``BridgePoolItem("name")``; ``id`` and
    ``domains`` are populated by the server.
    """

    def __init__(self, name: str | None = None) -> None:
        self.id: str | None = None
        self.name: str | None = name
        self.domains: list[BridgeDomainItem] = []

    def __str__(self) -> str:
        return f"{self.__class__.__qualname__}(id={self.id}, name={self.name}, domains={len(self.domains)})"

    def __repr__(self) -> str:
        return f"<{str(self)}>"

    @classmethod
    def list_from_response(cls, raw_xml: bytes, ns: dict[str, str]) -> list["BridgePoolItem"]:
        root = fromstring(raw_xml)
        list_elem = root.find("t:edgePool", namespaces=ns)
        if list_elem is None:
            raise ValueError("No edgePool element found in the XML.")
        pools = []
        for pool_list in list_elem.findall("t:poolList", namespaces=ns):
            pool_elem = pool_list.find("t:pool", namespaces=ns)
            if pool_elem is None:
                continue
            pool = cls(pool_elem.get("name"))
            pool.id = pool_elem.get("id")
            domains_elem = pool_list.find("t:domains", namespaces=ns)
            if domains_elem is not None:
                pool.domains = [
                    BridgeDomainItem.from_element(d) for d in domains_elem.findall("t:domain", namespaces=ns)
                ]
            pools.append(pool)
        return pools


class BridgeClientItem:
    """A Bridge client registered on the site. All fields are populated by the server."""

    def __init__(self) -> None:
        self.id: str | None = None
        self.name: str | None = None
        self.status: str | None = None
        self.version: str | None = None
        self.pool_id: str | None = None
        self.assigned_to_default_pool: bool = False
        self.unassigned: bool = False
        self.last_status_connected_time: datetime | None = None
        self.owner_name: str | None = None
        self.owner_email: str | None = None

    def __str__(self) -> str:
        return (
            f"{self.__class__.__qualname__}(id={self.id}, name={self.name}, status={self.status}, "
            f"pool_id={self.pool_id}, assigned_to_default_pool={self.assigned_to_default_pool}, "
            f"unassigned={self.unassigned})"
        )

    def __repr__(self) -> str:
        return f"<{str(self)}>"

    @classmethod
    def from_element(cls, elem: Element) -> "BridgeClientItem":
        client = cls()
        client.id = elem.get("id")
        client.name = elem.get("name")
        client.status = elem.get("status")
        client.version = elem.get("version")
        client.pool_id = elem.get("poolId")
        client.assigned_to_default_pool = nullable_str_to_bool(elem.get("assignedToDefaultPool")) or False
        client.unassigned = nullable_str_to_bool(elem.get("unassigned")) or False
        client.last_status_connected_time = parse_datetime(elem.get("lastStatusConnectedTime"))
        client.owner_name = elem.get("ownerName")
        client.owner_email = elem.get("ownerEmail")
        return client

    @classmethod
    def from_response(cls, raw_xml: bytes, ns: dict[str, str]) -> "BridgeClientItem":
        root = fromstring(raw_xml)
        elem = root.find("t:bridgeClient", namespaces=ns)
        if elem is None:
            raise ValueError("No bridgeClient element found in the XML.")
        return cls.from_element(elem)

    @classmethod
    def list_from_response(cls, raw_xml: bytes, ns: dict[str, str]) -> list["BridgeClientItem"]:
        root = fromstring(raw_xml)
        list_elem = root.find("t:bridgeClients", namespaces=ns)
        if list_elem is None:
            raise ValueError("No bridgeClients element found in the XML.")
        return [cls.from_element(c) for c in list_elem.findall("t:bridgeClient", namespaces=ns)]
