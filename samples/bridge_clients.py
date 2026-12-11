####
# List and manage Tableau Bridge clients on a Tableau Cloud site.
#
#   python bridge_clients.py list
#   python bridge_clients.py list --pool "Finance pool"
#   python bridge_clients.py list --default-pool
#   python bridge_clients.py move 12345 --pool "Finance pool"
#   python bridge_clients.py move 12345 --unassigned
#   python bridge_clients.py delete 12345
#
# A pool can be given by name or by id. Sign-in values come from the usual
# options, environment variables or prompts (see _shared.py).
#
# Requirements: Tableau Cloud, site administrator, REST API 3.28+.
####

import argparse
import logging

import tableauserverclient as TSC

from _shared import add_common_arguments, build_auth, resolve_credentials


def find_pool(server, value):
    """Return the one pool whose id or name equals value."""
    matches = [p for p in server.bridge_pools.get() if value in (p.id, p.name)]
    if not matches:
        raise SystemExit(f"No pool with name or id {value!r} found.")
    if len(matches) > 1:
        raise SystemExit(f"{len(matches)} pools are named {value!r}; use the id instead.")
    return matches[0]


def add_target_options(parser, required):
    group = parser.add_mutually_exclusive_group(required=required)
    group.add_argument("--pool", help="pool name or id")
    group.add_argument("--default-pool", action="store_true", help="the default pool")
    group.add_argument("--unassigned", action="store_true", help="no pool")


EPILOG = """\
operations (what you must provide):
  list [--pool P | --default-pool | --unassigned]
                                nothing; optionally ONE filter
  move CLIENT_ID (--pool P | --default-pool | --unassigned)
                                the client id and exactly one destination
  delete CLIENT_ID              the client id (cannot be undone)

examples:
  bridge_clients.py list --default-pool
  bridge_clients.py move 12345 --pool "Finance pool"
  bridge_clients.py delete 12345
"""


def main():
    parser = argparse.ArgumentParser(
        description="List and manage Tableau Bridge clients.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    add_common_arguments(parser)
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    p = commands.add_parser(
        "list",
        help="list clients",
        description="List clients. Nothing is required; add at most one filter to narrow the list.",
    )
    add_target_options(p, required=False)
    p = commands.add_parser(
        "move",
        help="move a client to another pool",
        description="Move a client. You must provide the client id and exactly one destination.",
    )
    p.add_argument("client_id", help="client id (see: list)")
    add_target_options(p, required=True)
    p = commands.add_parser(
        "delete",
        help="delete a client (cannot be undone)",
        description="Delete a client. This cannot be undone. You must provide the client id.",
    )
    p.add_argument("client_id", help="client id (see: list)")

    args = parser.parse_args()
    resolve_credentials(args)
    logging.basicConfig(level=getattr(logging, args.logging_level.upper()))

    server = TSC.Server(args.server, use_server_version=True)
    with server.auth.sign_in(build_auth(args)):
        if args.command == "list":
            pool = find_pool(server, args.pool) if args.pool else None
            clients = server.bridge_clients.get(
                pool=pool, only_default_pool=args.default_pool, only_unassigned=args.unassigned
            )
            print(f"{len(clients)} client(s)")
            for client in clients:
                print(f"  {client}")
        elif args.command == "move":
            if args.pool:
                server.bridge_clients.move_to_pool(args.client_id, find_pool(server, args.pool))
            elif args.default_pool:
                server.bridge_clients.move_to_default_pool(args.client_id)
            else:
                server.bridge_clients.move_to_unassigned(args.client_id)
            print("Moved:", server.bridge_clients.get_by_id(args.client_id))
        elif args.command == "delete":
            server.bridge_clients.delete(args.client_id)
            print(f"Deleted client {args.client_id}")


if __name__ == "__main__":
    main()
