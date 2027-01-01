####
# This script demonstrates how to use the Tableau Server Client
# to read database and table assets. It explores the read-only
# functions that the Server API supports on databases and tables.
#
# With no flags set, this sample will query all databases, pick the
# first database that has tables and print its details, list the tables
# in that database, then populate and list the columns of one table.
# Pass --database-name to explore a specific database instead. Adding
# the --permissions flag also prints the permissions on the database
# and table.
#
# Databases and tables are external assets. Your site must be
# licensed with Data Management for the server to return them.
# The sample also finds a database's tables with the Metadata API
# (server.metadata.query), so the Metadata API must be enabled on
# your server.
####

import argparse
import logging
import sys

import tableauserverclient as TSC

from _shared import add_common_arguments, build_auth, resolve_credentials

# Each database checked costs one sequential Metadata API request. 25 keeps the
# worst case to a few seconds of requests while still passing over the databases
# that have no tables on a typical site. Raise it with --max-databases.
MAX_DATABASES_TO_CHECK = 25

# databases.populate_tables is not enabled in TSC, so we use the Metadata API
# to find which tables belong to a database, then read them over REST.
DATABASE_TABLES_QUERY = """
query tablesInDatabase($luid: String) {
    databases(filter: {luid: $luid}) {
        name
        tables {
            luid
            name
        }
    }
}
"""


def print_permissions(item):
    for rule in item.permissions:
        print(f"    {rule.grantee.tag_name} {rule.grantee.id}: {rule.capabilities}")


def get_table_refs(server, database):
    """Return ([{"luid", "name"}, ...], [error message, ...]) for a database, using the Metadata API."""
    try:
        result = server.metadata.query(DATABASE_TABLES_QUERY, {"luid": database.id})
    except TSC.ServerResponseError as e:
        sys.exit(
            f"Metadata API request failed with HTTP error: {e}. If this is not an authentication problem, "
            "check that the Metadata API is enabled on this server and that the token is valid."
        )
    errors = [
        error.get("message", str(error)) if isinstance(error, dict) else str(error)
        for error in (result.get("errors") or [])
    ]
    databases_data = (result.get("data") or {}).get("databases") or []
    first = databases_data[0] if databases_data else None
    # The Metadata API returns null for tables it could not resolve.
    return ((first or {}).get("tables") or []), errors


def find_database_with_tables(server, databases, max_databases):
    """Check databases in order until one has tables, or max_databases have been checked.

    Returns (database, table_refs, checked, errored, error_messages). `database` is None when no
    checked database has tables. `errored` counts the databases whose query returned errors.
    """
    error_messages = []
    errored = 0
    checked = 0
    for database in databases[:max_databases]:
        checked += 1
        print(f"Checking database {database.name} ({checked} of {min(len(databases), max_databases)})...")
        table_refs, errors = get_table_refs(server, database)
        if errors:
            errored += 1
            error_messages.extend(message for message in errors if message not in error_messages)
        if table_refs:
            return database, table_refs, checked, errored, error_messages
    return None, [], checked, errored, error_messages


def main():
    parser = argparse.ArgumentParser(description="Explore database and table functions supported by the Server API.")
    add_common_arguments(parser)
    # Options specific to this sample
    parser.add_argument("--database-name", help="name of the database to explore (defaults to the first one found)")
    parser.add_argument(
        "--max-databases",
        type=int,
        default=MAX_DATABASES_TO_CHECK,
        help=f"most databases to check when looking for one with tables (default: {MAX_DATABASES_TO_CHECK})",
    )
    parser.add_argument("--permissions", help="also print database and table permissions", action="store_true")

    args = parser.parse_args()
    if args.max_databases < 1:
        parser.error("--max-databases must be at least 1")

    resolve_credentials(args)
    logging.basicConfig(level=getattr(logging, args.logging_level.upper()))

    tableau_auth = build_auth(args)
    server = TSC.Server(args.server, use_server_version=True)
    with server.auth.sign_in(tableau_auth):
        # Gets all database items. `.get()` returns only one page; use
        # TSC.Pager to iterate every database on the site.
        all_databases = list(TSC.Pager(server.databases))
        print(f"\nThere are {len(all_databases)} databases on site: ")
        print([database.name for database in all_databases])

        if args.database_name:
            matches = [database for database in all_databases if database.name == args.database_name]
        else:
            matches = all_databases
        if not matches:
            if args.database_name:
                sys.exit(f"No database named {args.database_name!r} found.")
            print("\nNo databases found.")
            return

        # Without --database-name, use the first database that has tables so the
        # sample reaches the table, column and permission steps.
        found, table_refs, checked, errored, error_messages = find_database_with_tables(
            server, matches, args.max_databases
        )
        for message in error_messages:
            print(f"Metadata API error: {message}", file=sys.stderr)
        if not found:
            if errored:
                sys.exit(f"The Metadata API returned errors for {errored} of {checked} databases checked.")
            if checked < len(matches):
                hint = "a larger --max-databases to check more"
                if not args.database_name:
                    hint = f"--database-name to choose a database or {hint}"
                print(
                    f"\nChecked {checked} of {len(matches)} databases and none have tables; "
                    f"{len(matches) - checked} were not checked. Pass {hint}."
                )
                return
            if not args.database_name:
                print(f"\nNone of the {checked} databases checked have tables. Pass --database-name to choose one.")
                return
        sample_database = server.databases.get_by_id((found or matches[0]).id)

        print(f"\nDetails for database {sample_database.name}:")
        print(f"    id: {sample_database.id}")
        print(f"    connection type: {sample_database.connection_type}")
        print(f"    host: {sample_database.host_name}:{sample_database.port}")
        print(f"    embedded: {sample_database.embedded}")
        print(f"    certified: {sample_database.certified}")
        print(f"    description: {sample_database.description}")
        print(f"    contact id: {sample_database.contact_id}")

        if args.permissions:
            server.databases.populate_permissions(sample_database)
            print(f"\nPermissions for database {sample_database.name}:")
            print_permissions(sample_database)

        print(f"\nThere are {len(table_refs)} tables in database {sample_database.name}: ")
        print([table_ref["name"] for table_ref in table_refs])

        if not table_refs:
            which = "The first database" if len(matches) > 1 else "The database"
            print(f"\n{which} named {args.database_name!r} has no tables.")
            return

        sample_table = server.tables.get_by_id(table_refs[0]["luid"])
        print(f"\nDetails for table {sample_table.name}:")
        print(f"    id: {sample_table.id}")
        print(f"    schema: {sample_table.schema}")
        print(f"    certified: {sample_table.certified}")
        print(f"    description: {sample_table.description}")

        # `columns` is a Pager, so this iterates every page of columns.
        server.tables.populate_columns(sample_table)
        print(f"\nColumns in table {sample_table.name}: ")
        for column in sample_table.columns:
            print(f"    {column.name} ({column.remote_type})")

        if args.permissions:
            server.tables.populate_permissions(sample_table)
            print(f"\nPermissions for table {sample_table.name}:")
            print_permissions(sample_table)


if __name__ == "__main__":
    main()
