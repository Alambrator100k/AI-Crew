"""Offline tests: routing, fallback, review separation, ledger.

Run with: python3 -m pytest -q   (or: python3 tests/test_crew.py)
No network and no API keys needed.
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crew import client, registry, router  # noqa: E402
from crew.ledger import Ledger  # noqa: E402


def with_keys():
    os.environ["GROQ_API_KEY"] = "test-groq"
    os.environ["OPENROUTER_API_KEY"] = "test-openrouter"
    os.environ.pop("COHERE_API_KEY", None)


def fake_call_factory(behaviour):
    calls = []

    def fake(model, prompt, system=None, image_url=None, max_tokens=1024, temperature=0.3, retries=2):
        calls.append((model.provider, model.id))
        result = behaviour(model)
        if result is None:
            return client.Reply(ok=False, error="HTTP 429: rate limited")
        return client.Reply(ok=True, text=result, prompt_tokens=10, completion_tokens=20, latency_ms=5)

    return fake, calls


def test_plan_prefers_best_weight_for_role():
    with_keys()
    chain = router.plan("code", "x")
    assert chain, "expected at least one code model"
    assert chain[0].roles["code"] >= chain[-1].roles["code"]


def test_execute_falls_through_on_failure():
    with_keys()
    ledger = Ledger(tempfile.mktemp(suffix=".db"))

    def behaviour(model):
        if model.provider == "groq":
            return None  # simulate 429 on every groq model
        return "answer from openrouter"

    fake, calls = fake_call_factory(behaviour)
    original = client.call
    client.call = fake
    try:
        assignment = router.execute("code", "write a parser", ledger=ledger, limit=3)
    finally:
        client.call = original

    assert assignment.ok
    assert assignment.model.provider == "openrouter"
    assert any(provider == "groq" for provider, _ in calls), "should have tried groq first"
    assert ledger.get_run(assignment.run_id)["provider"] == "openrouter"


def test_review_uses_a_different_provider():
    with_keys()
    ledger = Ledger(tempfile.mktemp(suffix=".db"))
    run_id = ledger.record_run("code", "task", "groq", "openai/gpt-oss-120b", True, output="draft code")

    fake, calls = fake_call_factory(lambda model: '{"verdict":"revise","score":6,"issues":["no tests"],"fix":"add a test"}')
    original = client.call
    client.call = fake
    try:
        verdict = router.review(run_id, ledger=ledger)
    finally:
        client.call = original

    assert calls[0][0] != "groq", "reviewer must not be the drafting provider"
    assert verdict["verdict"] == "revise"
    assert verdict["score"] == 6
    assert ledger.reviews_for(run_id)[0]["verdict"] == "revise"


def test_parse_verdict_tolerates_prose():
    verdict = router.parse_verdict('Sure!\n{"verdict":"approve","score":9,"issues":[],"fix":""}\nthanks')
    assert verdict["verdict"] == "approve"
    assert verdict["score"] == 9


def test_registry_hides_card_only_providers():
    with_keys()
    names = {model.provider for model in registry.available_models()}
    assert "cerebras" not in names
    assert "groq" in names


def test_ledger_stats_shape():
    ledger = Ledger(tempfile.mktemp(suffix=".db"))
    ledger.record_run("code", "t", "groq", "m", True, output="x")
    ledger.record_run("code", "t", "groq", "m", False, error="HTTP 500")
    stats = ledger.stats()
    assert stats["runs"] == 2
    assert stats["ok"] == 1


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"pass {name}")
            except AssertionError as exc:
                failures += 1
                print(f"FAIL {name}: {exc}")
    print("failures:", failures)
    raise SystemExit(1 if failures else 0)