from typing import TYPE_CHECKING

from tableauserverclient.server.endpoint.endpoint import Endpoint, api
from tableauserverclient.server.request_factory import RequestFactory
from tableauserverclient.models.mcp_site_settings_item import McpSiteSettingsItem

if TYPE_CHECKING:
    from tableauserverclient.server.server import Server

from tableauserverclient.helpers.logging import logger


class McpSiteSettings(Endpoint):
    """Endpoint for managing MCP site settings.

    MCP site settings are key-value pairs that control the behavior of
    Tableau's Model Context Protocol integration at the site level.

    Available in API version 3.29 and later (Tableau Cloud June 2026 /
    Server 2026.2).
    """

    def __init__(self, server: "Server") -> None:
        self.parent_srv = server

    @property
    def baseurl(self) -> str:
        return f"{self.parent_srv.baseurl}/sites/{self.parent_srv.site_id}/settings/mcp"

    @api(version="3.29")
    def get(self) -> McpSiteSettingsItem:
        """Retrieve all current MCP site settings.

        Returns the current MCP site settings for the site as a dict-like
        object. Any authenticated user can call this method.

        Returns
        -------
        McpSiteSettingsItem
            The current MCP site settings.

        Examples
        --------
        >>> settings = server.mcp_site_settings.get()
        >>> print(settings.get("INCLUDE_TOOLS", "No site override"))
        """
        logger.info("Querying MCP site settings")
        server_response = self.get_request(self.baseurl)
        return McpSiteSettingsItem.from_response(server_response.content, self.parent_srv.namespace)

    @api(version="3.29")
    def create(self, settings_item: McpSiteSettingsItem) -> McpSiteSettingsItem:
        """Create (replace all) MCP site settings.

        This replaces the entire site override list with the provided settings.
        Only server and site administrators can call this method.

        Parameters
        ----------
        settings_item : McpSiteSettingsItem
            The settings to set. All existing settings will be replaced.

        Returns
        -------
        McpSiteSettingsItem
            The settings as stored on the server after the operation.

        Raises
        ------
        ValueError
            If settings_item is empty.

        Examples
        --------
        >>> settings = TSC.McpSiteSettingsItem()
        >>> settings['INCLUDE_TOOLS'] = 'datasource'
        >>> settings['MAX_RESULT_LIMIT'] = '100'
        >>> result = server.mcp_site_settings.create(settings)
        """
        logger.info("Creating MCP site settings")
        create_req = RequestFactory.McpSiteSettings.create_req(settings_item)
        server_response = self.post_request(self.baseurl, create_req)
        return McpSiteSettingsItem.from_response(server_response.content, self.parent_srv.namespace)

    @api(version="3.29")
    def update(self, settings_item: McpSiteSettingsItem) -> McpSiteSettingsItem:
        """Update individual MCP site settings.

        Allows adding, modifying, or removing individual settings without
        replacing the entire list. Keys with values are added or modified.
        Keys marked via mark_for_removal() or deleted with ``del`` are removed
        from the server.

        Only server and site administrators can call this method.

        Parameters
        ----------
        settings_item : McpSiteSettingsItem
            The settings to update. Use mark_for_removal() or ``del`` to remove
            keys.

        Returns
        -------
        McpSiteSettingsItem
            The complete settings as stored on the server after the operation.

        Raises
        ------
        ValueError
            If settings_item has no changes (no settings and no removals).

        Examples
        --------
        >>> settings = TSC.McpSiteSettingsItem()
        >>> settings['MAX_RESULT_LIMIT'] = '200'  # modify
        >>> settings.mark_for_removal('INCLUDE_TOOLS')  # remove
        >>> result = server.mcp_site_settings.update(settings)
        """
        logger.info("Updating MCP site settings")
        update_req = RequestFactory.McpSiteSettings.update_req(settings_item)
        server_response = self.put_request(self.baseurl, update_req)
        return McpSiteSettingsItem.from_response(server_response.content, self.parent_srv.namespace)
