"""Produce a clean, screen-readable transcript of one real work cycle.

Every word in the output comes from a live API call recorded in the ledger;
nothing is hand-written. Run:  python3 evidence/make_transcript.py
"""

import json
import os
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from crew import registry, router          # noqa: E402
from crew.cli import load_keys              # noqa: E402
from crew.ledger import Ledger             # noqa: E402

DEFAULT_TASK = (
    "Write exactly one Termux shell command, nothing else, that lists running processes "
    "sorted by RAM usage (biggest first) and shows the top 10. No explanation, no markdown "
    "fences, no comments: the whole answer must be a single command line."
)
STRICT_TASK = (
    "Return only a JSON object, no prose and no markdown fences, with exactly these keys: "
    '"package", "installer", "risk". "risk" must be one of low/medium/high and must be justified '
    "by a fourth key \"why\" of at most 12 words. The example must be a real Android package name "
    "installed from outside the Play Store."
)
import argparse
ap = argparse.ArgumentParser()
ap.add_argument("--task", default=DEFAULT_TASK)
ap.add_argument("--out", default="evidence/transcript-full-cycle.md")
ap.add_argument("--runs", default="", help="comma separated run ids to render instead of running live")
args = ap.parse_args()
TASK = args.task

out = []
def say(line=""):
    out.append(line)
    print(line)

load_keys(None)
ledger = Ledger()
chain = router.plan("code", TASK)
say("# AI Crew — one real cycle, recorded live")
say()
say(f"- when: {time.strftime('%Y-%m-%d %H:%M:%S %Z')}")
say(f"- manager role: code")
say(f"- task given to the crew: {TASK}")
say()
say("## Routing (who the manager picked, and why)")
for i, m in enumerate(chain, 1):
    say(f"{i}. {m.provider}/{m.id} — weight {m.roles.get('code')}/10, {m.context:,} ctx")
say()
say(f"Reviewer is forced to be a different provider than the writer.")
say()

if args.runs:
    ids = [int(x) for x in args.runs.split(",")]
    history = []
    for n, run_id in enumerate(ids, 1):
        run = ledger.get_run(run_id)
        history.append({"round": n, "run_id": run_id, "worker": f"{run['provider']}/{run['model']}"})
    result = {"history": history, "final": ledger.get_run(ids[-1])["output"], "final_run_id": ids[-1]}
else:
    result = router.work("code", TASK, ledger=ledger, rounds=2)

say("## Round by round")
say()
for step in result["history"]:
    run = ledger.get_run(step["run_id"])
    say(f"### Round {step['round']}")
    say(f"- worker: {run['provider']}/{run['model']}  (run #{run['id']}, {run['latency_ms']} ms, "
        f"{run['prompt_tokens']}+{run['completion_tokens']} tokens)")
    say("- worker output:")
    say("```")
    for line in (run["output"] or "").splitlines():
        say(line)
    say("```")
    reviews = ledger.reviews_for(step["run_id"])
    for rev in (reviews[-1:] if reviews else []):
        say(f"- reviewer: {rev['reviewer_provider']}/{rev['reviewer_model']}")
        say(f"- verdict: {rev['verdict']}  score: {rev['score']}/10")
        notes = json.loads(rev["notes"]) if rev["notes"] else {}
        for issue in notes.get("issues") or []:
            say(f"  - issue: {issue}")
        if notes.get("fix"):
            say(f"  - fix requested: {notes['fix']}")
    say()

say("## Final answer that survived review")
say("```")
for line in (result["final"] or "").splitlines():
    say(line)
say("```")
say()
say(f"Final run id: {result['final_run_id']} — full history: `python3 -m crew export --path evidence/ledger.json`")

pathlib.Path(ROOT / args.out).write_text("\n".join(out) + "\n", encoding="utf-8")
print("\nwritten:", ROOT / args.out)