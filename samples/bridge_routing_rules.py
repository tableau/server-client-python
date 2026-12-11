####
# Manage Tableau Bridge routing rules on a Tableau Cloud site.
#
# An allow rule sends a domain to a pool, optionally only for some projects.
# A block rule stops Bridge routing a domain.
#
#   python bridge_routing_rules.py list
#   python bridge_routing_rules.py show <rule-id>
#   python bridge_routing_rules.py create db.example.com --pool "Finance pool"
#   python bridge_routing_rules.py create db.example.com --pool "Finance pool" --project Sales
#   python bridge_routing_rules.py create blocked.example.com --block
#   python bridge_routing_rules.py update <rule-id> --pool "Other pool"
#   python bridge_routing_rules.py add-projects <rule-id> --project Marketing
#   python bridge_routing_rules.py remove-projects <rule-id> --project Sales
#   python bridge_routing_rules.py delete <rule-id>
#
# Pools and projects can be given by name or by id. Find rule ids with `list`.
# Sign-in values come from the usual options, environment variables or
# prompts (see _shared.py).
#
# Requirements: Tableau Cloud, site administrator, REST API 3.30+.
####

import argparse
import logging

import tableauserverclient as TSC

from _shared import add_common_arguments, build_auth, resolve_credentials


def find_id(kind, value, candidates):
    """Return the id of the one candidate whose id or name equals value."""
    matches = [c for c in candidates if value in (c.id, c.name)]
    if not matches:
        raise SystemExit(f"No {kind} with name or id {value!r} found.")
    if len(matches) > 1:
        raise SystemExit(f"{len(matches)} {kind}s match {value!r}; use the id instead.")
    return matches[0].id


EPILOG = """\
operations (what you must provide):
  list                          nothing (shows rule ids)
  show RULE_ID                  the rule id
  create DOMAIN (--pool P | --block) [--project PROJECT ...]
                                the domain, and either a pool (allow rule) or --block;
                                projects optionally limit an allow rule
  update RULE_ID [--domain D] [--pool P] [--block | --allow]
                                the rule id and at least one change
  add-projects RULE_ID --project PROJECT ...
                                the rule id and one or more projects
  remove-projects RULE_ID --project PROJECT ...
                                the rule id and one or more projects
  delete RULE_ID                the rule id (permanent)

Pools and projects can be given by name or id.

examples:
  bridge_routing_rules.py create db.example.com --pool "Finance pool" --project Sales
  bridge_routing_rules.py create blocked.example.com --block
  bridge_routing_rules.py update <rule-id> --pool "Other pool"
  bridge_routing_rules.py delete <rule-id>
"""


def main():
    parser = argparse.ArgumentParser(
        description="Manage Tableau Bridge routing rules.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    add_common_arguments(parser)
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    commands.add_parser("list", help="list rules and their ids", description="List rules. Nothing else is needed.")
    p = commands.add_parser("show", help="show one rule", description="Show a rule. You must provide the rule id.")
    p.add_argument("rule_id", help="rule id (see: list)")

    p = commands.add_parser(
        "create",
        help="create an allow or block rule",
        description="Create a rule. You must provide the domain and either --pool (allow rule) or --block (block rule). "
        "--project, repeatable, limits an allow rule to those projects.",
    )
    p.add_argument("domain", help="domain name or IP address the rule matches")
    p.add_argument("--pool", help="pool name or id; makes this an allow rule")
    p.add_argument("--block", action="store_true", help="make this a block rule (no pool, no projects)")
    p.add_argument("--project", action="append", default=[], help="limit an allow rule to this project (repeatable)")

    p = commands.add_parser(
        "update",
        help="change a rule's domain, pool or type",
        description="Update a rule. You must provide the rule id and at least one of --domain, --pool, --block, "
        "--allow. Switching a block rule to allow also needs --pool. Use add-projects / remove-projects to "
        "change project scope.",
    )
    p.add_argument("rule_id", help="rule id (see: list)")
    p.add_argument("--domain", help="new domain")
    p.add_argument("--pool", help="new pool name or id")
    kind = p.add_mutually_exclusive_group()
    kind.add_argument("--block", action="store_true", help="make it a block rule")
    kind.add_argument("--allow", action="store_true", help="make it an allow rule (needs --pool)")

    for name, verb in (("add-projects", "Add"), ("remove-projects", "Remove")):
        p = commands.add_parser(
            name,
            help=f"{verb.lower()} projects in an allow rule's scope",
            description=f"{verb} projects in a rule's scope. You must provide the rule id and one or more --project. "
            "Removing the last project makes the rule apply to all projects again.",
        )
        p.add_argument("rule_id", help="rule id (see: list)")
        p.add_argument("--project", action="append", required=True, help="project name or id (repeatable)")

    p = commands.add_parser(
        "delete", help="delete a rule (permanent)", description="Delete a rule. You must provide the rule id."
    )
    p.add_argument("rule_id", help="rule id (see: list)")

    args = parser.parse_args()
    if args.command == "create":
        if bool(args.pool) == args.block:
            parser.error("create needs exactly one of --pool (allow rule) or --block (block rule)")
        if args.block and args.project:
            parser.error("a block rule can't be limited to projects")
    if args.command == "update" and not (args.domain or args.pool or args.block or args.allow):
        parser.error("update needs at least one of --domain, --pool, --block, --allow")

    resolve_credentials(args)
    logging.basicConfig(level=getattr(logging, args.logging_level.upper()))

    server = TSC.Server(args.server, use_server_version=True)
    with server.auth.sign_in(build_auth(args)):
        rules = server.bridge_routing_rules

        def pool_id(value):
            return find_id("pool", value, server.bridge_pools.get())

        def project_ids(values):
            projects = list(TSC.Pager(server.projects))
            return [find_id("project", v, projects) for v in values]

        if args.command == "list":
            found = rules.get()
            print(f"{len(found)} rule(s)")
            for rule in found:
                print(f"  {rule}")
        elif args.command == "show":
            print(rules.get_by_id(args.rule_id))
        elif args.command == "create":
            rule = TSC.BridgeRoutingRuleItem(
                domain=args.domain,
                is_blocked=args.block,
                pool_id=pool_id(args.pool) if args.pool else None,
                project_ids=project_ids(args.project),
            )
            print("Created:", rules.create(rule))
        elif args.command == "update":
            is_blocked = True if args.block else False if args.allow else None
            print(
                "Updated:",
                rules.update(
                    args.rule_id,
                    domain=args.domain,
                    is_blocked=is_blocked,
                    pool_id=pool_id(args.pool) if args.pool else None,
                ),
            )
        elif args.command == "add-projects":
            print("Updated:", rules.add_projects(args.rule_id, project_ids(args.project)))
        elif args.command == "remove-projects":
            print("Updated:", rules.remove_projects(args.rule_id, project_ids(args.project)))
        elif args.command == "delete":
            rules.delete(args.rule_id)
            print(f"Deleted rule {args.rule_id}")


if __name__ == "__main__":
    main()
