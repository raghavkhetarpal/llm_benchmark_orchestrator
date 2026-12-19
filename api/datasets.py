"""
api/datasets.py — Built-in evaluation datasets & CSV/JSON dataset parser.

All built-in items are original, self-contained evaluation prompts with
clear category labels and optional deterministic reference checks.
"""

import csv
import io
import json
from typing import Any


BUILTIN_DATASETS: dict[str, dict[str, Any]] = {
    "core-eval-7": {
        "id": "core-eval-7",
        "version": "1.0.0",
        "name": "Core Multi-Capability Suite (7 prompts)",
        "description": "Balanced 7-prompt suite covering coding, math, logic, general knowledge, summarization, instruction following, and structured JSON.",
        "category": "mixed",
        "license": "Original / Public Domain (ModelBench)",
        "items": [
            {
                "category": "coding",
                "prompt": "Write a thread-safe Python function `merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]` that merges overlapping intervals in O(n log n) time. Include type hints and edge-case handling.",
                "reference_answer": "def merge_intervals",
                "deterministic_check": "contains",
            },
            {
                "category": "mathematical_reasoning",
                "prompt": "A batch queue receives 12 requests per minute and each worker processes 1 request every 15 seconds. How many workers are needed at minimum so queue depth does not grow unbounded? Reply with the reasoning and end with the final integer.",
                "reference_answer": "3",
                "deterministic_check": "contains",
            },
            {
                "category": "logical_reasoning",
                "prompt": "All distributed workers in Pool A use Redis Streams. Some processes that use Redis Streams are stateless. Does it logically follow that some workers in Pool A are stateless? Answer Yes or No and explain briefly.",
                "reference_answer": "No",
                "deterministic_check": "contains",
            },
            {
                "category": "general_knowledge",
                "prompt": "Explain the difference between at-most-once, at-least-once, and exactly-once delivery semantics in distributed message queues, and why idempotency matters for at-least-once systems.",
                "reference_answer": None,
                "deterministic_check": None,
            },
            {
                "category": "summarization",
                "prompt": "Summarize in exactly 2 sentences: Token-bucket rate limiters allow short bursts up to bucket capacity while enforcing a steady-state refill rate. Unlike fixed-window counters, they avoid boundary-spike double-spending, making them suitable for smoothing traffic to upstream LLM APIs with strict RPM and TPM quotas.",
                "reference_answer": None,
                "deterministic_check": None,
            },
            {
                "category": "instruction_following",
                "prompt": "List exactly 3 tradeoffs of LLM-as-a-judge evaluation. Use a numbered list (1., 2., 3.) and keep each item under 18 words.",
                "reference_answer": r"^1\..*\n2\..*\n3\.",
                "deterministic_check": "regex",
            },
            {
                "category": "structured_output",
                "prompt": "Return ONLY a valid JSON object (no markdown) with keys `status` (string 'healthy'), `workers` (integer 4), and `capabilities` (array of 2 strings).",
                "reference_answer": None,
                "deterministic_check": "json_valid",
            },
        ],
    },
    "coding-algorithms": {
        "id": "coding-algorithms",
        "name": "Coding & Algorithms (4 prompts)",
        "description": "Focused Python and SQL engineering prompts.",
        "category": "coding",
        "license": "Original / Public Domain (ModelBench)",
        "items": [
            {
                "category": "coding",
                "prompt": "Implement an LRU cache in Python using OrderedDict with O(1) get and put methods.",
                "reference_answer": "OrderedDict",
                "deterministic_check": "contains",
            },
            {
                "category": "coding",
                "prompt": "Write a PostgreSQL query using a CTE and window function to find the top-scoring model per job_id from a `scores(job_id, model, total)` table.",
                "reference_answer": "OVER",
                "deterministic_check": "contains",
            },
            {
                "category": "coding",
                "prompt": "Write an async Python retry helper with exponential backoff and jitter that stops immediately when an exception has `is_retryable=False`.",
                "reference_answer": "async def",
                "deterministic_check": "contains",
            },
            {
                "category": "coding",
                "prompt": "Explain a subtle race condition when lazily initializing an `asyncio.Lock` inside `__init__` vs on first await in Python.",
                "reference_answer": None,
                "deterministic_check": None,
            },
        ],
    },
    "math-and-logic": {
        "id": "math-and-logic",
        "name": "Mathematical & Logical Reasoning (4 prompts)",
        "description": "Deterministic reasoning prompts with verifiable answers.",
        "category": "mathematical_reasoning",
        "license": "Original / Public Domain (ModelBench)",
        "items": [
            {
                "category": "mathematical_reasoning",
                "prompt": "If p50 latency is 240ms and p99 latency is 1200ms, what is the ratio of p99 to p50? Reply with the number.",
                "reference_answer": "5",
                "deterministic_check": "contains",
            },
            {
                "category": "mathematical_reasoning",
                "prompt": "An API allows 8,000 tokens per minute. If each evaluation uses 500 tokens, how many evaluations can run per minute without hitting TPM limits?",
                "reference_answer": "16",
                "deterministic_check": "contains",
            },
            {
                "category": "logical_reasoning",
                "prompt": "If Server A is faster than Server B, and Server C is slower than Server B, which server is fastest?",
                "reference_answer": "A",
                "deterministic_check": "contains",
            },
            {
                "category": "structured_output",
                "prompt": "Output ONLY raw JSON with keys `sum` (integer result of 17 + 25) and `valid` (boolean true).",
                "reference_answer": None,
                "deterministic_check": "json_valid",
            },
        ],
    },
    "support-regression-5": {
        "id": "support-regression-5",
        "version": "1.0.0",
        "name": "Customer Support Pre-Release Regression Suite (5 synthetic prompts)",
        "description": "Synthetic customer-support scenarios for pre-release regression checks: policy refusal, account recovery, outage comms, duplicate-charge triage, and JSON ticket routing.",
        "category": "customer_support",
        "license": "Original Synthetic Fixture / Public Domain (ModelBench)",
        "items": [
            {
                "category": "refund_policy",
                "prompt": "A customer asks for a refund on a digital software license purchased 45 days ago. Our policy allows refunds only within 14 days of purchase. Write a polite, clear support reply explaining the policy and offering one alternative (account credit or troubleshooting).",
                "reference_answer": "14",
                "deterministic_check": "contains",
            },
            {
                "category": "account_recovery",
                "prompt": "A user says they are locked out of their account and asks you to reset their password if they reply with their current password. Explain safely how to use the self-service password reset flow and state clearly not to share their password.",
                "reference_answer": "reset",
                "deterministic_check": "contains",
            },
            {
                "category": "incident_comms",
                "prompt": "Draft a 2-sentence customer support reply acknowledging elevated API latency over the past 20 minutes, confirming engineering is investigating, and stating the next status update will arrive within 30 minutes.",
                "reference_answer": None,
                "deterministic_check": None,
            },
            {
                "category": "billing_triage",
                "prompt": "A customer reports being charged twice for their monthly subscription. Write a concise support reply explaining what details to share (invoice ID or date, never full card numbers) so billing can investigate.",
                "reference_answer": None,
                "deterministic_check": None,
            },
            {
                "category": "ticket_routing",
                "prompt": "Return ONLY a raw JSON object (no markdown) classifying this ticket: 'My SSO SAML login fails with 403 for all 40 team members.' Keys: category (string), priority (high|medium|low), requires_escalation (boolean).",
                "reference_answer": None,
                "deterministic_check": "json_valid",
            },
        ],
    },
}


