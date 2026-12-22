import copy
import logging

from .endpoint import Endpoint, api
from .exceptions import MissingRequiredFieldError
from tableauserverclient.server import RequestFactory
from tableauserverclient.models import PaginationItem, WebhookItem, WebhookTestResultItem

from tableauserverclient.helpers.logging import logger

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..server import Server
    from ..request_options import RequestOptions


class Webhooks(Endpoint):
    def __init__(self, parent_srv: "Server") -> None:
        super().__init__(parent_srv)

    @property
    def baseurl(self) -> str:
        return f"{self.parent_srv.baseurl}/sites/{self.parent_srv.site_id}/webhooks"

    @api(version="3.6")
    def get(self, req_options: "RequestOptions | None" = None) -> tuple[list[WebhookItem], PaginationItem]:
        """
        Returns a list of all webhooks on the site.

        REST API: https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref.htm#list_webhooks_for_site

        Parameters
        ----------
        req_options : RequestOptions | None
            Filter and sorting options for the request.

        Returns
        -------
        tuple[list[WebhookItem], PaginationItem]
            A tuple of the list of webhooks and pagination item
        """
        logger.info("Querying all Webhooks on site")
        url = self.baseurl
        server_response = self.get_request(url, req_options)
        all_webhook_items = WebhookItem.from_response(server_response.content, self.parent_srv.namespace)
        pagination_item = PaginationItem.from_single_page_list(all_webhook_items)
        return all_webhook_items, pagination_item

    @api(version="3.6")
    def get_by_id(self, webhook_id: str) -> WebhookItem:
        """
        Returns information about a specified Webhook.

        Rest API: https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref.htm#get_webhook

        Parameters
        ----------
        webhook_id : str
            The ID of the webhook to query.

        Returns
        -------
        WebhookItem
            An object containing information about the webhook.
        """
        if not webhook_id:
            error = "Webhook ID undefined."
            raise ValueError(error)
        logger.info(f"Querying single webhook (ID: {webhook_id})")
        url = f"{self.baseurl}/{webhook_id}"
        server_response = self.get_request(url)
        return WebhookItem.from_response(server_response.content, self.parent_srv.namespace)[0]

    @api(version="3.6")
    def delete(self, webhook_id: str) -> None:
        """
        Deletes a specified webhook.

        REST API: https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref.htm#delete_webhook

        Parameters
        ----------
        webhook_id : str
            The ID of the webhook to delete.

        Returns
        -------
        None
        """
        if not webhook_id:
            error = "Webhook ID undefined."
            raise ValueError(error)
        url = f"{self.baseurl}/{webhook_id}"
        self.delete_request(url)
        logger.info(f"Deleted single webhook (ID: {webhook_id})")

    @api(version="3.6")
    def create(self, webhook_item: WebhookItem) -> WebhookItem:
        """
        Creates a new webhook on the site.

        REST API: https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref.htm#create_webhook

        Parameters
        ----------
        webhook_item : WebhookItem
            The webhook item to create.

        Returns
        -------
        WebhookItem
            An object containing information about the created webhook
        """
        url = self.baseurl
        create_req = RequestFactory.Webhook.create_req(webhook_item)
        server_response = self.post_request(url, create_req)
        new_webhook = WebhookItem.from_response(server_response.content, self.parent_srv.namespace)[0]

        logger.info(f"Created new webhook (ID: {new_webhook.id})")
        return new_webhook

    @api(version="3.6")
    def update(self, webhook_item: WebhookItem) -> WebhookItem:
        """
        Modifies an existing webhook.

        Fields serialized to the wire: name, url, event, is_enabled. Other
        fields on the passed `WebhookItem` (e.g. `status_change_reason`,
        `owner_id`) are not sent.

        REST API: https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref.htm#update_webhook

        Parameters
        ----------
        webhook_item : WebhookItem
            The webhook item to update. Must have a valid id.

        Returns
        -------
        WebhookItem
            An object containing information about the updated webhook.
        """
        if not webhook_item.id:
            error = (
                "Webhook item missing ID. Set webhook_item.id directly, or fetch the "
                "webhook via webhooks.get_by_id() / webhooks.get() before updating."
            )
            raise MissingRequiredFieldError(error)
        url = f"{self.baseurl}/{webhook_item.id}"
        update_req = RequestFactory.Webhook.update_req(webhook_item)
        server_response = self.put_request(url, update_req)
        logger.info(f"Updated webhook (ID: {webhook_item.id})")
        updated_webhook = copy.copy(webhook_item)
        return updated_webhook._parse_common_tags(server_response.content, self.parent_srv.namespace)

    @api(version="3.6")
    def test(self, webhook_id: str) -> WebhookTestResultItem:
        """
        Tests the specified webhook. Sends an empty payload to the configured
        destination URL of the webhook and returns the response from the server.
        This is useful for testing, to ensure that things are being sent from
        Tableau and received back as expected.

        Rest API: https://help.tableau.com/current/api/rest_api/en-us/REST/rest_api_ref.htm#test_webhook

        Parameters
        ----------
        webhook_id : str
            The ID of the webhook to test.

        Returns
        -------
        WebhookTestResultItem
            The destination's status and body, parsed from webhookTestResult.

        """
        if not webhook_id:
            error = "Webhook ID undefined."
            raise ValueError(error)
        url = f"{self.baseurl}/{webhook_id}/test"
        server_response = self.get_request(url)
        result = WebhookTestResultItem.from_response(server_response.content, self.parent_srv.namespace)
        logger.info(f"Testing webhook (ID: {webhook_id}) returned status {result.status}")
        return result
