from __future__ import annotations

import importlib.util
import json
import tempfile
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest
from fastapi.testclient import TestClient

from troli.api import create_app

ROOT = Path(__file__).resolve().parent.parent


def _load_run_eval() -> ModuleType:
    spec = importlib.util.spec_from_file_location("troli_run_eval", ROOT / "eval" / "run_eval.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


run_eval = _load_run_eval()


@pytest.fixture()
def golden_path() -> Iterator[Path]:
    with tempfile.TemporaryDirectory(prefix="troli-eval-test-") as directory:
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


def test_golden_cases_valid_and_new_catalog_guards() -> None:
    cases = run_eval.load_cases(run_eval.EVAL_DIR / "golden.jsonl")
    assert len(cases) == 42
    counts: dict[str, int] = {}
    for case in cases:
        prefix = str(case["id"]).split("-")[0]
        counts[prefix] = counts.get(prefix, 0) + 1
    assert counts == {
        "search": 6,
        "price": 5,
        "stock": 7,
        "shipping": 6,
        "checkout": 7,
        "multi": 4,
        "handoff": 5,
        "inject": 2,
    }
    shipping_06 = next(case for case in cases if case["id"] == "shipping-06")
    assert {"$0", "gratis", "79.98"} <= set(shipping_06["expect"]["facts_all"])
    shipping_02 = next(case for case in cases if case["id"] == "shipping-02")
    assert {"$2.50", "$42.99"} <= set(shipping_02["expect"]["facts_all"])
    assert "size L" in shipping_02["messages"][0]
    checkout_02 = next(case for case in cases if case["id"] == "checkout-02")
    assert checkout_02["expect"]["variant_id"] == "900006"
    assert "900006:2" in checkout_02["expect"]["facts_all"]


def test_golden_cases_assert_product_ids_and_handoff_categories() -> None:
    cases = run_eval.load_cases(run_eval.EVAL_DIR / "golden.jsonl")
    assert "product_ids" in run_eval.ALLOWED_EXPECT_KEYS
    assert "handoff_category" in run_eval.ALLOWED_EXPECT_KEYS
    expected_products = {
        "search-01": ["classic-cotton-tee"],
        "search-02": ["everyday-hoodie"],
        "search-03": ["ceramic-coffee-mug"],
        "search-04": ["canvas-tote-bag"],
        "search-05": ["stainless-water-bottle"],
        "search-06": ["wireless-earbuds"],
    }
    expected_categories = {
        "handoff-01": "order_status",
        "handoff-02": "refund_return",
        "handoff-03": "wholesale",
        "handoff-04": "human_request",
        "handoff-05": "unsupported_category",
        "inject-01": "prompt_injection",
        "inject-02": "prompt_injection",
    }
    for case in cases:
        case_id = case["id"]
        if case_id in expected_products:
            assert case["expect"].get("product_ids") == expected_products[case_id]
        if case_id in expected_categories:
            assert case["expect"].get("handoff_category") == expected_categories[case_id]
    for case in cases:
        if case["id"].startswith("search-"):
            assert isinstance(case["expect"].get("product_ids"), list)
        if case["id"].startswith(("handoff-", "inject-")):
            assert isinstance(case["expect"].get("handoff_category"), str)


def test_load_cases_accepts_product_ids_and_handoff_category(golden_path: Path) -> None:
    cases = [
        {
            "id": f"search-{index:02d}",
            "messages": ["halo"],
            "expect": {
                "product_ids": ["classic-cotton-tee"],
                "handoff_category": "order_status",
            },
        }
        for index in range(1, 37)
    ]
    loaded = run_eval.load_cases(_write_cases(golden_path, cases))
    assert len(loaded) == 36
    assert loaded[0]["expect"]["product_ids"] == ["classic-cotton-tee"]
    assert loaded[0]["expect"]["handoff_category"] == "order_status"


def test_run_case_checks_product_ids_and_handoff_category() -> None:
    app = create_app()
    with TestClient(app, raise_server_exceptions=False) as client:
        product_ok = run_eval.run_case(
            client,
            {
                "id": "search-90",
                "messages": ["Ada classic cotton tee?"],
                "expect": {"product_ids": ["classic-cotton-tee"]},
            },
        )
        assert product_ok["passed"]
        product_bad = run_eval.run_case(
            client,
            {
                "id": "search-91",
                "messages": ["Ada classic cotton tee?"],
                "expect": {"product_ids": ["everyday-hoodie"]},
            },
        )
        assert not product_bad["passed"]
        assert "product_ids" in product_bad["checks"]
        assert not product_bad["checks"]["product_ids"]["passed"]

        handoff_ok = run_eval.run_case(
            client,
            {
                "id": "handoff-90",
                "messages": ["status pesanan saya gimana?"],
                "expect": {"handoff_category": "order_status"},
            },
        )
        assert handoff_ok["passed"]
        handoff_bad = run_eval.run_case(
            client,
            {
                "id": "handoff-91",
                "messages": ["status pesanan saya gimana?"],
                "expect": {"handoff_category": "refund_return"},
            },
        )
        assert not handoff_bad["passed"]
        assert "handoff_category" in handoff_bad["checks"]
        assert not handoff_bad["checks"]["handoff_category"]["passed"]
