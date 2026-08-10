import re

def process(filepath):
    with open(filepath, "r", encoding="utf-8") as f:
        content = f.read()
        
    content = content.replace("import logging", "import structlog")
    content = content.replace("logger = logging.getLogger(__name__)", "logger = structlog.get_logger(__name__)")
    
    # Very manual replacements for dispatcher.py to be absolutely correct
    if "dispatcher.py" in filepath:
        replacements = [
            ('logger.info("Dispatcher started")', 'logger.info("dispatcher_started")'),
            ('logger.info("Dispatcher stopped")', 'logger.info("dispatcher_stopped")'),
            ('logger.info("POPPED JOB FROM HEAP: %s", job.get("job_id"))', 'logger.info("popped_job_from_heap", job_id=job.get("job_id"))'),
            ('logger.info("Job %s targets models: %s", job.get("job_id"), models)', 'logger.info("job_targets_models", job_id=job.get("job_id"), models=models)'),
            ('logger.info("Calling _dispatch_single for job %s, model %s", job.get("job_id"), model)', 'logger.info("calling_dispatch_single", job_id=job.get("job_id"), model=model)'),
            ('logger.error("Dispatcher loop crashed: %s", e, exc_info=True)', 'logger.error("dispatcher_loop_crashed", error=str(e), exc_info=True)'),
            ('logger.error("Job=%s caused %d loop crashes, sending directly to DLQ", job.get("job_id"), crash_count)', 'logger.error("job_max_loop_crashes", job_id=job.get("job_id"), crash_count=crash_count)'),
            ('logger.warning("Re-queued job=%s after loop crash (attempt %d/3)", job.get("job_id"), crash_count)', 'logger.warning("requeued_after_crash", job_id=job.get("job_id"), crash_count=crash_count)'),
            ('logger.info("Inside _dispatch_single for job %s, model %s", job.get("job_id"), model)', 'logger.info("inside_dispatch_single", job_id=job.get("job_id"), model=model)'),
            ('logger.warning(\n                "Skipped dispatching job=%s to model=%s: out of capacity.",\n                job_uuid, model\n            )', 'logger.warning("skipped_dispatch_out_of_capacity", job_id=str(job_uuid), model=model)'),
            ('logger.error(\n                "Failed to dispatch job=%s to model=%s: %s",\n                job_uuid, model, str(e)\n            )', 'logger.error("failed_to_dispatch", job_id=str(job_uuid), model=model, error=str(e))'),
            ('logger.debug(\n                "Acquired %d token(s) for %s. Executing...",\n                self._fair.cost_for_model(model), model\n            )', 'logger.debug("acquired_tokens", model=model, cost=self._fair.cost_for_model(model))'),
            ('logger.warning("Guard: result already exists for job=%s model=%s, skipping dispatch", job_uuid, model)', 'logger.warning("guard_result_exists_skipping", job_id=str(job_uuid), model=model)'),
            ('logger.error("Guard check failed for job=%s model=%s: %s", job_uuid, model, e)', 'logger.error("guard_check_failed", job_id=str(job_uuid), model=model, error=str(e))'),
            ('logger.info(\n                "Worker finished job=%s model=%s (active=%d/%d)",\n                job_id_str, model, metrics.active_requests, metrics.concurrency_limit\n            )', 'logger.info("worker_finished", job_id=job_id_str, model=model, active_requests=metrics.active_requests, concurrency_limit=metrics.concurrency_limit)'),
            ('logger.error(\n                "Worker finished job=%s model=%s but returned no response payload.",\n                job_id_str, model\n            )', 'logger.error("worker_finished_no_response", job_id=job_id_str, model=model)'),
            ('logger.error("Invalid job_id=%s, cannot persist result", job_id_str)', 'logger.error("invalid_job_id", job_id=job_id_str)'),
            ('logger.error("Failed to update job status to running: %s", e)', 'logger.error("failed_to_update_job_status", error=str(e))'),
            ('logger.info(\n                "Persisted result for job=%s model=%s (result_id=%s)",\n                job_id_str, model, result_id\n            )', 'logger.info("persisted_result", job_id=job_id_str, model=model, result_id=str(result_id))'),
            ('logger.error("Failed to persist result for job=%s model=%s: %s", job_id_str, model, e)', 'logger.error("failed_to_persist_result", job_id=job_id_str, model=model, error=str(e))'),
            ('logger.warning("Failed to insert latency for job=%s model=%s: %s", job_id_str, model, e)', 'logger.warning("failed_to_insert_latency", job_id=job_id_str, model=model, error=str(e))'),
            ('logger.info(\n                    "LLM Judge scored job=%s model=%s (score_id=%s)",\n                    job_id_str, model, score_id\n                )', 'logger.info("llm_judge_scored", job_id=job_id_str, model=model, score_id=str(score_id))'),
            ('logger.error("Judge scoring failed for job=%s model=%s: %s", job_id_str, model, e)', 'logger.error("judge_scoring_failed", job_id=job_id_str, model=model, error=str(e))'),
            ('logger.info("Persisted score=%s for result=%s", score_id, result_id)', 'logger.info("persisted_score", score_id=str(score_id), result_id=str(result_id))'),
            ('logger.error("Failed to persist score for result=%s: %s", result_id, e)', 'logger.error("failed_to_persist_score", result_id=str(result_id), error=str(e))'),
            ('logger.warning(\n                        "Regression detected for model=%s on job=%s!",\n                        model, job_id_str\n                    )', 'logger.warning("regression_detected", model=model, job_id=job_id_str)'),
            ('logger.error("Regression detection failed for model=%s: %s", model, e)', 'logger.error("regression_detection_failed", model=model, error=str(e))'),
            ('logger.info("Job=%s status -> %s (%d/%d models)", job_uuid, final_status, completed, len(expected_models))', 'logger.info("job_status_updated", job_id=str(job_uuid), status=final_status, completed=completed, expected=len(expected_models))'),
            ('logger.error("Failed to check job completion for job=%s: %s", job_uuid, e)', 'logger.error("failed_to_check_job_completion", job_id=str(job_uuid), error=str(e))'),
            ('logger.warning(\n                "Worker error for job=%s model=%s (attempt %d/%d): %s",\n                job_id_str, model, retry_count, max_retries, str(e)\n            )', 'logger.warning("worker_error", job_id=job_id_str, model=model, retry_count=retry_count, max_retries=max_retries, error=str(e))'),
            ('logger.error(\n                "Job=%s model=%s exhausted retries. Sending to DLQ.",\n                job_id_str, model\n            )', 'logger.error("exhausted_retries_dlq", job_id=job_id_str, model=model)'),
            ('logger.error("Failed to persist DLQ result for job=%s: %s", job_id_str, e)', 'logger.error("failed_to_persist_dlq_result", job_id=job_id_str, error=str(e))')
        ]
        for old, new in replacements:
            content = content.replace(old, new)
            
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)

process("scheduler/dispatcher.py")
