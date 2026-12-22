import uuid
from collections.abc import Iterable
from typing import Literal, Protocol, TYPE_CHECKING

from tableauserverclient.models.bridge_routing_rule_item import BridgeRoutingRuleItem
from tableauserverclient.server.endpoint.endpoint import XML_CONTENT_TYPE, Endpoint, api
from tableauserverclient.server.request_factory import RequestFactory

if TYPE_CHECKING:
    from tableauserverclient.server.server import Server


class HasId(Protocol):
    @property
    def id(self) -> str | None: ...


RuleIdentifier = str | HasId
ProjectIdentifier = str | HasId


def _coerce_uuid(target: object) -> str:
    """Validate ``target`` is a UUID and return its canonical string form.

    Guards every id-taking method against path injection.
    """
    try:
        return str(uuid.UUID(str(target)))
    except (ValueError, AttributeError, TypeError) as e:
        raise ValueError(f"Invalid UUID: {target!r}") from e


def _rule_id(rule: RuleIdentifier) -> str:
    return _coerce_uuid(rule if isinstance(rule, str) else rule.id)


class BridgeRoutingRules(Endpoint):
    """
    Tableau Bridge routing rules for a Tableau Cloud site. A rule either
    allows traffic for a domain to be routed to a Bridge pool (optionally
    limited to certain projects) or blocks Bridge from routing traffic for
    the domain. Requires REST API version 3.30 or later. Tableau Cloud only;
    the caller must be a site administrator (HTTP 403 otherwise).

    Server-side validation errors surface as ``ServerResponseError``: 400 for
    invalid input, 404 for an unknown rule id, and 409 for a rule that
    duplicates or conflicts with an existing one (for example blocking a
    domain that still has allow rules).

    REST API reference: https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm
    """

    def __init__(self, server: "Server") -> None:
        self.parent_srv = server

    @property
    def baseurl(self) -> str:
        return f"{self.parent_srv.baseurl}/sites/{self.parent_srv.site_id}/bridge-routing-rules"

    @api(version="3.30")
    def get(self) -> list[BridgeRoutingRuleItem]:
        """
        List every routing rule on the site. The endpoint is not paginated.

        Returns
        -------
        list[BridgeRoutingRuleItem]

        Notes
        -----
        REST API: *Get Routing Rules*, ``GET /sites/{site-luid}/bridge-routing-rules``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#get_routing_rules
        """
        response = self.get_request(self.baseurl)
        return BridgeRoutingRuleItem.list_from_response(response.content, self.parent_srv.namespace)

    @api(version="3.30")
    def get_by_id(self, rule: RuleIdentifier) -> BridgeRoutingRuleItem:
        """
        Get a single routing rule.

        Parameters
        ----------
        rule : str | BridgeRoutingRuleItem
            The rule id, or an item whose ``id`` is set.

        Returns
        -------
        BridgeRoutingRuleItem

        Notes
        -----
        REST API: *Get Routing Rule*, ``GET /sites/{site-luid}/bridge-routing-rules/{routing-rule-id}``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#get_routing_rule
        """
        response = self.get_request(f"{self.baseurl}/{_rule_id(rule)}")
        return BridgeRoutingRuleItem.from_response(response.content, self.parent_srv.namespace)

    @api(version="3.30")
    def create(self, rule: BridgeRoutingRuleItem) -> BridgeRoutingRuleItem:
        """
        Create a routing rule.

        An allow rule (``is_blocked=False``) requires ``pool_id`` and may set
        ``project_ids`` to limit it to those projects. A block rule
        (``is_blocked=True``) must have neither and applies site-wide. The
        server returns 409 if the rule duplicates an existing one, if the
        domain is already blocked, if an unscoped allow rule already exists
        for the domain, or if you block a domain that still has allow rules.

        Parameters
        ----------
        rule : BridgeRoutingRuleItem

        Returns
        -------
        BridgeRoutingRuleItem
            The created rule, including server-populated project names.

        Notes
        -----
        REST API: *Create Routing Rule*, ``POST /sites/{site-luid}/bridge-routing-rules``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#create_routing_rule
        """
        req = RequestFactory.BridgeRoutingRule.create_req(rule)
        response = self.post_request(self.baseurl, req)
        return BridgeRoutingRuleItem.from_response(response.content, self.parent_srv.namespace)

    @api(version="3.30")
    def update(
        self,
        rule: RuleIdentifier,
        domain: str | None = None,
        is_blocked: bool | None = None,
        pool_id: str | None = None,
    ) -> BridgeRoutingRuleItem:
        """
        Update a routing rule. Only the arguments provided are changed, and at
        least one is required. ``pool_id`` is required when switching a block
        rule to an allow rule (``is_blocked=False``) and must not be given
        for a block rule. Project scope is not changed here; use
        ``add_projects`` / ``remove_projects``.

        Parameters
        ----------
        rule : str | BridgeRoutingRuleItem
            The rule id, or an item whose ``id`` is set.

        domain : str | None
            New domain for the rule.

        is_blocked : bool | None
            Switch the rule between block and allow.

        pool_id : str | None
            New pool for an allow rule.

        Returns
        -------
        BridgeRoutingRuleItem

        Notes
        -----
        REST API: *Update Routing Rule*, ``PATCH /sites/{site-luid}/bridge-routing-rules/{routing-rule-id}``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#update_routing_rule
        """
        url = f"{self.baseurl}/{_rule_id(rule)}"
        req = RequestFactory.BridgeRoutingRule.update_req(domain, is_blocked, pool_id)
        response = self.patch_request(url, req)
        return BridgeRoutingRuleItem.from_response(response.content, self.parent_srv.namespace)

    @api(version="3.30")
    def delete(self, rule: RuleIdentifier) -> None:
        """
        Delete a routing rule (allow or block). Deletion is permanent; traffic
        then follows the next matching rule or the default pool.

        Parameters
        ----------
        rule : str | BridgeRoutingRuleItem
            The rule id, or an item whose ``id`` is set.

        Notes
        -----
        REST API: *Delete Routing Rule*, ``DELETE /sites/{site-luid}/bridge-routing-rules/{routing-rule-id}``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#delete_routing_rule
        """
        self.delete_request(f"{self.baseurl}/{_rule_id(rule)}")

    @api(version="3.30")
    def add_projects(self, rule: RuleIdentifier, projects: Iterable[ProjectIdentifier]) -> BridgeRoutingRuleItem:
        """
        Limit an allow rule to additional projects. Block rules cannot be
        scoped to projects (HTTP 400). The server returns 409 if a project is
        already on the rule.

        Parameters
        ----------
        rule : str | BridgeRoutingRuleItem
            The rule id, or an item whose ``id`` is set.

        projects : Iterable[str | HasId]
            Project ids, or items (for example ``ProjectItem``) whose ``id`` is set.

        Returns
        -------
        BridgeRoutingRuleItem
            The updated rule.

        Notes
        -----
        REST API: *Add Projects to Routing Rule*, ``POST /sites/{site-luid}/bridge-routing-rules/{routing-rule-id}/projects``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#add_projects_to_routing_rule
        """
        return self._change_projects(rule, "add", projects)

    @api(version="3.30")
    def remove_projects(self, rule: RuleIdentifier, projects: Iterable[ProjectIdentifier]) -> BridgeRoutingRuleItem:
        """
        Remove projects from an allow rule's scope. Removing the last project
        makes the rule apply to all projects. Block rules cannot be scoped to
        projects (HTTP 400).

        Parameters
        ----------
        rule : str | BridgeRoutingRuleItem
            The rule id, or an item whose ``id`` is set.

        projects : Iterable[str | HasId]
            Project ids, or items (for example ``ProjectItem``) whose ``id`` is set.

        Returns
        -------
        BridgeRoutingRuleItem
            The updated rule.

        Notes
        -----
        REST API: *Remove Projects from Routing Rule*, ``DELETE /sites/{site-luid}/bridge-routing-rules/{routing-rule-id}/projects``.
        See https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref_bridge.htm#remove_projects_from_routing_rule
        """
        return self._change_projects(rule, "remove", projects)

    def _change_projects(
        self, rule: RuleIdentifier, mode: Literal["add", "remove"], projects: Iterable[ProjectIdentifier]
    ) -> BridgeRoutingRuleItem:
        url = f"{self.baseurl}/{_rule_id(rule)}/projects"
        project_ids = [_coerce_uuid(p if isinstance(p, str) else p.id) for p in projects]
        req = RequestFactory.BridgeRoutingRule.projects_req(mode, project_ids)
        if mode == "add":
            response = self.post_request(url, req)
        else:
            response = self._make_request(
                self.parent_srv.session.delete,
                url,
                content=req,
                auth_token=self.parent_srv.auth_token,
                content_type=XML_CONTENT_TYPE,
            )
        return BridgeRoutingRuleItem.from_response(response.content, self.parent_srv.namespace)
