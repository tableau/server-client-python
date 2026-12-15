####
# Manage Tableau Bridge pools on a Tableau Cloud site.
#
#   python bridge_pools.py list
#   python bridge_pools.py add "Finance pool"
#   python bridge_pools.py rename "Finance pool" "Finance pool (EU)"
#   python bridge_pools.py delete "Finance pool"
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


EPILOG = """\
operations (what you must provide):
  list                          nothing
  add NAME                      the new pool's name
  rename POOL NEW_NAME          the pool (name or id) and its new name
  delete POOL                   the pool (name or id)

examples:
  bridge_pools.py list
  bridge_pools.py add "Finance pool"
  bridge_pools.py rename "Finance pool" "Finance pool (EU)"
  bridge_pools.py delete "Finance pool"
"""


def main():
    parser = argparse.ArgumentParser(
        description="Manage Tableau Bridge pools.", epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    add_common_arguments(parser)
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    commands.add_parser("list", help="list all pools", description="List all pools. Nothing else is needed.")
    p = commands.add_parser("add", help="create a pool", description="Create a pool. You must provide its name.")
    p.add_argument("name", help="name for the new pool")
    p = commands.add_parser(
        "rename", help="rename a pool", description="Rename a pool. You must provide the pool and its new name."
    )
    p.add_argument("pool", help="pool name or id")
    p.add_argument("new_name", help="new name for the pool")
    p = commands.add_parser("delete", help="delete a pool", description="Delete a pool. You must provide the pool.")
    p.add_argument("pool", help="pool name or id")

    args = parser.parse_args()
    resolve_credentials(args)
    logging.basicConfig(level=getattr(logging, args.logging_level.upper()))

    server = TSC.Server(args.server, use_server_version=True)
    with server.auth.sign_in(build_auth(args)):
        if args.command == "list":
            pools = server.bridge_pools.get()
            print(f"{len(pools)} pool(s)")
            for pool in pools:
                print(f"  {pool}")
        elif args.command == "add":
            server.bridge_pools.create(TSC.BridgePoolItem(args.name))
            # The server returns no body, so look the new pool up to show its id.
            print("Created:", *[p for p in server.bridge_pools.get() if p.name == args.name])
        elif args.command == "rename":
            pool = find_pool(server, args.pool)
            pool.name = args.new_name
            server.bridge_pools.update(pool)
            print(f"Renamed to {args.new_name!r}")
        elif args.command == "delete":
            pool = find_pool(server, args.pool)
            server.bridge_pools.delete(pool)
            print(f"Deleted pool {pool.name!r}")


if __name__ == "__main__":
    main()
