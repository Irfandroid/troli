from __future__ import annotations

import importlib.util
import json
import tempfile
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load_run_eval() -> ModuleType:
    spec = importlib.util.spec_from_file_location("pandu_run_eval", ROOT / "eval" / "run_eval.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


run_eval = _load_run_eval()


@pytest.fixture()
def golden_path() -> Iterator[Path]:
    with tempfile.TemporaryDirectory(prefix="pandu-eval-test-") as directory:
        yield Path(directory) / "golden.jsonl"


def _write_cases(path: Path, cases: list[dict[str, object]]) -> Path:
    path.write_text(
        "".join(json.dumps(case) + "\n" for case in cases),
        encoding="utf-8",
    )
    return path


def test_load_cases_rejects_unknown_expect_key(golden_path: Path) -> None:
    path = _write_cases(
        golden_path,
        [{"id": "case-01", "messages": ["halo"], "expect": {"intent": "greeting", "bogus": True}}],
    )
    with pytest.raises(SystemExit, match="unknown expect keys: bogus"):
        run_eval.load_cases(path)


def test_load_cases_rejects_empty_expect(golden_path: Path) -> None:
    path = _write_cases(
        golden_path,
        [{"id": "case-01", "messages": ["halo"], "expect": {}}],
    )
    with pytest.raises(SystemExit, match="expect must be a non-empty object"):
        run_eval.load_cases(path)


def test_load_cases_rejects_duplicate_ids(golden_path: Path) -> None:
    case = {"id": "dup-01", "messages": ["halo"], "expect": {"intent": "greeting"}}
    path = _write_cases(golden_path, [case, case])
    with pytest.raises(SystemExit, match="duplicate case id: dup-01"):
        run_eval.load_cases(path)


def test_load_cases_enforces_case_count_range(golden_path: Path) -> None:
    path = _write_cases(
        golden_path,
        [{"id": "short-01", "messages": ["halo"], "expect": {"intent": "greeting"}}],
    )
    with pytest.raises(SystemExit, match="expected 36-45 cases, found 1"):
        run_eval.load_cases(path)


def test_empty_denominator_metric_is_zero_and_fails_gate() -> None:
    results = [
        {
            "passed": True,
            "checks": {"intent": {"passed": True}},
            "turn_latencies_ms": [1.0],
        }
    ]
    metrics = run_eval.compute_metrics(results)
    assert metrics["intent_accuracy"] == 100.0
    for name in (
        "status_accuracy",
        "tool_accuracy",
        "facts_accuracy",
        "checkout_accuracy",
        "handoff_accuracy",
    ):
        assert metrics[name] == 0.0
    below = [name for name in run_eval.REQUIRED_METRICS if metrics[name] < 100.0]
    assert set(below) == {
        "status_accuracy",
        "tool_accuracy",
        "facts_accuracy",
        "checkout_accuracy",
        "handoff_accuracy",
    }

    empty = run_eval.compute_metrics([])
    assert empty["overall_pass_rate"] == 0.0


def test_golden_cases_valid_and_shipping_free_facts_strengthened() -> None:
    cases = run_eval.load_cases(run_eval.EVAL_DIR / "golden.jsonl")
    assert 36 <= len(cases) <= 45
    shipping_03 = next(case for case in cases if case["id"] == "shipping-03")
    assert {"Rp0", "gratis"} <= set(shipping_03["expect"]["facts_all"])
