"""
workers/registry.py — Centralized Model & Provider Registry for ModelBench.

Single source of truth for all supported LLM providers, model metadata,
free-tier eligibility, context windows, rate limits, concurrency limits,
and judge eligibility. Frontend and API endpoints discover models from here.
"""

from dataclasses import asdict, dataclass, field
import os
from typing import Optional


@dataclass(frozen=True)
class ProviderSpec:
    provider: str
    display_name: str
    credential_env_var: str
    free_tier: bool
    requires_billing: bool
    enabled_by_default: bool
    docs_url: str
    default_concurrency: int
    rpm_limit: int
    tpm_limit: Optional[int] = None
    rpd_limit: Optional[int] = None
    notes: str = ""

    def has_credentials(self) -> bool:
        return bool(os.getenv(self.credential_env_var, "").strip())

    def is_enabled(self) -> bool:
        if self.enabled_by_default:
            return True
        return os.getenv("ENABLE_PAID_MODELS", "false").lower() == "true"

    def to_dict(self) -> dict:
        data = asdict(self)
        data["credentials_configured"] = self.has_credentials()
        data["enabled"] = self.is_enabled()
        return data


@dataclass(frozen=True)
class ModelSpec:
    model_id: str
    provider: str
    display_name: str
    family: str
    availability: str  # "active" | "transient_degraded" | "disabled"
    free_tier: bool
    requires_billing: bool
    enabled_by_default: bool
    capabilities: tuple[str, ...] = ("chat", "benchmark")
    context_window: int = 128000
    default_max_tokens: int = 1024
    concurrency: int = 5
    rpm_limit: int = 30
    tpm_limit: Optional[int] = None
    rpd_limit: Optional[int] = None
    is_judge_capable: bool = False
    is_reasoning_model: bool = False
    description: str = ""

    def to_dict(self) -> dict:
        prov = PROVIDER_REGISTRY[self.provider]
        creds_ok = prov.has_credentials()
        enabled = self.enabled_by_default or (
            os.getenv("ENABLE_PAID_MODELS", "false").lower() == "true"
        )
        return {
            "model_id": self.model_id,
            "provider": self.provider,
            "provider_display_name": prov.display_name,
            "display_name": self.display_name,
            "family": self.family,
            "availability": self.availability,
            "free_tier": self.free_tier,
            "requires_billing": self.requires_billing,
            "enabled_by_default": self.enabled_by_default,
            "enabled": enabled,
            "credentials_configured": creds_ok,
            "selectable": enabled and creds_ok and self.availability != "disabled",
            "capabilities": list(self.capabilities),
            "context_window": self.context_window,
            "default_max_tokens": self.default_max_tokens,
            "concurrency": self.concurrency,
            "rpm_limit": self.rpm_limit,
            "tpm_limit": self.tpm_limit,
            "rpd_limit": self.rpd_limit,
            "is_judge_capable": self.is_judge_capable,
            "is_reasoning_model": self.is_reasoning_model,
            "description": self.description,
        }


PROVIDER_REGISTRY: dict[str, ProviderSpec] = {
    "groq": ProviderSpec(
        provider="groq",
        display_name="Groq",
        credential_env_var="GROQ_API_KEY",
        free_tier=True,
        requires_billing=False,
        enabled_by_default=True,
        docs_url="https://console.groq.com/docs/models",
        default_concurrency=int(os.getenv("WORKER_SEMAPHORE_GROQ", "4")),
        rpm_limit=30,
        tpm_limit=8000,
        rpd_limit=1000,
        notes="Free plan org-level limits (verified 8,000 TPM / 1,000 RPD).",
    ),
    "gemini": ProviderSpec(
        provider="gemini",
        display_name="Google Gemini",
        credential_env_var="GEMINI_API_KEY",
        free_tier=True,
        requires_billing=False,
        enabled_by_default=True,
        docs_url="https://ai.google.dev/gemini-api/docs/models",
        default_concurrency=int(os.getenv("WORKER_SEMAPHORE_GEMINI", "3")),
        rpm_limit=15,
        tpm_limit=250000,
        rpd_limit=1000,
        notes="Google AI Studio free tier; no credit card required.",
    ),
    "openrouter": ProviderSpec(
        provider="openrouter",
        display_name="OpenRouter (Free)",
        credential_env_var="OPENROUTER_API_KEY",
        free_tier=True,
        requires_billing=False,
        enabled_by_default=True,
        docs_url="https://openrouter.ai/models?max_price=0",
        default_concurrency=int(os.getenv("WORKER_SEMAPHORE_OPENROUTER", "2")),
        rpm_limit=20,
        tpm_limit=None,
        rpd_limit=50,
        notes="Shared 20 RPM / 50 RPD free pool across :free endpoints (1,000 RPD with $10 lifetime credit).",
    ),
    "openai": ProviderSpec(
        provider="openai",
        display_name="OpenAI (BYOK)",
        credential_env_var="OPENAI_API_KEY",
        free_tier=False,
        requires_billing=True,
        enabled_by_default=False,
        docs_url="https://platform.openai.com/docs/pricing",
        default_concurrency=int(os.getenv("WORKER_SEMAPHORE_OPENAI", "3")),
        rpm_limit=60,
        tpm_limit=30000,
        rpd_limit=None,
        notes="Disabled by default — requires prepaid billing. Set ENABLE_PAID_MODELS=true to enable.",
    ),
}


