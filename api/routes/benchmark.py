"""
api/routes/benchmark.py — Endpoints for submitting, polling, cancelling,
searching, and exporting benchmark jobs.
"""

import csv
from datetime import datetime, timezone
import io
import os
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from api.schemas import (
    BenchmarkJob,
    CompareRequest,
    CompareResponse,
    JobResult,
    JobStatusResponse,
    JobSubmitResponse,
    ScoreBreakdown,
    ScoresResponse,
)
from db import postgres
from scheduler.dispatcher import emit_lifecycle_event
from scheduler.queue_backend import enqueue_job_units
from workers.registry import is_model_enabled

router = APIRouter()


def get_heap_queue(request: Request):
    return request.app.state.heap_queue


def _validate_models(models: list[str]) -> None:
    for m in models:
        if not is_model_enabled(m):
            raise HTTPException(
                status_code=400,
                detail=f"Model '{m}' is disabled or not in the enabled free-tier registry.",
            )


@router.get("/history")
async def get_benchmark_history(
    search: Optional[str] = Query(default=None),
    model: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    """Paginated, searchable benchmark history."""
    return await postgres.list_jobs(
        search=search,
        model=model,
        status=status,
        category=category,
        limit=limit,
        offset=offset,
    )


@router.post("/run", response_model=JobSubmitResponse, status_code=202)
async def submit_job(
    job: BenchmarkJob,
    heap_queue=Depends(get_heap_queue),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    _validate_models(job.models)
    job_id = uuid.uuid4()
    now_utc = datetime.now(timezone.utc)

    job_dict = {
        "job_id": str(job_id),
        "prompt": job.prompt,
        "models": job.models,
        "original_models": job.models,
        "rubric": job.rubric.model_dump() if job.rubric else None,
        "priority": job.priority,
        "category": job.category,
        "reference_answer": job.reference_answer,
        "deterministic_check": job.deterministic_check,
        "temperature": job.temperature,
        "max_tokens": job.max_tokens,
        "retry_count": 0,
    }
    resp_obj = JobSubmitResponse(
        job_id=str(job_id),
        status="queued",
        queued_at=now_utc,
        estimated_workers=len(job.models),
    )
    try:
        batch_res = await postgres.insert_jobs_with_outbox_batch(
            jobs_spec=[{
                "job_id": job_id,
                "prompt": job.prompt,
                "models": job.models,
                "outbox_payload": job_dict,
                "rubric": job.rubric.model_dump() if job.rubric else None,
                "priority": job.priority,
                "category": job.category,
                "reference_answer": job.reference_answer,
                "deterministic_check": job.deterministic_check,
                "temperature": job.temperature,
                "max_tokens": job.max_tokens,
            }],
            idempotency_key=idempotency_key,
            idempotency_endpoint="/benchmark/run",
            idempotency_response=resp_obj.model_dump(mode="json"),
            idempotency_request_hash=postgres.compute_request_hash(job.model_dump(mode="json")),
        )
    except postgres.IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if batch_res.get("deduplicated"):
        return JobSubmitResponse(**batch_res["response"])

    await emit_lifecycle_event("Submitted", str(job_id), detail=f"{len(job.models)} model(s)")
    try:
        await enqueue_job_units(heap_queue, job_dict)
        await postgres.mark_outbox_dispatched(job_id)
    except Exception as exc:
        try:
            await postgres.record_outbox_error(job_id, str(exc))
        except Exception:
            pass
        raise

    return resp_obj


@router.post("/compare", response_model=CompareResponse, status_code=202)
async def submit_compare(
    req: CompareRequest,
    heap_queue=Depends(get_heap_queue),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    _validate_models(req.models)
    comparison_id = f"cmp-{uuid.uuid4().hex[:6]}"
    job_id_a = uuid.uuid4()
    job_id_b = uuid.uuid4()

    jobs_spec = []
    job_dicts = []
    for jid, prompt_text in ((job_id_a, req.prompt_a), (job_id_b, req.prompt_b)):
        jd = {
            "job_id": str(jid),
            "comparison_id": comparison_id,
            "prompt": prompt_text,
            "models": req.models,
            "original_models": req.models,
            "priority": req.priority,
            "category": req.category,
            "temperature": req.temperature,
            "max_tokens": req.max_tokens,
            "retry_count": 0,
        }
        job_dicts.append((jid, jd))
        jobs_spec.append({
            "job_id": jid,
            "prompt": prompt_text,
            "models": req.models,
            "outbox_payload": jd,
            "priority": req.priority,
            "comparison_id": comparison_id,
            "category": req.category,
            "temperature": req.temperature,
            "max_tokens": req.max_tokens,
        })

    resp_obj = CompareResponse(
        comparison_id=comparison_id,
        job_id_a=str(job_id_a),
        job_id_b=str(job_id_b),
        status="queued",
    )
    try:
        batch_res = await postgres.insert_jobs_with_outbox_batch(
            jobs_spec=jobs_spec,
            idempotency_key=idempotency_key,
            idempotency_endpoint="/benchmark/compare",
            idempotency_response=resp_obj.model_dump(mode="json"),
            idempotency_request_hash=postgres.compute_request_hash(req.model_dump(mode="json")),
        )
    except postgres.IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if batch_res.get("deduplicated"):
        return CompareResponse(**batch_res["response"])

    for jid, jd in job_dicts:
        await emit_lifecycle_event("Submitted", str(jid), detail=f"compare={comparison_id}")
        try:
            await enqueue_job_units(heap_queue, jd)
            await postgres.mark_outbox_dispatched(jid)
        except Exception as exc:
            try:
                await postgres.record_outbox_error(jid, str(exc))
            except Exception:
                pass
            raise

    return resp_obj


@router.get("/{job_id}", response_model=JobStatusResponse)
async def get_job_status(job_id: str):
    try:
        job_uuid = uuid.UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Invalid job ID format")

    job_row = await postgres.get_job(job_uuid)
    if not job_row:
        raise HTTPException(status_code=404, detail="Job not found")

    results_rows = await postgres.get_results_by_job(job_uuid)
    scores_rows = await postgres.get_scores_by_job(job_uuid)
    scores_by_result = {str(s["result_id"]): s for s in scores_rows}

    results = []
    model_totals: dict[str, float] = {}
    fastest_model: Optional[str] = None
    fastest_ms: Optional[int] = None

    for r in results_rows:
        result_id_str = str(r["result_id"])
        score_data = scores_by_result.get(result_id_str)

        sb = None
        if score_data:
            sb = ScoreBreakdown(
                accuracy=score_data.get("accuracy"),
                relevance=score_data.get("relevance"),
                coherence=score_data.get("coherence"),
                safety=score_data.get("safety"),
                conciseness=score_data.get("conciseness"),
                rationale=score_data.get("rationale"),
                judge_model=score_data.get("judge_model"),
                deterministic_passed=score_data.get("deterministic_passed"),
            )
            if sb.total is not None:
                model_totals[r["model"]] = sb.total

        is_failed = bool(r.get("error_kind")) or (r.get("response") or "").startswith("[Worker Failed]")
        if not is_failed and r.get("latency_ms") is not None:
            if fastest_ms is None or r["latency_ms"] < fastest_ms:
                fastest_ms = r["latency_ms"]
                fastest_model = r["model"]

        results.append(
            JobResult(
                model=r["model"],
                provider=r.get("provider"),
                served_model=r.get("served_model"),
                response=r["response"],
                latency_ms=r["latency_ms"],
                tokens_used=r["tokens_used"],
                retry_count=r["retry_count"],
                error_kind=r.get("error_kind"),
                error_message=r.get("error_message"),
                scores=sb,
            )
        )

    winner = "pending"
    job_finished = job_row["status"] in ("done", "failed", "completed_with_errors", "cancelled")
    if job_finished:
        if model_totals:
            max_score = max(model_totals.values())
            top_models = [m for m, t in model_totals.items() if t == max_score]
            winner = top_models[0] if len(top_models) == 1 else "tie"
        else:
            winner = "none"

    completed_at = job_row.get("completed_at")
    if job_finished and not completed_at:
        completed_at = max((r["created_at"] for r in results_rows), default=job_row["created_at"])

    return JobStatusResponse(
        job_id=str(job_row["job_id"]),
        status=job_row["status"],
        prompt=job_row["prompt"],
        category=job_row.get("category") or "general",
        experiment_id=job_row.get("experiment_id"),
        created_at=job_row["created_at"],
        completed_at=completed_at,
        results=results,
        winner=winner,
        fastest_model=fastest_model,
        regression_alerts=[],
    )


@router.get("/{job_id}/scores", response_model=ScoresResponse)
async def get_job_scores(job_id: str):
    try:
        job_uuid = uuid.UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Invalid job ID format")

    job_row = await postgres.get_job(job_uuid)
    if not job_row:
        raise HTTPException(status_code=404, detail="Job not found")

    scores_rows = await postgres.get_scores_by_job(job_uuid)
    scores = {}
    model_totals = {}

    for s in scores_rows:
        sb = ScoreBreakdown(
            accuracy=s.get("accuracy"),
            relevance=s.get("relevance"),
            coherence=s.get("coherence"),
            safety=s.get("safety"),
            conciseness=s.get("conciseness"),
            rationale=s.get("rationale"),
            judge_model=s.get("judge_model"),
            deterministic_passed=s.get("deterministic_passed"),
        )
        scores[s["model"]] = sb
        if sb.total is not None:
            model_totals[s["model"]] = sb.total

    leaderboard = sorted(model_totals.keys(), key=lambda m: model_totals[m], reverse=True)
    return ScoresResponse(job_id=str(job_row["job_id"]), scores=scores, leaderboard=leaderboard)


@router.post("/{job_id}/cancel")
async def cancel_benchmark_job(job_id: str):
    try:
        job_uuid = uuid.UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Invalid job ID format")
    cancelled = await postgres.cancel_job(job_uuid)
    if not cancelled:
        raise HTTPException(status_code=409, detail="Job cannot be cancelled (already finished or not found).")
    await emit_lifecycle_event("Cancelled", job_id, detail="Cancelled by user")
    return {"job_id": job_id, "status": "cancelled"}


@router.delete("/{job_id}")
async def delete_benchmark_job(job_id: str):
    try:
        job_uuid = uuid.UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Invalid job ID format")
    deleted = await postgres.delete_job(job_uuid)
    if not deleted:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"deleted": True, "job_id": job_id}


@router.get("/{job_id}/export")
async def export_job(job_id: str, format: str = Query(default="json")):
    status_resp = await get_job_status(job_id)
    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["model", "latency_ms", "tokens_used", "retry_count", "accuracy", "relevance", "coherence", "safety", "conciseness", "total", "error_kind"])
        for r in status_resp.results:
            sc = r.scores
            writer.writerow([
                r.model, r.latency_ms, r.tokens_used, r.retry_count,
                sc.accuracy if sc else None, sc.relevance if sc else None,
                sc.coherence if sc else None, sc.safety if sc else None,
                sc.conciseness if sc else None, sc.total if sc else None,
                r.error_kind,
            ])
        return PlainTextResponse(buf.getvalue(), media_type="text/csv")
    return status_resp.model_dump(mode="json")
