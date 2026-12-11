####
# Manage Tableau Bridge domain-to-pool mappings on a Tableau Cloud site.
#
#   python bridge_domains.py list
#   python bridge_domains.py add data.example.com "Finance pool"
#   python bridge_domains.py move data.example.com "Other pool"
#   python bridge_domains.py rename data.example.com data2.example.com
#   python bridge_domains.py block data2.example.com
#   python bridge_domains.py unblock data2.example.com
#   python bridge_domains.py remove data2.example.com
#
# This is the older, site-wide mapping. Some sites reject it with
# "Domain Based Pool Mapping is not supported"; use bridge_routing_rules.py
# there instead. A pool can be given by name or by id. Sign-in values come
# from the usual options, environment variables or prompts (see _shared.py).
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
  add DOMAIN POOL               the domain and the pool (name or id)
  move DOMAIN POOL              the domain and its new pool
  rename DOMAIN NEW_NAME        the domain and its new name
  block DOMAIN                  the domain
  unblock DOMAIN                the domain
  remove DOMAIN                 the domain

Some sites reject domain mappings; use bridge_routing_rules.py there.

examples:
  bridge_domains.py list
  bridge_domains.py add data.example.com "Finance pool"
  bridge_domains.py block data.example.com
"""


def main():
    parser = argparse.ArgumentParser(
        description="Manage Tableau Bridge domain-to-pool mappings.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    add_common_arguments(parser)
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    commands.add_parser("list", help="list mappings", description="List mappings. Nothing else is needed.")
    for name, help in (("add", "route a domain to a pool"), ("move", "change a domain's pool")):
        p = commands.add_parser(
            name, help=help, description=f"{help.capitalize()}. You must provide the domain and pool."
        )
        p.add_argument("domain", help="domain name or IP address")
        p.add_argument("pool", help="pool name or id")
    p = commands.add_parser(
        "rename",
        help="rename a mapped domain",
        description="Rename a domain. You must provide the domain and new name.",
    )
    p.add_argument("domain", help="current domain name")
    p.add_argument("new_name", help="new domain name")
    for name, help in (
        ("block", "stop Bridge routing a domain"),
        ("unblock", "allow a blocked domain again"),
        ("remove", "remove a domain's mapping"),
    ):
        p = commands.add_parser(name, help=help, description=f"{help.capitalize()}. You must provide the domain.")
        p.add_argument("domain", help="domain name or IP address")

    args = parser.parse_args()
    resolve_credentials(args)
    logging.basicConfig(level=getattr(logging, args.logging_level.upper()))

    server = TSC.Server(args.server, use_server_version=True)
    with server.auth.sign_in(build_auth(args)):
        domains = server.bridge_domains
        if args.command == "list":
            found = domains.get()
            print(f"{len(found)} mapping(s)")
            for domain in found:
                print(f"  {domain}")
            return
        if args.command == "add":
            domains.add(args.domain, find_pool(server, args.pool))
        elif args.command == "move":
            domains.move(args.domain, find_pool(server, args.pool))
        elif args.command == "rename":
            domains.rename(args.domain, args.new_name)
        else:  # block, unblock, remove
            getattr(domains, args.command)(args.domain)
        print("OK")


if __name__ == "__main__":
    main()