def _groq_sem() -> int:
    return int(os.getenv("WORKER_SEMAPHORE_GROQ", "4"))


def _gemini_sem() -> int:
    return int(os.getenv("WORKER_SEMAPHORE_GEMINI", "3"))


def _openrouter_sem() -> int:
    return int(os.getenv("WORKER_SEMAPHORE_OPENROUTER", "2"))


def _openai_sem() -> int:
    return int(os.getenv("WORKER_SEMAPHORE_OPENAI", "3"))


MODEL_REGISTRY: dict[str, ModelSpec] = {
    # -------------------------------------------------------------------------
    # Groq (Verified 2026-12-07)
    # -------------------------------------------------------------------------
    "openai/gpt-oss-120b": ModelSpec(
        model_id="openai/gpt-oss-120b",
        provider="groq",
        display_name="GPT-OSS 120B (Groq)",
        family="gpt-oss",
        availability="active",
        free_tier=True,
        requires_billing=False,
        enabled_by_default=True,
        capabilities=("chat", "reasoning", "code", "judge"),
        context_window=131072,
        default_max_tokens=1024,
        concurrency=_groq_sem(),
        rpm_limit=30,
        tpm_limit=8000,
        rpd_limit=1000,
        is_judge_capable=True,
        is_reasoning_model=True,
        description="120B open-weight reasoning model on Groq; primary LLM-as-a-judge.",
    ),
    "openai/gpt-oss-20b": ModelSpec(
        model_id="openai/gpt-oss-20b",
        provider="groq",
        display_name="GPT-OSS 20B (Groq)",
        family="gpt-oss",
        availability="active",
        free_tier=True,
        requires_billing=False,
        enabled_by_default=True,
        capabilities=("chat", "reasoning", "code"),
        context_window=131072,
        default_max_tokens=1024,
        concurrency=_groq_sem(),
        rpm_limit=30,
        tpm_limit=8000,
        rpd_limit=1000,
        is_judge_capable=False,
        is_reasoning_model=True,
        description="High-speed 20B open-weight reasoning model on Groq.",
    ),
    "qwen/qwen3.8-27b": ModelSpec(
        model_id="qwen/qwen3.8-27b",
        provider="groq",
        display_name="Qwen 3.8 27B (Groq)",
        family="qwen",
        availability="active",
        free_tier=True,
        requires_billing=False,
        enabled_by_default=True,
        capabilities=("chat", "reasoning", "code", "judge"),
        context_window=131072,
        default_max_tokens=1024,
        concurrency=_groq_sem(),
        rpm_limit=30,
        tpm_limit=8000,
        rpd_limit=1000,
        is_judge_capable=True,
        is_reasoning_model=False,
        description="Qwen 3.8 27B dense model on Groq; fast and serves as Fallback Judge #1.",
    ),
    "allam-2-7b": ModelSpec(
        model_id="allam-2-7b",
        provider="groq",
        display_name="ALLaM 2 7B (Groq)",
        family="allam",
        availability="active",
        free_tier=True,
        requires_billing=False,
        enabled_by_default=True,
        capabilities=("chat",),
        context_window=4096,
        default_max_tokens=1024,
        concurrency=_groq_sem(),
        rpm_limit=30,
        tpm_limit=8000,
        rpd_limit=1000,
        is_judge_capable=False,
        is_reasoning_model=False,
        description="Lightweight 7B baseline model hosted on Groq.",
    ),
    # -------------------------------------------------------------------------
    # Google Gemini (Verified 2026-12-07)
    # -------------------------------------------------------------------------
    "gemini-3.5-flash-lite": ModelSpec(
        model_id="gemini-3.5-flash-lite",
        provider="gemini",
        display_name="Gemini 3.5 Flash-Lite",
        family="gemini",
        availability="active",
        free_tier=True,
        requires_billing=False,
        enabled_by_default=True,
        capabilities=("chat", "code", "judge"),
        context_window=1048576,
        default_max_tokens=1024,
        concurrency=_gemini_sem(),
        rpm_limit=15,
        tpm_limit=250000,
        rpd_limit=1000,
        is_judge_capable=True,
        is_reasoning_model=False,
        description="Low-latency 1M-context Gemini Flash-Lite; Fallback Judge #2.",
    ),
    "gemini-3.6-flash": ModelSpec(
        model_id="gemini-3.6-flash",
        provider="gemini",
        display_name="Gemini 3.6 Flash",
        family="gemini",
        availability="active",
        free_tier=True,
        requires_billing=False,
        enabled_by_default=True,
        capabilities=("chat", "reasoning", "code"),
        context_window=1048576,
        default_max_tokens=1024,
        concurrency=_gemini_sem(),
        rpm_limit=15,
        tpm_limit=250000,
        rpd_limit=1000,
        is_judge_capable=False,
        is_reasoning_model=False,
        description="Active Gemini 3.6 Flash (1M ctx); successor to deprecated gemini-3.5-flash.",
    ),
    # -------------------------------------------------------------------------
    # OpenRouter Free Tier (Verified 2026-12-07)
    # -------------------------------------------------------------------------
    "google/gemma-4-26b-a4b-it:free": ModelSpec(
        model_id="google/gemma-4-26b-a4b-it:free",
        provider="openrouter",
        display_name="Gemma 4 26B A4B (Free)",
        family="gemma",
        availability="active",
        free_tier=True,
        requires_billing=False,
        enabled_by_default=True,
        capabilities=("chat", "reasoning"),
        context_window=262144,
        default_max_tokens=1024,
        concurrency=_openrouter_sem(),
        rpm_limit=20,
        rpd_limit=50,
        is_judge_capable=False,
        is_reasoning_model=False,
        description="Google Gemma 4 26B MoE open-weight model via OpenRouter :free.",
    ),
    "nvidia/nemotron-3.5-lightning:free": ModelSpec(
        model_id="nvidia/nemotron-3.5-lightning:free",
        provider="openrouter",
        display_name="Nemotron 3.5 Lightning (Free)",
        family="nemotron",
        availability="active",
        free_tier=True,
        requires_billing=False,
        enabled_by_default=True,
        capabilities=("chat", "reasoning", "code"),
        context_window=1000000,
        default_max_tokens=1024,
        concurrency=_openrouter_sem(),
        rpm_limit=20,
        rpd_limit=50,
        is_judge_capable=False,
        is_reasoning_model=True,
        description="NVIDIA Nemotron 3.5 Lightning (1M ctx) reasoning model via OpenRouter :free.",
    ),
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free": ModelSpec(
        model_id="nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        provider="openrouter",
        display_name="Nemotron 3 Nano 30B (Free)",
        family="nemotron",
        availability="active",
        free_tier=True,
        requires_billing=False,
        enabled_by_default=True,
        capabilities=("chat", "reasoning"),
        context_window=256000,
        default_max_tokens=1024,
        concurrency=_openrouter_sem(),
        rpm_limit=20,
        rpd_limit=50,
        is_judge_capable=False,
        is_reasoning_model=True,
        description="NVIDIA Nemotron 3 Nano 30B reasoning model via OpenRouter :free.",
    ),
    "openrouter/free": ModelSpec(
        model_id="openrouter/free",
        provider="openrouter",
        display_name="OpenRouter Free Auto-Router",
        family="router",
        availability="active",
        free_tier=True,
        requires_billing=False,
        enabled_by_default=True,
        capabilities=("chat",),
        context_window=200000,
        default_max_tokens=1024,
        concurrency=_openrouter_sem(),
        rpm_limit=20,
        rpd_limit=50,
        is_judge_capable=False,
        is_reasoning_model=False,
        description="OpenRouter dynamic zero-cost router across active :free endpoints.",
    ),
    # -------------------------------------------------------------------------
    # OpenAI Optional BYOK (Disabled by default — paid billing required)
    # -------------------------------------------------------------------------
    "gpt-4o": ModelSpec(
        model_id="gpt-4o",
        provider="openai",
        display_name="GPT-4o (BYOK Paid)",
        family="gpt",
        availability="disabled",
        free_tier=False,
        requires_billing=True,
        enabled_by_default=False,
        capabilities=("chat", "reasoning", "code", "judge"),
        context_window=128000,
        default_max_tokens=1024,
        concurrency=_openai_sem(),
        rpm_limit=60,
        tpm_limit=30000,
        is_judge_capable=True,
        is_reasoning_model=False,
        description="Paid OpenAI GPT-4o (disabled by default; enable via ENABLE_PAID_MODELS=true).",
    ),
}


DEFAULT_JUDGE_CHAIN: tuple[str, ...] = (
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
    "gemini-3.5-flash-lite",
)


def get_model(model_id: str) -> Optional[ModelSpec]:
    return MODEL_REGISTRY.get(model_id)


def list_models(include_disabled: bool = False) -> list[dict]:
    models = []
    for spec in MODEL_REGISTRY.values():
        d = spec.to_dict()
        if include_disabled or d["enabled"]:
            models.append(d)
    return models


def list_providers() -> list[dict]:
    return [p.to_dict() for p in PROVIDER_REGISTRY.values()]


def is_model_enabled(model_id: str) -> bool:
    spec = MODEL_REGISTRY.get(model_id)
    if spec is None:
        return False
    if spec.enabled_by_default:
        return True
    return os.getenv("ENABLE_PAID_MODELS", "false").lower() == "true"


def get_judge_chain() -> list[str]:
    env_primary = os.getenv("JUDGE_MODEL", "").strip()
    chain = list(DEFAULT_JUDGE_CHAIN)
    if env_primary and env_primary in MODEL_REGISTRY and env_primary not in chain:
        chain.insert(0, env_primary)
    return [m for m in chain if is_model_enabled(m)]
