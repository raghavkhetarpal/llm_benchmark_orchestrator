"""
api/routes/models.py — Dynamic model, provider, and built-in dataset discovery.
"""

from fastapi import APIRouter, Query

from api.datasets import list_builtin_datasets
from workers.registry import get_judge_chain, list_models, list_providers

router = APIRouter()


@router.get("/models")
async def get_models(include_disabled: bool = Query(default=False)):
    """Return all registered models with availability, free-tier status, and limits."""
    return {
        "models": list_models(include_disabled=include_disabled),
        "judge_chain": get_judge_chain(),
    }


@router.get("/providers")
async def get_providers():
    """Return provider configuration status without exposing any secret values."""
    return {"providers": list_providers()}


@router.get("/datasets")
async def get_datasets():
    """Return built-in benchmark datasets."""
    return {"datasets": list_builtin_datasets()}
