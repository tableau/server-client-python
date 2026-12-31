####
# This script demonstrates how to manage MCP site settings using TSC.
#
# MCP site settings control the behavior of Tableau's Model Context Protocol
# integration at the site level. Settings are key-value pairs that can be
# created (replacing all), retrieved, and updated (patching individual keys).
#
# By default this only reads settings. Use --apply on a test site to replace
# all existing MCP overrides and leave the example settings in place.
# Requires API version 3.29+ (Tableau Cloud June 2026 / Server 2026.2).
####

import argparse
import logging

import tableauserverclient as TSC


def main():
    parser = argparse.ArgumentParser(description="Manage MCP site settings.")
    # Common options; please keep those in sync across all samples
    parser.add_argument("--server", "-s", required=True, help="server address")
    parser.add_argument("--site", "-S", default="", help="site name")
    parser.add_argument("--token-name", "-p", required=True, help="name of the personal access token")
    parser.add_argument("--token-value", "-v", required=True, help="value of the personal access token")
    parser.add_argument(
        "--logging-level",
        "-l",
        choices=["debug", "info", "error"],
        default="error",
        help="desired logging level (set to error by default)",
    )

    parser.add_argument(
        "--apply",
        action="store_true",
        help="Replace all existing MCP site overrides with example settings and update them. Use only on a test site.",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Reset (erase) all existing MCP site overrides. Use only on a test site.",
    )
    args = parser.parse_args()

    # Set logging level based on user input, or error by default
    logging_level = getattr(logging, args.logging_level.upper())
    logging.basicConfig(level=logging_level)

    tableau_auth = TSC.PersonalAccessTokenAuth(args.token_name, args.token_value, site_id=args.site)
    server = TSC.Server(args.server, use_server_version=True)

    with server.auth.sign_in(tableau_auth):
        print("\n--- Getting MCP site settings ---")
        current = server.mcp_site_settings.get()
        print(f"Current settings ({len(current)}):")
        for key, value in current.items():
            print(f"  {key} = {value}")

        if not args.apply and not args.reset:
            print(
                "\nRead-only mode. Use --apply on a test site to replace all existing MCP overrides. Use --reset to erase all existing MCP overrides."
            )
            return

        if args.reset:
            print("\n--- Clearing all MCP site settings ---")
            settings = server.mcp_site_settings.get()
            if len(settings) > 0:
                changes = TSC.McpSiteSettingsItem()
                for key, value in settings.items():
                    print(f" clearing {key}")
                    changes.mark_for_removal(key)
                server.mcp_site_settings.update(changes)
            else:
                print("No settings to clear.")

            return

        if args.apply:
            print("\n--- Creating MCP site settings ---")
            settings = TSC.McpSiteSettingsItem()
            settings["INCLUDE_TOOLS"] = "datasource,authoring,data-apps"
            settings["MAX_RESULT_LIMIT"] = "100"
            settings["DISABLE_METADATA_API_REQUESTS"] = "false"

            result = server.mcp_site_settings.create(settings)
            print(f"Created {len(result)} settings:")
            for key, value in result.items():
                print(f"  {key} = {value}")

            # Update individual keys.
            print("\n--- Updating MCP site settings ---")
            update = TSC.McpSiteSettingsItem()
            update["MAX_RESULT_LIMIT"] = "200"  # modify existing
            update.mark_for_removal("INCLUDE_TOOLS")  # remove a key

            result = server.mcp_site_settings.update(update)
            print(f"Updated settings ({len(result)}):")
            for key, value in result.items():
                print(f"  {key} = {value}")

            print("\n--- Final MCP site settings ---")
            final = server.mcp_site_settings.get()
            print(f"Final settings ({len(final)}):")
            for key, value in final.items():
                print(f"  {key} = {value}")


if __name__ == "__main__":
    main()
