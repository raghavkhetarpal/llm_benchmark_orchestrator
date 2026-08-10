"""
api/routes/benchmark.py — Endpoints for submitting and querying benchmark jobs.

Provides POST /benchmark/run, POST /benchmark/compare,
GET /benchmark/{job_id}, and GET /benchmark/{job_id}/scores.
"""

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request

from api.schemas import (
    BenchmarkJob,
    CompareRequest,
    CompareResponse,
    JobSubmitResponse,
    JobStatusResponse,
    ScoresResponse,
    JobResult,
    ScoreBreakdown,
    Alert,
)
from db import postgres

router = APIRouter()


def get_heap_queue(request: Request):
    """Retrieve the global heap_queue from app state."""
    return request.app.state.heap_queue


@router.post("/run", response_model=JobSubmitResponse, status_code=202)
async def submit_job(job: BenchmarkJob, heap_queue=Depends(get_heap_queue)):
    """
    Submit a benchmark job.
    
    The job is written to PostgreSQL and pushed to the priority queue.
    """
    job_id = uuid.uuid4()
    
    # Write to DB
    inserted = await postgres.insert_job(
        job_id=job_id,
        prompt=job.prompt,
        models=job.models,
        rubric=job.rubric.model_dump() if job.rubric else None,
        priority=job.priority,
    )
    
    # Push to queue
    job_dict = {
        "job_id": str(job_id),
        "prompt": job.prompt,
        "models": job.models,
        "priority": job.priority,
        "retry_count": 0,
    }
    heap_queue.push(job_dict, job.priority)
    
    return JobSubmitResponse(
        job_id=str(job_id),
        status=inserted["status"],
        queued_at=inserted["created_at"],
        estimated_workers=len(job.models),
    )


@router.post("/compare", response_model=CompareResponse, status_code=202)
async def submit_compare(req: CompareRequest, heap_queue=Depends(get_heap_queue)):
    """
    Submit two prompts for A/B comparison across the same models.
    """
    comparison_id = f"cmp-{uuid.uuid4().hex[:6]}"
    job_id_a = uuid.uuid4()
    job_id_b = uuid.uuid4()
    
    # Job A
    await postgres.insert_job(
        job_id=job_id_a,
        prompt=req.prompt_a,
        models=req.models,
        priority=req.priority,
    )
    job_a_dict = {
        "job_id": str(job_id_a),
        "prompt": req.prompt_a,
        "models": req.models,
        "priority": req.priority,
        "retry_count": 0,
    }
    heap_queue.push(job_a_dict, req.priority)
    
    # Job B
    await postgres.insert_job(
        job_id=job_id_b,
        prompt=req.prompt_b,
        models=req.models,
        priority=req.priority,
    )
    job_b_dict = {
        "job_id": str(job_id_b),
        "prompt": req.prompt_b,
        "models": req.models,
        "priority": req.priority,
        "retry_count": 0,
    }
    heap_queue.push(job_b_dict, req.priority)
    
    return CompareResponse(
        comparison_id=comparison_id,
        job_id_a=str(job_id_a),
        job_id_b=str(job_id_b),
        status="queued"
    )


@router.get("/{job_id}", response_model=JobStatusResponse)
async def get_job_status(job_id: str):
    """
    Poll a job's status and partial or complete results.
    """
    try:
        job_uuid = uuid.UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Invalid job ID format")

    job_row = await postgres.get_job(job_uuid)
    if not job_row:
        raise HTTPException(status_code=404, detail="Job not found")

    results_rows = await postgres.get_results_by_job(job_uuid)
    scores_rows = await postgres.get_scores_by_job(job_uuid)
    
    # Map scores by result_id
    scores_by_result = {str(s["result_id"]): s for s in scores_rows}
    
    results = []
    model_totals = {}
    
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
            )
            # Capture total for winner calculation if completed
            if sb.total is not None:
                model_totals[r["model"]] = sb.total

        results.append(JobResult(
            model=r["model"],
            response=r["response"],
            latency_ms=r["latency_ms"],
            tokens_used=r["tokens_used"],
            retry_count=r["retry_count"],
            scores=sb
        ))

    # Determine winner
    winner = "pending"
    job_finished = job_row["status"] in ("done", "failed", "completed_with_errors")
    
    if job_finished:
        if model_totals:
            max_score = max(model_totals.values())
            top_models = [m for m, t in model_totals.items() if t == max_score]
            if len(top_models) == 1:
                winner = top_models[0]
            else:
                winner = "tie"
        else:
            winner = "none"
            
    # For now, regression alerts returned inside jobs are empty (unless specified otherwise)
    # The architecture specs fetching alerts globally.
    
    # Completed at can be derived from status or last result
    completed_at = None
    if job_finished:
        if results_rows:
            # use the max created_at of results as a proxy for completed_at if not explicitly tracked
            completed_at = max(r["created_at"] for r in results_rows)
        else:
            completed_at = job_row["created_at"] # fallback

    return JobStatusResponse(
        job_id=str(job_row["job_id"]),
        status=job_row["status"],
        prompt=job_row["prompt"],
        created_at=job_row["created_at"],
        completed_at=completed_at,
        results=results,
        winner=winner,
        regression_alerts=[],
    )


@router.get("/{job_id}/scores", response_model=ScoresResponse)
async def get_job_scores(job_id: str):
    """
    Returns only the scoring breakdown for a job, no text.
    """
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
        )
        scores[s["model"]] = sb
        if sb.total is not None:
            model_totals[s["model"]] = sb.total
            
    leaderboard = sorted(model_totals.keys(), key=lambda m: model_totals[m], reverse=True)
    
    return ScoresResponse(
        job_id=str(job_row["job_id"]),
        scores=scores,
        leaderboard=leaderboard
    )
