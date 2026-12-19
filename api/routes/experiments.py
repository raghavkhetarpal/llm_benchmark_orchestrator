"""
api/routes/experiments.py — Batch benchmark experiment management & dataset validation.
"""

import csv
import io
import os
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from api.datasets import BUILTIN_DATASETS, parse_uploaded_dataset
from api.schemas import DatasetValidateRequest, ExperimentCreateRequest
from db import postgres
from scheduler.dispatcher import emit_lifecycle_event
from scheduler.queue_backend import enqueue_job_units
from workers.registry import is_model_enabled

router = APIRouter()

MAX_BATCH_PROMPTS = int(os.getenv("MAX_BATCH_PROMPTS", "20"))
MAX_BATCH_EVALUATIONS = int(os.getenv("MAX_BATCH_EVALUATIONS", "60"))


def get_heap_queue(request: Request):
    return request.app.state.heap_queue


@router.post("/validate")
async def validate_dataset(req: DatasetValidateRequest):
    try:
        items = parse_uploaded_dataset(req.content, req.format)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if len(items) > MAX_BATCH_PROMPTS:
        raise HTTPException(
            status_code=400,
            detail=f"Dataset has {len(items)} prompts, exceeding free-tier batch cap of {MAX_BATCH_PROMPTS}.",
        )
    return {"valid": True, "item_count": len(items), "items": items}


@router.post("", status_code=202)
async def create_experiment(
    req: ExperimentCreateRequest,
    heap_queue=Depends(get_heap_queue),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    for m in req.models:
        if not is_model_enabled(m):
            raise HTTPException(
                status_code=400,
                detail=f"Model '{m}' is disabled or not in the free-tier registry.",
            )

    if req.dataset_id:
        ds = BUILTIN_DATASETS.get(req.dataset_id)
        if not ds:
            raise HTTPException(status_code=404, detail=f"Unknown dataset '{req.dataset_id}'.")
        items = ds["items"]
        dataset_name = ds["id"]
        category = ds["category"]
    elif req.items:
        items = [it.model_dump() for it in req.items]
        dataset_name = "custom"
        category = items[0].get("category", "general")
    else:
        raise HTTPException(status_code=400, detail="Provide either dataset_id or items.")

    if len(items) > MAX_BATCH_PROMPTS:
        raise HTTPException(
            status_code=400,
            detail=f"Batch exceeds free-tier cap of {MAX_BATCH_PROMPTS} prompts.",
        )
    total_evals = len(items) * len(req.models)
    if total_evals > MAX_BATCH_EVALUATIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Batch requests {total_evals} evaluations, exceeding cap of {MAX_BATCH_EVALUATIONS} to protect free-tier quotas.",
        )

    exp_id = uuid.uuid4()
    jobs_spec = []
    job_dicts = []
    for item in items:
        job_id = uuid.uuid4()
        jd = {
            "job_id": str(job_id),
            "experiment_id": str(exp_id),
            "prompt": item["prompt"],
            "models": req.models,
            "original_models": req.models,
            "priority": req.priority,
            "category": item.get("category") or "general",
            "reference_answer": item.get("reference_answer"),
            "deterministic_check": item.get("deterministic_check"),
            "temperature": req.temperature,
            "max_tokens": req.max_tokens,
            "retry_count": 0,
        }
        job_dicts.append((job_id, jd))
        jobs_spec.append({
            "job_id": job_id,
            "prompt": item["prompt"],
            "models": req.models,
            "outbox_payload": jd,
            "priority": req.priority,
            "experiment_id": exp_id,
            "category": item.get("category") or "general",
            "reference_answer": item.get("reference_answer"),
            "deterministic_check": item.get("deterministic_check"),
            "temperature": req.temperature,
            "max_tokens": req.max_tokens,
        })

    resp_obj = {
        "experiment_id": str(exp_id),
        "name": req.name,
        "status": "queued",
        "total_prompts": len(items),
        "total_evaluations": total_evals,
    }
    try:
        batch_res = await postgres.insert_jobs_with_outbox_batch(
            jobs_spec=jobs_spec,
            experiment_spec={
                "experiment_id": exp_id,
                "name": req.name,
                "description": req.description,
                "dataset_name": dataset_name,
                "category": category,
                "models": req.models,
                "total_prompts": len(items),
            },
            idempotency_key=idempotency_key,
            idempotency_endpoint="/experiments",
            idempotency_response=resp_obj,
            idempotency_request_hash=postgres.compute_request_hash(req.model_dump(mode="json")),
        )
    except postgres.IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if batch_res.get("deduplicated"):
        return batch_res["response"]

    for job_id, jd in job_dicts:
        await emit_lifecycle_event("Submitted", str(job_id), detail=f"exp={req.name}")
        try:
            await enqueue_job_units(heap_queue, jd)
            await postgres.mark_outbox_dispatched(job_id)
        except Exception as exc:
            try:
                await postgres.record_outbox_error(job_id, str(exc))
            except Exception:
                pass
            raise

    return resp_obj


@router.get("")
async def list_experiments(limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0)):
    return {"experiments": await postgres.list_experiments(limit=limit, offset=offset)}


@router.get("/{experiment_id}")
async def get_experiment_detail(experiment_id: str):
    try:
        exp_uuid = uuid.UUID(experiment_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Invalid experiment ID")
    exp = await postgres.get_experiment(exp_uuid)
    if not exp:
        raise HTTPException(status_code=404, detail="Experiment not found")
    jobs_page = await postgres.list_jobs(experiment_id=exp_uuid, limit=100, offset=0)

    # Per-model aggregate inside this experiment
    pool = await postgres.get_pool()
    agg_rows = await pool.fetch(
        """
        SELECT
            r.model,
            COUNT(*) AS evaluations,
            COUNT(*) FILTER (WHERE r.error_kind IS NULL AND left(COALESCE(r.response, ''), 15) != '[Worker Failed]') AS successes,
            ROUND(AVG(s.total)::numeric, 2) AS avg_score,
            ROUND(AVG(r.latency_ms) FILTER (WHERE r.latency_ms IS NOT NULL)::numeric, 0) AS avg_latency_ms,
            ROUND(AVG(r.tokens_used) FILTER (WHERE r.tokens_used IS NOT NULL)::numeric, 0) AS avg_tokens
        FROM results r
        JOIN jobs j ON j.job_id = r.job_id
        LEFT JOIN scores s ON s.result_id = r.result_id
        WHERE j.experiment_id = $1
        GROUP BY r.model
        ORDER BY avg_score DESC NULLS LAST
        """,
        exp_uuid,
    )
    model_summary = [postgres._row_to_dict(r) for r in agg_rows]
    return {"experiment": exp, "jobs": jobs_page["jobs"], "model_summary": model_summary}


@router.get("/{experiment_id}/export")
async def export_experiment(experiment_id: str, format: str = Query(default="json")):
    detail = await get_experiment_detail(experiment_id)
    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["job_id", "category", "status", "avg_score", "prompt"])
        for j in detail["jobs"]:
            writer.writerow([j["job_id"], j.get("category"), j["status"], j.get("avg_score"), j["prompt"]])
        return PlainTextResponse(buf.getvalue(), media_type="text/csv")
    return detail
