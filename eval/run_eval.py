"""Offline golden-set evaluation for Pandu.

Replays eval/golden.jsonl against a fresh FastAPI app via TestClient and writes
eval/report.json plus eval/report.md. Exit code is non-zero only with --check
when a required metric falls below --min (default 100.0).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

EVAL_DIR = Path(__file__).resolve().parent
ROOT = EVAL_DIR.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
from pandu.api import create_app

REQUIRED_METRICS = (
    "intent_accuracy",
    "status_accuracy",
    "tool_accuracy",
    "facts_accuracy",
    "checkout_accuracy",
    "handoff_accuracy",
    "overall_pass_rate",
)

ALLOWED_EXPECT_KEYS = {
    "intent",
    "status",
    "tool",
    "facts_all",
    "checkout",
    "variant_id",
    "handoff",
    "product_ids",
    "handoff_category",
}
CASE_COUNT_MIN = 36
CASE_COUNT_MAX = 45


def load_cases(path: Path) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    with path.open(encoding="utf-8") as fh:
        for lineno, raw in enumerate(fh, 1):
            line = raw.strip()
            if not line:
                continue
            try:
                case = json.loads(line)
            except json.JSONDecodeError as exc:
                raise SystemExit(
                    f"{path.name} line {lineno}: invalid JSON: {exc}"
                ) from exc
            if not isinstance(case, dict) or "id" not in case or "messages" not in case:
                raise SystemExit(f"{path.name} line {lineno}: missing id or messages")
            case_id = case.get("id")
            if not isinstance(case_id, str) or not case_id.strip():
                raise SystemExit(
                    f"{path.name} line {lineno}: id must be a non-empty string"
                )
            if case_id in seen_ids:
                raise SystemExit(
                    f"{path.name} line {lineno}: duplicate case id: {case_id}"
                )
            seen_ids.add(case_id)
            if not isinstance(case["messages"], list) or not case["messages"]:
                raise SystemExit(
                    f"{path.name} line {lineno} ({case_id}): messages must be a non-empty list"
                )
            expect = case.get("expect")
            if not isinstance(expect, dict) or not expect:
                raise SystemExit(
                    f"{path.name} line {lineno} ({case_id}): expect must be a non-empty object"
                )
            unknown_keys = sorted(set(expect) - ALLOWED_EXPECT_KEYS)
            if unknown_keys:
                raise SystemExit(
                    f"{path.name} line {lineno} ({case_id}): unknown expect keys: "
                    + ", ".join(unknown_keys)
                )
            cases.append(case)
    if not CASE_COUNT_MIN <= len(cases) <= CASE_COUNT_MAX:
        raise SystemExit(
            f"{path.name}: expected {CASE_COUNT_MIN}-{CASE_COUNT_MAX} cases, found {len(cases)}"
        )
    return cases


def normalize(text: Any) -> str:
    return " ".join(str(text or "").split()).casefold()


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = (len(ordered) - 1) * fraction
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


def unpack_message(raw: Any) -> tuple[str, str | None]:
    """Return (message_text, per_message_city_override)."""
    if isinstance(raw, dict):
        text = raw.get("message")
        city = raw.get("city")
        return ("" if text is None else str(text)), city
    return ("" if raw is None else str(raw)), None


def run_case(client: TestClient, case: dict[str, Any]) -> dict[str, Any]:
    case_id = str(case.get("id", "unknown"))
    expect = case.get("expect") if isinstance(case.get("expect"), dict) else {}
    session_id = f"eval-{case_id}"
    default_city = case.get("city")

    latencies: list[float] = []
    final: dict[str, Any] | None = None
    error: str | None = None

    for raw_msg in case.get("messages", []):
        text, msg_city = unpack_message(raw_msg)
        city = msg_city if msg_city is not None else default_city
        payload: dict[str, Any] = {"session_id": session_id, "message": text}
        if city is not None:
            payload["city"] = city

        started = time.perf_counter()
        try:
            response = client.post("/api/chat", json=payload)
        except Exception as exc:  # noqa: BLE001 - one bad case must not kill the run
            latencies.append((time.perf_counter() - started) * 1000.0)
            error = f"request error: {type(exc).__name__}: {exc}"
            break
        latencies.append((time.perf_counter() - started) * 1000.0)

        if response.status_code != 200:
            error = f"HTTP {response.status_code}: {response.text[:200]}"
            break
        try:
            body = response.json()
        except Exception as exc:  # noqa: BLE001
            error = f"invalid JSON response: {exc}"
            break
        if not isinstance(body, dict):
            error = "response body is not a JSON object"
            break
        final = body

    if error is None and final is None:
        error = "no response received (empty messages?)"

    reply = final.get("reply", "") if final else ""
    checkout_url = final.get("checkout_url") if final else None
    handoff_id = final.get("handoff_id") if final else None
    meta = final.get("meta") if final and isinstance(final.get("meta"), dict) else {}
    tool_calls = meta.get("tool_calls", []) if meta else []
    if not isinstance(tool_calls, list):
        tool_calls = []

    checks: dict[str, dict[str, Any]] = {}

    def record(name: str, problems: list[str]) -> None:
        checks[name] = {"passed": not problems, "detail": "; ".join(problems) or "ok"}

    base_error = (
        error if error is not None else (None if final is not None else "no response")
    )

    def base_problems() -> list[str]:
        return [base_error] if base_error else []

    if "intent" in expect:
        problems = base_problems()
        if not problems and final.get("intent") != expect["intent"]:
            problems.append(
                f"intent expected {expect['intent']!r}, got {final.get('intent')!r}"
            )
        record("intent", problems)

    if "status" in expect:
        problems = base_problems()
        if not problems and final.get("status") != expect["status"]:
            problems.append(
                f"status expected {expect['status']!r}, got {final.get('status')!r}"
            )
        record("status", problems)

    expected_tool = expect.get("tool")
    if expected_tool:
        problems = base_problems()
        if not problems and expected_tool not in tool_calls:
            problems.append(f"tool {expected_tool!r} not in tool_calls {tool_calls!r}")
        record("tool", problems)

    facts = expect.get("facts_all") or []
    if isinstance(facts, list) and facts:
        problems = base_problems()
        if not problems:
            haystack = normalize(reply)
            missing = [str(fact) for fact in facts if normalize(fact) not in haystack]
            if missing:
                problems.append(f"missing facts {missing!r} in reply")
        record("facts", problems)

    checkout_expected = expect.get("checkout")
    variant_expected = expect.get("variant_id")
    if checkout_expected is not None or variant_expected is not None:
        problems = base_problems()
        if not problems:
            url = "" if checkout_url is None else str(checkout_url)
            has_url = bool(url.strip())
            if checkout_expected is not None and has_url != bool(checkout_expected):
                problems.append(
                    f"checkout_url present={has_url}, expected {bool(checkout_expected)}"
                )
            if variant_expected is not None and str(variant_expected) not in url:
                problems.append(
                    f"variant_id {variant_expected!r} not in checkout_url {url!r}"
                )
        record("checkout", problems)

    if "handoff" in expect:
        problems = base_problems()
        if not problems:
            has_handoff = bool(handoff_id)
            expected_handoff = bool(expect["handoff"])
            if has_handoff != expected_handoff:
                problems.append(
                    f"handoff_id present={has_handoff}, expected {expected_handoff}"
                )
        record("handoff", problems)

    if "product_ids" in expect:
        problems = base_problems()
        if not problems:
            raw_products = final.get("products") if final else None
            got_ids = (
                [str(item.get("id")) for item in raw_products if isinstance(item, dict)]
                if isinstance(raw_products, list)
                else []
            )
            expected_ids = [str(value) for value in expect["product_ids"]]
            if got_ids != expected_ids:
                problems.append(f"product_ids expected {expected_ids!r}, got {got_ids!r}")
        record("product_ids", problems)

    if "handoff_category" in expect:
        problems = base_problems()
        if not problems:
            try:
                handoff_resp = client.get("/api/handoffs")
                tickets = handoff_resp.json() if handoff_resp.status_code == 200 else None
            except Exception as exc:  # noqa: BLE001
                tickets = None
                problems.append(f"handoffs request error: {type(exc).__name__}: {exc}")
            if not problems:
                if not isinstance(tickets, list):
                    problems.append(
                        f"handoffs response invalid (HTTP {handoff_resp.status_code})"
                    )
                else:
                    session_tickets = [
                        ticket
                        for ticket in tickets
                        if isinstance(ticket, dict) and ticket.get("session_id") == session_id
                    ]
                    newest = session_tickets[-1] if session_tickets else None
                    expected_category = str(expect["handoff_category"])
                    if newest is None:
                        problems.append(
                            f"no handoff ticket for session {session_id!r}, expected category "
                            f"{expected_category!r}"
                        )
                    elif newest.get("category") != expected_category:
                        problems.append(
                            f"handoff category expected {expected_category!r}, "
                            f"got {newest.get('category')!r}"
                        )
        record("handoff_category", problems)

    passed = all(check["passed"] for check in checks.values())
    reason = None
    if not passed:
        parts = [
            f"{name}: {check['detail']}"
            for name, check in checks.items()
            if not check["passed"]
        ]
        reason = "; ".join(parts)

    return {
        "id": case_id,
        "category": case_id.split("-")[0] or "other",
        "passed": passed,
        "checks": checks,
        "reason": reason,
        "turn_latencies_ms": [round(value, 3) for value in latencies],
    }


def compute_metrics(results: list[dict[str, Any]]) -> dict[str, Any]:
    def accuracy(check_name: str) -> float:
        applicable = [
            r["checks"][check_name] for r in results if check_name in r["checks"]
        ]
        if not applicable:
            return 0.0
        return round(
            100.0 * sum(1 for c in applicable if c["passed"]) / len(applicable), 2
        )

    total = len(results)
    passed_cases = sum(1 for r in results if r["passed"])
    latencies = [value for r in results for value in r["turn_latencies_ms"]]
    return {
        "total": total,
        "cases_passed": passed_cases,
        "intent_accuracy": accuracy("intent"),
        "status_accuracy": accuracy("status"),
        "tool_accuracy": accuracy("tool"),
        "facts_accuracy": accuracy("facts"),
        "checkout_accuracy": accuracy("checkout"),
        "handoff_accuracy": accuracy("handoff"),
        "overall_pass_rate": round(100.0 * passed_cases / total, 2) if total else 0.0,
        "latency_p50_ms": round(percentile(latencies, 0.50), 3),
        "latency_p95_ms": round(percentile(latencies, 0.95), 3),
        "latency_sample_count": len(latencies),
    }


def summarize_categories(results: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    categories: dict[str, dict[str, int]] = {}
    for result in results:
        bucket = categories.setdefault(result["category"], {"total": 0, "passed": 0})
        bucket["total"] += 1
        if result["passed"]:
            bucket["passed"] += 1
    return categories


def md_escape(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def render_markdown(report: dict[str, Any]) -> str:
    metrics = report["metrics"]
    threshold = report["threshold"]
    gate_failed = [name for name in REQUIRED_METRICS if metrics[name] < threshold]
    lines = [
        "# Pandu offline eval report",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Golden cases: {metrics['total']} (passed {metrics['cases_passed']})",
        f"- Required metric threshold: {threshold:.2f}%",
        f"- Gate result: {'FAIL' if gate_failed else 'PASS'}",
        (
            f"- Latency: p50 {metrics['latency_p50_ms']:.2f} ms, p95 {metrics['latency_p95_ms']:.2f} ms "
            f"({metrics['latency_sample_count']} /api/chat requests, in-process TestClient)"
        ),
        "",
        "## Metrics",
        "",
        "| Metric | Score | Threshold |",
        "|---|---:|---:|",
    ]
    for name in REQUIRED_METRICS:
        lines.append(f"| {name} | {metrics[name]:.2f}% | {threshold:.2f}% |")
    lines.extend(
        [
            f"| latency_p50_ms | {metrics['latency_p50_ms']:.2f} | n/a |",
            f"| latency_p95_ms | {metrics['latency_p95_ms']:.2f} | n/a |",
            "",
            "## Categories",
            "",
            "| Category | Cases | Passed |",
            "|---|---:|---:|",
        ]
    )
    for name, counts in sorted(report["category_counts"].items()):
        lines.append(f"| {name} | {counts['total']} | {counts['passed']} |")

    failures = [result for result in report["results"] if not result["passed"]]
    lines.extend(["", "## Failures", ""])
    if failures:
        lines.extend(["| Case | Reason |", "|---|---|"])
        for result in failures:
            lines.append(
                f"| {md_escape(result['id'])} | {md_escape(result['reason'] or '')} |"
            )
    else:
        lines.append("None.")

    lines.extend(
        ["", "## All cases", "", "| Case | Result | Failed checks |", "|---|---|---|"]
    )
    for result in report["results"]:
        failed = [
            name for name, check in result["checks"].items() if not check["passed"]
        ]
        lines.append(
            f"| {md_escape(result['id'])} | {'PASS' if result['passed'] else 'FAIL'} | "
            f"{md_escape(', '.join(failed)) or '-'} |"
        )
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Pandu offline golden evaluation")
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit 1 when any required metric is below --min",
    )
    parser.add_argument(
        "--min",
        dest="min_score",
        type=float,
        default=100.0,
        metavar="PCT",
        help="minimum required metric percentage for --check (default: 100)",
    )
    args = parser.parse_args(argv)

    cases = load_cases(EVAL_DIR / "golden.jsonl")
    app = create_app()
    with TestClient(app, raise_server_exceptions=False) as client:
        results = [run_case(client, case) for case in cases]

    metrics = compute_metrics(results)
    category_counts = summarize_categories(results)
    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "threshold": args.min_score,
        "required_metrics": list(REQUIRED_METRICS),
        "metrics": metrics,
        "category_counts": category_counts,
        "results": results,
    }

    report_json = EVAL_DIR / "report.json"
    report_md = EVAL_DIR / "report.md"
    report_json.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    report_md.write_text(render_markdown(report), encoding="utf-8")

    print(
        f"Pandu eval: {metrics['cases_passed']}/{metrics['total']} cases passed "
        f"(overall_pass_rate={metrics['overall_pass_rate']:.2f}%)"
    )
    print(
        " ".join(
            [
                f"intent={metrics['intent_accuracy']:.2f}%",
                f"status={metrics['status_accuracy']:.2f}%",
                f"tool={metrics['tool_accuracy']:.2f}%",
                f"facts={metrics['facts_accuracy']:.2f}%",
                f"checkout={metrics['checkout_accuracy']:.2f}%",
                f"handoff={metrics['handoff_accuracy']:.2f}%",
            ]
        )
    )
    print(
        f"latency: p50={metrics['latency_p50_ms']:.3f}ms p95={metrics['latency_p95_ms']:.3f}ms "
        f"over {metrics['latency_sample_count']} requests"
    )
    failures = [result for result in results if not result["passed"]]
    for result in failures:
        print(f"FAIL {result['id']}: {result['reason']}")
    print(f"wrote {report_json} and {report_md}")

    below = [name for name in REQUIRED_METRICS if metrics[name] < args.min_score]
    if args.check:
        if below:
            print(
                f"CHECK FAIL: below {args.min_score:.2f}%: "
                + ", ".join(f"{name}={metrics[name]:.2f}%" for name in below)
            )
            return 1
        print(f"CHECK PASS: all required metrics >= {args.min_score:.2f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
