"""The manager logic: assign, execute, review.

The router never decides policy on its own. It takes a role from the manager,
picks the best free model for that role, falls through the chain when a model
fails, and hands the draft to a different provider for review.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from . import client
from .ledger import Ledger
from .registry import Model, available_models, model_by_id

SYSTEM = {
    "plan": (
        "You are a planning worker in a small engineering crew. Turn the task into a short,"
        " ordered plan with concrete steps, risks and what to verify at the end. No filler."
    ),
    "code": (
        "You are a senior engineer. Return working code, complete files, no placeholders."
        " Explain decisions in at most three lines after the code. Python first unless the task"
        " names another language."
    ),
    "review": (
        "You are a strict reviewer. Find real defects: wrong logic, missing error handling,"
        " security problems, broken assumptions. Be specific and short. Do not praise."
    ),
    "reason": "You are an analyst. Answer directly, show the reasoning steps that matter, and state uncertainty.",
    "writer": "You write clear, plain text. Short sentences. No marketing language.",
    "arabic": "أنت كاتب عربي. اكتب بعربية واضحة ومباشرة، بجُمل قصيرة، بدون حشو أو مبالغة.",
    "multilingual": "Answer in the language of the request. Keep terminology exact.",
    "vision": "You read images. Describe what is actually visible, then answer the question about it.",
    "long": "You read long documents. Quote the exact lines you rely on, then answer.",
    "fast": "Be brief and precise. One short paragraph unless asked for more.",
    "tools": "Return only valid JSON matching the requested schema.",
}

REVIEW_SYSTEM = (
    "You are the reviewer in a crew. You did not write this draft. Judge it against the task."
    " Reply with JSON only, no prose outside it:\n"
    '{"verdict":"approve"|"revise"|"reject","score":0-10,'
    '"issues":["..."],"fix":"one concrete instruction"}'
)


@dataclass
class Assignment:
    role: str
    task: str
    chain: list[Model]
    run_id: int
    model: Model
    text: str
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error


def plan(role: str, task: str, limit: int = 4, require_key: bool = True) -> list[Model]:
    """The chain the manager would try for this role, best first.

    The chain is diversified: if the two best models come from the same
    provider, the best model from another provider is promoted to second place,
    so one provider's outage or rate limit cannot stop the assignment.
    """
    if role not in SYSTEM:
        raise ValueError(f"unknown role {role!r}; choose from {sorted(SYSTEM)}")
    ranked = available_models(role=role, require_key=require_key)
    if len(ranked) >= 2 and ranked[0].provider == ranked[1].provider:
        for index, model in enumerate(ranked[1:], start=1):
            if model.provider != ranked[0].provider:
                ranked.insert(1, ranked.pop(index))
                break
    return ranked[:limit]


def execute(role: str, task: str, ledger: Ledger | None = None, limit: int = 4,
            system: str | None = None, image_url: str | None = None,
            max_tokens: int = 1200, temperature: float = 0.3) -> Assignment:
    ledger = ledger or Ledger()
    chain = plan(role, task, limit=limit)
    if not chain:
        raise RuntimeError(
            f"no model available for role {role!r}: no API key set for a provider that covers it"
        )
    system = system or SYSTEM[role]
    errors = []
    for model in chain:
        reply = client.call(
            model, task, system=system, image_url=image_url,
            max_tokens=max_tokens, temperature=temperature,
        )
        run_id = ledger.record_run(
            role=role, task=task, provider=model.provider, model=model.id, ok=reply.ok,
            error=reply.error, latency_ms=reply.latency_ms,
            prompt_tokens=reply.prompt_tokens, completion_tokens=reply.completion_tokens,
            output=reply.text,
        )
        if reply.ok and reply.text:
            return Assignment(role, task, chain, run_id, model, reply.text)
        errors.append(f"{model.provider}/{model.id}: {reply.error}")
    raise RuntimeError("every model in the chain failed: " + " | ".join(errors))


def pick_reviewer(drafter: Model, role: str = "review") -> Model | None:
    """A reviewer from a different provider than the one that wrote the draft."""
    for model in available_models(role=role):
        if model.provider != drafter.provider:
            return model
    for model in available_models(role=role):
        return model
    return None


def parse_verdict(text: str) -> dict:
    match = re.search(r"\{.*\}", text, re.S)
    if match:
        try:
            data = json.loads(match.group(0))
            return {
                "verdict": str(data.get("verdict", "unparsed")).lower(),
                "score": data.get("score"),
                "issues": data.get("issues") or [],
                "fix": data.get("fix") or "",
            }
        except Exception:
            pass
    # Fallback: a long or truncated reply can still carry the verdict and score.
    verdict = re.search(r'"verdict"\s*:\s*"([a-z]+)"', text)
    score = re.search(r'"score"\s*:\s*(\d+(?:\.\d+)?)', text)
    fix = re.search(r'"fix"\s*:\s*"([^"]{1,400})', text)
    issues = re.findall(r'"issues"\s*:\s*\[(.*?)\]', text, re.S)
    issue_list = re.findall(r'"([^"]{3,200})"', issues[0]) if issues else []
    if verdict:
        return {
            "verdict": verdict.group(1).lower(),
            "score": float(score.group(1)) if score else None,
            "issues": issue_list,
            "fix": fix.group(1) if fix else "",
        }
    return {"verdict": "unparsed", "score": None, "issues": [], "fix": ""}
    return {
        "verdict": str(data.get("verdict", "unparsed")).lower(),
        "score": data.get("score"),
        "issues": data.get("issues") or [],
        "fix": data.get("fix") or "",
    }


def review(run_id: int, ledger: Ledger | None = None) -> dict:
    ledger = ledger or Ledger()
    run = ledger.get_run(run_id)
    if run is None:
        raise SystemExit(f"no run {run_id}")
    drafter = model_by_id(run["model"])
    candidates = []
    if drafter is not None:
        candidates = [m for m in available_models(role="review") if m.provider != drafter.provider]
        candidates += [m for m in available_models(role="review") if m.provider == drafter.provider]
    else:
        candidates = available_models(role="review")
    if not candidates:
        raise RuntimeError("no reviewer available: no second provider key is set")
    prompt = (
        f"TASK:\n{run['task']}\n\nDRAFT FROM {run['provider']}/{run['model']}:\n{run['output']}\n\n"
        "Judge the draft against the task."
    )
    last_error = ""
    for reviewer in candidates[:3]:
        for attempt in range(2):
            ask = prompt if attempt == 0 else prompt + "\n\nAnswer with the JSON object only. No other text."
            reply = client.call(reviewer, ask, system=REVIEW_SYSTEM, max_tokens=3000, temperature=0)
            if not reply.ok:
                last_error = f"{reviewer.provider}/{reviewer.id}: {reply.error}"
                break
            verdict = parse_verdict(reply.text)
            if verdict["verdict"] != "unparsed":
                ledger.record_review(
                    run_id=run_id, provider=reviewer.provider, model=reviewer.id,
                    verdict=verdict["verdict"], score=verdict["score"],
                    notes=json.dumps({"issues": verdict["issues"], "fix": verdict["fix"]}, ensure_ascii=False),
                )
                verdict["reviewer"] = f"{reviewer.provider}/{reviewer.id}"
                verdict["run_id"] = run_id
                return verdict
            last_error = f"{reviewer.provider}/{reviewer.id}: reply had no verdict ({len(reply.text)} chars)"
    ledger.record_review(run_id=run_id, provider=candidates[0].provider, model=candidates[0].id,
                         verdict="unparsed", score=None, notes=json.dumps({"issues": [], "fix": "", "error": last_error}))
    return {"verdict": "unparsed", "score": None, "issues": [], "fix": "", "reviewer": "none", "run_id": run_id, "error": last_error}


def work(role: str, task: str, ledger: Ledger | None = None, rounds: int = 2,
         limit: int = 4, max_tokens: int = 1200) -> dict:
    """The full manager cycle: assign, review, and send it back once if asked.

    ``rounds`` counts review rounds. The worker gets the reviewer's fix as a
    follow-up instruction, never the reviewer's identity, so the crew stays
    honest: whoever writes is judged by someone else.
    """
    ledger = ledger or Ledger()
    history = []
    current_task = task
    assignment = None
    for round_index in range(rounds):
        assignment = execute(role, current_task, ledger=ledger, limit=limit, max_tokens=max_tokens)
        verdict = review(assignment.run_id, ledger=ledger)
        history.append(
            {
                "round": round_index + 1,
                "run_id": assignment.run_id,
                "worker": f"{assignment.model.provider}/{assignment.model.id}",
                "reviewer": verdict["reviewer"],
                "verdict": verdict["verdict"],
                "score": verdict["score"],
                "issues": verdict["issues"],
            }
        )
        if verdict["verdict"] == "approve" or verdict["verdict"] not in ("revise", "reject"):
            break
        if not verdict.get("fix"):
            break
        if round_index + 1 < rounds:
            current_task = (
                f"{task}\n\nThe reviewer rejected the previous attempt. Fix exactly this and return"
                f" the complete revised answer:\n{verdict['fix']}\nIssues raised: "
                + "; ".join(verdict["issues"])
            )
    return {
        "task": task,
        "final": assignment.text if assignment else "",
        "final_run_id": assignment.run_id if assignment else None,
        "worker": f"{assignment.model.provider}/{assignment.model.id}" if assignment else "",
        "history": history,
    }


def panel(role: str, task: str, size: int = 3, ledger: Ledger | None = None) -> dict:
    """Ask several workers, then let a reviewer merge them. Good for hard calls."""
    ledger = ledger or Ledger()
    chain = plan(role, task, limit=size)
    answers = []
    for model in chain:
        reply = client.call(model, task, system=SYSTEM[role], max_tokens=900)
        run_id = ledger.record_run(
            role=role, task=task, provider=model.provider, model=model.id, ok=reply.ok,
            error=reply.error, latency_ms=reply.latency_ms,
            prompt_tokens=reply.prompt_tokens, completion_tokens=reply.completion_tokens,
            output=reply.text,
        )
        answers.append({"model": f"{model.provider}/{model.id}", "run_id": run_id, "text": reply.text, "ok": reply.ok})
    good = [a for a in answers if a["ok"]]
    if not good:
        raise RuntimeError("panel: every worker failed")
    merge_prompt = "TASK:\n" + task + "\n\nCANDIDATE ANSWERS:\n" + "\n\n".join(
        f"[{a['model']}]\n{a['text']}" for a in good
    ) + "\n\nWrite the single best answer. Take the strongest parts, drop anything wrong."
    merger = None
    for model in available_models(role="review"):
        merger = model
        break
    merged = client.call(merger, merge_prompt, system=SYSTEM[role], max_tokens=1200) if merger else None
    return {"answers": answers, "merged": merged.text if merged and merged.ok else ""}