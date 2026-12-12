"""Command line: how the manager drives the crew."""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import client, registry, router
from .ledger import Ledger


def load_keys(path: str | None) -> int:
    """Load API keys from a JSON file into the environment.

    The file holds {"GROQ_API_KEY": "...", ...}. It is the copy the vault owns;
    this program only reads it.
    """
    path = path or os.environ.get("AI_CREW_KEYS") or os.path.expanduser("~/.config/ai-crew/keys.json")
    if not os.path.exists(path):
        return 0
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    loaded = 0
    for key, value in data.items():
        if isinstance(value, str) and value and not os.environ.get(key):
            os.environ[key] = value
            loaded += 1
    return loaded


def cmd_employees(args: argparse.Namespace) -> int:
    rows = registry.roster_rows()
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    for row in rows:
        state = "blocked: needs card" if row["blocked"] else ("ready" if row["key_present"] else "no key")
        print(f"- {row['model']}  [{row['provider']}, {row['context']:,} ctx, {state}]")
        print(f"    good at: {row['strengths']}")
        if row["notes"]:
            print(f"    {row['notes']}")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    models = registry.all_models()
    if args.role:
        models = registry.available_models(role=args.role)
    ok = 0
    for model in models:
        prov = registry.provider(model.provider)
        if prov and (prov.needs_card or prov.key() is None):
            print(f"skip  {prov.name}/{model.id}: {'needs card' if prov.needs_card else 'no key'}")
            continue
        reply = client.ping(model)
        if reply.ok:
            ok += 1
            print(f"ready {model.provider}/{model.id}  {reply.latency_ms} ms  -> {reply.text[:40]!r}")
        else:
            print(f"fail  {model.provider}/{model.id}  {reply.error[:160]}")
    print(f"\n{ok} model(s) answered")
    return 0 if ok else 1


def cmd_plan(args: argparse.Namespace) -> int:
    chain = router.plan(args.role, args.task, limit=args.limit)
    for index, model in enumerate(chain, 1):
        print(f"{index}. {model.provider}/{model.id}  weight {model.roles.get(args.role)}/10")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    task = args.task or sys.stdin.read()
    if not task.strip():
        raise SystemExit("empty task")
    assignment = router.execute(args.role, task, limit=args.limit, max_tokens=args.max_tokens)
    print(assignment.text)
    print(f"\n-- assigned to {assignment.model.provider}/{assignment.model.id}"
          f"  (run #{assignment.run_id}, role {assignment.role})", file=sys.stderr)
    if args.review:
        verdict = router.review(assignment.run_id)
        print(f"-- reviewed by {verdict['reviewer']}: {verdict['verdict']}"
              f" score {verdict['score']}", file=sys.stderr)
        if verdict["issues"]:
            for issue in verdict["issues"]:
                print(f"   issue: {issue}", file=sys.stderr)
        if verdict["fix"]:
            print(f"   fix: {verdict['fix']}", file=sys.stderr)
    return 0


def cmd_review(args: argparse.Namespace) -> int:
    verdict = router.review(args.run_id)
    print(json.dumps(verdict, ensure_ascii=False, indent=2))
    return 0


def cmd_panel(args: argparse.Namespace) -> int:
    result = router.panel(args.role, args.task or sys.stdin.read(), size=args.size)
    print(result["merged"])
    print("\n-- answers:", file=sys.stderr)
    for answer in result["answers"]:
        print(f"   {answer['model']}: {'ok' if answer['ok'] else 'failed'} (run #{answer['run_id']})", file=sys.stderr)
    return 0


def cmd_work(args: argparse.Namespace) -> int:
    task = args.task or sys.stdin.read()
    if not task.strip():
        raise SystemExit("empty task")
    result = router.work(args.role, task, rounds=args.rounds)
    print(result["final"])
    print("\n-- the cycle:", file=sys.stderr)
    for step in result["history"]:
        print(
            f"   round {step['round']}: {step['worker']} wrote (run #{step['run_id']}),"
            f" {step['reviewer']} said {step['verdict']} ({step['score']}/10)",
            file=sys.stderr,
        )
        for issue in step["issues"]:
            print(f"     issue: {issue}", file=sys.stderr)
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    ledger = Ledger()
    stats = ledger.stats()
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    print(Ledger().export(args.path))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="crew", description="Free-tier model crew with a manager review step")
    parser.add_argument("--keys", help="path to keys.json (default ~/.config/ai-crew/keys.json)")
    sub = parser.add_subparsers(dest="command", required=True)

    employees = sub.add_parser("employees", help="list the roster: each model, its strengths, its status")
    employees.add_argument("--json", action="store_true")
    employees.set_defaults(func=cmd_employees)

    doctor = sub.add_parser("doctor", help="live check: which models answer right now")
    doctor.add_argument("--role", default=None)
    doctor.set_defaults(func=cmd_doctor)

    plan = sub.add_parser("plan", help="show the chain the router would use")
    plan.add_argument("--role", required=True)
    plan.add_argument("--task", default="")
    plan.add_argument("--limit", type=int, default=4)
    plan.set_defaults(func=cmd_plan)

    run = sub.add_parser("run", help="assign a task to the crew")
    run.add_argument("--role", default="code", choices=sorted(router.SYSTEM))
    run.add_argument("--task", default="")
    run.add_argument("--limit", type=int, default=4)
    run.add_argument("--max-tokens", type=int, default=1200)
    run.add_argument("--review", action="store_true", help="also send the result to a second provider")
    run.set_defaults(func=cmd_run)

    review = sub.add_parser("review", help="review a recorded run")
    review.add_argument("--run-id", type=int, required=True)
    review.set_defaults(func=cmd_review)

    panel = sub.add_parser("panel", help="several workers answer, one merges")
    panel.add_argument("--role", default="reason", choices=sorted(router.SYSTEM))
    panel.add_argument("--task", default="")
    panel.add_argument("--size", type=int, default=3)
    panel.set_defaults(func=cmd_panel)

    work = sub.add_parser("work", help="assign, review, and revise until the reviewer approves")
    work.add_argument("--role", default="code", choices=sorted(router.SYSTEM))
    work.add_argument("--task", default="")
    work.add_argument("--rounds", type=int, default=2)
    work.set_defaults(func=cmd_work)

    stats = sub.add_parser("stats", help="ledger summary")
    stats.set_defaults(func=cmd_stats)

    export = sub.add_parser("export", help="dump the ledger as JSON evidence")
    export.add_argument("--path", default="ledger-export.json")
    export.set_defaults(func=cmd_export)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    load_keys(args.keys)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())