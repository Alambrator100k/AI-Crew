"""Provider and model registry: who works here, what they are good at.

Only free tiers belong in this file. A provider marked ``needs_card`` is kept
for documentation but is never selected, because the owner's rule is that
nothing paid is used without his approval.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Model:
    id: str
    provider: str
    label: str
    context: int
    # Role -> weight (1..10). A role is how the manager assigns work.
    roles: dict = field(default_factory=dict)
    notes: str = ""
    vision: bool = False


@dataclass(frozen=True)
class Provider:
    name: str
    kind: str  # "openai" | "cohere"
    base_url: str
    env: str
    site: str
    free_tier: str
    rpm: int = 20
    needs_card: bool = False
    needs_phone: bool = False
    models: tuple = ()

    def key(self) -> str | None:
        value = os.environ.get(self.env, "").strip()
        return value or None


PROVIDERS: tuple[Provider, ...] = (
    Provider(
        name="groq",
        kind="openai",
        base_url="https://api.groq.com/openai/v1",
        env="GROQ_API_KEY",
        site="console.groq.com",
        free_tier="free, no card: rate limited per model",
        rpm=30,
        models=(
            Model(
                id="openai/gpt-oss-120b",
                provider="groq",
                label="GPT-OSS 120B (Groq)",
                context=131072,
                roles={"code": 9, "reason": 8, "review": 8, "plan": 8},
                notes="strong generalist, very fast on Groq hardware",
            ),
            Model(
                id="openai/gpt-oss-20b",
                provider="groq",
                label="GPT-OSS 20B (Groq)",
                context=131072,
                roles={"fast": 9, "code": 6, "writer": 6},
                notes="cheap drafting and classification",
            ),
            Model(
                id="qwen/qwen3.8-27b",
                provider="groq",
                label="Qwen 3.8 27B (Groq)",
                context=131072,
                roles={"code": 8, "multilingual": 8, "writer": 7},
                notes="good at code and non-English text",
            ),
            Model(
                id="allam-2-7b",
                provider="groq",
                label="ALLaM 2 7B (Groq)",
                context=4096,
                roles={"arabic": 8, "fast": 6},
                notes="Arabic-first model by SDAIA",
            ),
        ),
    ),
    Provider(
        name="openrouter",
        kind="openai",
        base_url="https://openrouter.ai/api/v1",
        env="OPENROUTER_API_KEY",
        site="openrouter.ai",
        free_tier="free :free models, ~50 requests/day without credits",
        rpm=20,
        models=(
            Model(
                id="nvidia/nemotron-3-ultra-550b-a55b:free",
                provider="openrouter",
                label="Nemotron 3 Ultra 550B (OpenRouter)",
                context=131072,
                roles={"reason": 9, "review": 9, "plan": 8},
                notes="biggest free reasoner in the roster; use it as the reviewer",
            ),
            Model(
                id="nvidia/nemotron-3.5-super-vl:free",
                provider="openrouter",
                label="Nemotron 3.5 Super VL (OpenRouter)",
                context=131072,
                roles={"vision": 9, "reason": 6},
                vision=True,
                notes="reads images: screenshots, UI bugs, diagrams",
            ),
            Model(
                id="google/gemma-4-31b-it:free",
                provider="openrouter",
                label="Gemma 4 31B (OpenRouter)",
                context=131072,
                roles={"fast": 8, "writer": 8, "multilingual": 7},
                notes="good short-form writing and summaries",
            ),
            Model(
                id="nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
                provider="openrouter",
                label="Nemotron 3 Nano Omni (OpenRouter)",
                context=131072,
                roles={"fast": 7, "code": 6},
                notes="small reasoning model, good second opinion",
            ),
            Model(
                id="scaledown/toolcall:free",
                provider="openrouter",
                label="ScaleDown ToolCall (OpenRouter)",
                context=32768,
                roles={"tools": 9},
                notes="tuned for structured tool/function calls",
            ),
        ),
    ),
    Provider(
        name="cohere",
        kind="cohere",
        base_url="https://api.cohere.com",
        env="COHERE_API_KEY",
        site="dashboard.cohere.com",
        free_tier="free trial keys, rate limited, no card",
        rpm=20,
        models=(
            Model(
                id="command-a-03-2025",
                provider="cohere",
                label="Command A (Cohere)",
                context=256000,
                roles={"reason": 8, "review": 7, "long": 9, "writer": 7},
                notes="256k context, enterprise writing and RAG",
            ),
            Model(
                id="c4ai-aya-expanse-32b",
                provider="cohere",
                label="Aya Expanse 32B (Cohere)",
                context=128000,
                roles={"arabic": 9, "multilingual": 9, "writer": 7},
                notes="strongest free Arabic model in the roster",
            ),
            Model(
                id="c4ai-aya-vision-32b",
                provider="cohere",
                label="Aya Vision 32B (Cohere)",
                context=16384,
                roles={"vision": 8, "multilingual": 7},
                vision=True,
                notes="image understanding, multilingual",
            ),
        ),
    ),
    # Documented, not selectable: they want a card before the first request.
    Provider(
        name="cerebras",
        kind="openai",
        base_url="https://api.cerebras.ai/v1",
        env="CEREBRAS_API_KEY",
        site="cloud.cerebras.ai",
        free_tier="$5 free credits but a payment method is required first",
        needs_card=True,
        models=(),
    ),
    Provider(
        name="gemini",
        kind="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        env="GEMINI_API_KEY",
        site="aistudio.google.com",
        free_tier="free tier, no card: needs an authorization key (AQ.*) and 2-step verification on the Google account",
        rpm=10,
        models=(
            Model(
                id="gemini-3.1-pro-preview",
                provider="gemini",
                label="Gemini 3.1 Pro (preview)",
                context=1048576,
                roles={"long": 10, "reason": 10, "review": 9, "code": 9},
                vision=True,
                notes="1M context; the strongest free reasoner in the roster",
            ),
            Model(
                id="gemini-3-flash-preview",
                provider="gemini",
                label="Gemini 3 Flash (preview)",
                context=1048576,
                roles={"long": 9, "fast": 9, "vision": 9, "code": 8},
                vision=True,
                notes="fast and long: good first pass over a whole repo",
            ),
            Model(
                id="gemini-3.1-flash-lite",
                provider="gemini",
                label="Gemini 3.1 Flash Lite",
                context=1048576,
                roles={"long": 8, "fast": 9, "vision": 7},
                vision=True,
                notes="cheapest Gemini: good for quick passes over long text",
            ),
        ),
    ),
)

ROLES = (
    "plan",
    "code",
    "review",
    "reason",
    "writer",
    "arabic",
    "multilingual",
    "vision",
    "long",
    "fast",
    "tools",
)


def provider(name: str) -> Provider | None:
    for item in PROVIDERS:
        if item.name == name:
            return item
    return None


def all_models() -> list[Model]:
    return [m for p in PROVIDERS for m in p.models]


def model_by_id(model_id: str) -> Model | None:
    for item in all_models():
        if item.id == model_id:
            return item
    return None


def available_models(role: str | None = None, require_key: bool = True) -> list[Model]:
    """Models that can actually run right now, best first for ``role``."""
    out = []
    for model in all_models():
        prov = provider(model.provider)
        if prov is None or prov.needs_card:
            continue
        if require_key and prov.key() is None:
            continue
        if role and role not in model.roles:
            continue
        out.append(model)
    if role:
        out.sort(key=lambda m: (-m.roles.get(role, 0), m.context))
    return out


def roster_rows() -> list[dict]:
    """The employee list the owner asked for: model, strength, assigned role."""
    rows = []
    for model in all_models():
        prov = provider(model.provider)
        best = sorted(model.roles.items(), key=lambda kv: -kv[1])[:3]
        rows.append(
            {
                "model": model.label,
                "provider": model.provider,
                "site": prov.site if prov else "",
                "free": prov.free_tier if prov else "",
                "key_present": bool(prov and prov.key()),
                "blocked": bool(prov and prov.needs_card),
                "context": model.context,
                "strengths": ", ".join(f"{role} {weight}/10" for role, weight in best),
                "notes": model.notes,
            }
        )
    return rows