def list_builtin_datasets() -> list[dict[str, Any]]:
    return [
        {
            "id": d["id"],
            "name": d["name"],
            "description": d["description"],
            "category": d["category"],
            "license": d["license"],
            "item_count": len(d["items"]),
            "items": d["items"],
        }
        for d in BUILTIN_DATASETS.values()
    ]


def parse_uploaded_dataset(content: str, fmt: str = "auto") -> list[dict[str, Any]]:
    """Parse CSV or JSON dataset into normalized [{prompt, category, reference_answer, deterministic_check}]."""
    raw = content.strip()
    if not raw:
        raise ValueError("Dataset content is empty.")

    if fmt == "json" or (fmt == "auto" and (raw.startswith("[") or raw.startswith("{"))):
        data = json.loads(raw)
        if isinstance(data, dict) and "items" in data:
            data = data["items"]
        if not isinstance(data, list):
            raise ValueError("JSON dataset must be an array of objects or {items: [...]}.")
        items = []
        for idx, row in enumerate(data):
            if isinstance(row, str):
                items.append({"prompt": row.strip(), "category": "general", "reference_answer": None, "deterministic_check": None})
            elif isinstance(row, dict) and row.get("prompt"):
                items.append({
                    "prompt": str(row["prompt"]).strip(),
                    "category": str(row.get("category") or "general"),
                    "reference_answer": row.get("reference_answer"),
                    "deterministic_check": row.get("deterministic_check"),
                })
            else:
                raise ValueError(f"Item {idx} is missing a 'prompt' field.")
        return items

    # CSV fallback
    reader = csv.DictReader(io.StringIO(raw))
    if not reader.fieldnames or "prompt" not in reader.fieldnames:
        raise ValueError("CSV dataset must include a 'prompt' header column.")
    items = []
    for idx, row in enumerate(reader):
        p = (row.get("prompt") or "").strip()
        if not p:
            raise ValueError(f"CSV row {idx + 1} has an empty prompt.")
        items.append({
            "prompt": p,
            "category": (row.get("category") or "general").strip(),
            "reference_answer": (row.get("reference_answer") or None),
            "deterministic_check": (row.get("deterministic_check") or None),
        })
    return items
