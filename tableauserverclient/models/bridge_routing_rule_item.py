from xml.etree.ElementTree import Element

from defusedxml.ElementTree import fromstring

from tableauserverclient.helpers.strings import nullable_str_to_bool


class BridgeRoutingRuleProjectItem:
    def __init__(self, id: str | None = None) -> None:
        self.id: str | None = id
        self.name: str | None = None
        self.is_deleted: bool = False

    def __str__(self) -> str:
        return f"{self.__class__.__qualname__}(id={self.id}, name={self.name}, is_deleted={self.is_deleted})"

    def __repr__(self) -> str:
        return f"<{str(self)}>"

    @classmethod
    def from_element(cls, elem: Element) -> "BridgeRoutingRuleProjectItem":
        project = cls(elem.get("id"))
        project.name = elem.get("name")
        project.is_deleted = nullable_str_to_bool(elem.get("isDeleted")) or False
        return project


class BridgeRoutingRuleItem:
    """
    A Tableau Bridge routing rule. An allow rule routes traffic for ``domain``
    to the Bridge pool ``pool_id``, optionally limited to ``projects``. A block
    rule (``is_blocked=True``) stops Bridge routing traffic for ``domain``; it
    has no pool and no projects.

    Parameters
    ----------
    domain : str | None
        Domain name or IP address the rule matches.

    is_blocked : bool
        True for a block rule, False for an allow rule.

    pool_id : str | None
        LUID of the Bridge pool. Required for allow rules; must be None for
        block rules.

    project_ids : list[str] | None
        Optional LUIDs of the projects the rule is limited to. Only used when
        creating a rule; allow rules only. Use ``add_projects`` /
        ``remove_projects`` to change the scope of an existing rule.

        On a rule returned by the server this lists every project the server
        reports, including ones with ``isDeleted="true"`` (the REST reference
        returns that flag but does not define it). Use ``projects`` and filter
        on ``is_deleted`` to exclude them.
    """

    def __init__(
        self,
        domain: str | None = None,
        is_blocked: bool = False,
        pool_id: str | None = None,
        project_ids: list[str] | None = None,
    ) -> None:
        self.id: str | None = None
        self.domain: str | None = domain
        self.is_blocked: bool = is_blocked
        self.pool_id: str | None = pool_id
        self.pool_name: str | None = None
        self.project_ids: list[str] = list(project_ids) if project_ids else []
        self.projects: list[BridgeRoutingRuleProjectItem] = []

    def __str__(self) -> str:
        return (
            f"{self.__class__.__qualname__}(id={self.id}, domain={self.domain}, "
            f"is_blocked={self.is_blocked}, pool_id={self.pool_id}, pool_name={self.pool_name}, "
            f"projects={len(self.projects)})"
        )

    def __repr__(self) -> str:
        return f"<{str(self)}>"

    @classmethod
    def from_element(cls, elem: Element, ns: dict[str, str]) -> "BridgeRoutingRuleItem":
        rule = cls()
        rule.id = elem.get("id")
        rule.domain = elem.get("domain")
        rule.is_blocked = nullable_str_to_bool(elem.get("isBlocked")) or False
        rule.pool_id = elem.get("poolId") or None
        rule.pool_name = elem.get("poolName") or None
        rule.projects = [BridgeRoutingRuleProjectItem.from_element(p) for p in elem.findall("t:project", namespaces=ns)]
        rule.project_ids = [p.id for p in rule.projects if p.id is not None]
        return rule

    @classmethod
    def from_response(cls, raw_xml: bytes, ns: dict[str, str]) -> "BridgeRoutingRuleItem":
        root = fromstring(raw_xml)
        elem = root.find("t:routingRule", namespaces=ns)
        if elem is None:
            raise ValueError("No routingRule element found in the XML.")
        return cls.from_element(elem, ns)

    @classmethod
    def list_from_response(cls, raw_xml: bytes, ns: dict[str, str]) -> list["BridgeRoutingRuleItem"]:
        root = fromstring(raw_xml)
        list_elem = root.find("t:routingRules", namespaces=ns)
        if list_elem is None:
            raise ValueError("No routingRules element found in the XML.")
        return [cls.from_element(r, ns) for r in list_elem.findall("t:routingRule", namespaces=ns)]
