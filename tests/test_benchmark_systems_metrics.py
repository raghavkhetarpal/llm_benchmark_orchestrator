from scripts.benchmark_systems import pct
from scheduler.quota_manager import estimate_token_reservation


def test_pct_uses_linear_interpolation():
    assert pct([0.0, 10.0], 0.95) == 9.5
    assert pct([1.0, 2.0, 3.0, 4.0], 0.50) == 2.5
    assert pct([7.0], 0.95) == 7.0
    assert pct([], 0.95) == 0.0


def test_tpm_reservation_sums_actual_prompt_lengths():
    prompts = [f"e2e-burst-{i}" for i in range(20)]
    reserved = sum(estimate_token_reservation(prompt, 1024) for prompt in prompts)
    assert reserved == 20530
