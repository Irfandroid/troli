from __future__ import annotations

import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from troli.api import app as module_app
from troli.api import create_app


@pytest.fixture()
def workdir() -> Iterator[Path]:
    path = Path(tempfile.mkdtemp(prefix="troli-test-"))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


@pytest.fixture()
def client(workdir: Path) -> TestClient:
    return TestClient(create_app(static_dir=workdir))


def test_health(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "planner": "rules",
        "shop_domain": "troli-demo.myshopify.com",
    }


def test_health_uses_env_shop_domain(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TROLI_SHOP_DOMAIN", "env-demo.myshopify.com")
    custom = TestClient(create_app(static_dir=workdir))
    assert custom.get("/api/health").json()["shop_domain"] == "env-demo.myshopify.com"


def test_chat_response_shape_and_auto_session(client: TestClient) -> None:
    response = client.post("/api/chat", json={"message": "halo"})
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {
        "session_id",
        "reply",
        "status",
        "intent",
        "products",
        "checkout_url",
        "handoff_id",
        "trace_id",
        "meta",
    }
    assert payload["session_id"].startswith("ses-")
    assert payload["intent"] == "greeting"
    assert payload["status"] == "answered"
    assert "Demo Store" in payload["reply"]
    assert payload["products"] == []
    assert payload["checkout_url"] is None
    assert payload["handoff_id"] is None
    assert payload["trace_id"].startswith("trc-")
    assert set(payload["meta"]) == {"tool_calls", "latency_ms"}
    assert isinstance(payload["meta"]["tool_calls"], list)
    assert isinstance(payload["meta"]["latency_ms"], float)


def test_chat_keeps_given_session_and_context(client: TestClient) -> None:
    first = client.post(
        "/api/chat", json={"session_id": "api-ctx", "message": "cari Everyday Hoodie"}
    ).json()
    assert first["session_id"] == "api-ctx"
    assert first["intent"] == "search"
    assert first["products"][0]["id"] == "everyday-hoodie"

    second = client.post(
        "/api/chat", json={"session_id": "api-ctx", "message": "harganya berapa?"}
    ).json()
    assert second["intent"] == "price"
    assert second["status"] == "answered"
    assert "$39.99" in second["reply"]
    assert second["meta"]["tool_calls"] == ["get_product"]


def test_chat_product_card_shape(client: TestClient) -> None:
    payload = client.post("/api/chat", json={"message": "kaos basic"}).json()
    assert payload["intent"] == "search"
    card = payload["products"][0]
    assert set(card) == {
        "id",
        "title",
        "description",
        "vendor",
        "product_type",
        "tags",
        "price_cents",
        "variants",
    }
    assert card["id"] == "classic-cotton-tee"
    assert card["title"] == "Classic Cotton Tee"
    assert card["price_cents"] == 1999
    assert card["vendor"] == "Demo Apparel"
    assert card["product_type"] == "Apparel"
    assert isinstance(card["variants"], list) and len(card["variants"]) == 3
    assert set(card["variants"][0]) == {
        "id",
        "sku",
        "option_name",
        "option_value",
        "price_cents",
        "compare_at_price_cents",
        "stock",
    }
    assert card["variants"][0]["id"] == "900001"
    assert card["variants"][0]["option_value"] == "S"
    assert card["variants"][0]["price_cents"] == 1999
    assert card["variants"][0]["compare_at_price_cents"] == 2999


def test_chat_checkout_variant_grounded(client: TestClient) -> None:
    payload = client.post(
        "/api/chat",
        json={"message": "checkout Classic Cotton Tee ukuran M"},
    ).json()
    assert payload["intent"] == "checkout"
    assert payload["status"] == "answered"
    assert payload["checkout_url"] == "https://troli-demo.myshopify.com/cart/900002:1"
    assert payload["checkout_url"] in payload["reply"]
    assert "$19.99" in payload["reply"]
    assert "create_checkout_link" in payload["meta"]["tool_calls"]
    assert payload["products"][0]["id"] == "classic-cotton-tee"


def test_chat_checkout_single_variant_without_size(client: TestClient) -> None:
    payload = client.post(
        "/api/chat",
        json={"message": "checkout Ceramic Coffee Mug"},
    ).json()
    assert payload["intent"] == "checkout"
    assert payload["status"] == "answered"
    assert payload["checkout_url"] == "https://troli-demo.myshopify.com/cart/900007:1"
    assert "$12.50" in payload["reply"]
    assert "Default" in payload["reply"]


def test_chat_city_field_is_used_for_shipping(client: TestClient) -> None:
    payload = client.post(
        "/api/chat",
        json={"session_id": "ship", "message": "ongkir Classic Cotton Tee", "city": "Bandung"},
    ).json()
    assert payload["intent"] == "shipping"
    assert payload["status"] == "answered"
    assert "Bandung" in payload["reply"]
    assert "$2.50" in payload["reply"]


def test_chat_handoff_is_listed_in_handoffs(client: TestClient) -> None:
    payload = client.post(
        "/api/chat", json={"session_id": "hoff", "message": "mau refund barang rusak"}
    ).json()
    assert payload["intent"] == "handoff"
    assert payload["status"] == "handoff"
    assert payload["handoff_id"] == "PND-0001"
    assert payload["checkout_url"] is None
    assert payload["products"] == []
    assert payload["handoff_id"] in payload["reply"]

    listed = client.get("/api/handoffs")
    assert listed.status_code == 200
    tickets = listed.json()
    assert isinstance(tickets, list) and len(tickets) == 1
    ticket = tickets[0]
    assert set(ticket) == {
        "id",
        "session_id",
        "category",
        "reason",
        "message",
        "created_at",
        "status",
    }
    assert ticket["id"] == "PND-0001"
    assert ticket["session_id"] == "hoff"
    assert ticket["category"] == "refund_return"
    assert ticket["status"] == "open"


def test_handoffs_starts_empty_and_increments(client: TestClient) -> None:
    assert client.get("/api/handoffs").json() == []
    first = client.post("/api/chat", json={"message": "status pesanan saya"}).json()
    second = client.post("/api/chat", json={"message": "bisa bicara dengan manusia?"}).json()
    assert first["handoff_id"] == "PND-0001"
    assert second["handoff_id"] == "PND-0002"
    listed = client.get("/api/handoffs").json()
    assert [ticket["id"] for ticket in listed] == ["PND-0001", "PND-0002"]
    assert [ticket["category"] for ticket in listed] == ["order_status", "human_request"]


def test_metrics_initially_zero(client: TestClient) -> None:
    payload = client.get("/api/metrics").json()
    assert payload == {
        "sessions": 0,
        "questions": 0,
        "product_matches": 0,
        "checkout_links": 0,
        "handoffs": 0,
        "checkout_link_rate": 0.0,
        "handoff_rate": 0.0,
    }


def test_metrics_after_chat_flows(client: TestClient) -> None:
    client.post("/api/chat", json={"session_id": "m1", "message": "Classic Cotton Tee"})
    client.post("/api/chat", json={"session_id": "m1", "message": "checkout Classic Cotton Tee M"})
    client.post("/api/chat", json={"session_id": "m2", "message": "status pesanan saya"})
    payload = client.get("/api/metrics").json()
    assert payload == {
        "sessions": 2,
        "questions": 3,
        "product_matches": 2,
        "checkout_links": 1,
        "handoffs": 1,
        "checkout_link_rate": 0.3333,
        "handoff_rate": 0.3333,
    }


def test_chat_rejects_missing_message(client: TestClient) -> None:
    assert client.post("/api/chat", json={}).status_code == 422
    assert client.post("/api/chat", json={"message": 123}).status_code == 422


def test_chat_rejects_overlong_fields(client: TestClient) -> None:
    assert client.post("/api/chat", json={"message": "x" * 4001}).status_code == 422
    assert (
        client.post("/api/chat", json={"message": "hi", "session_id": "s" * 129}).status_code
        == 422
    )
    assert (
        client.post("/api/chat", json={"message": "hi", "city": "c" * 101}).status_code
        == 422
    )
    assert (
        client.post(
            "/api/chat",
            json={"message": "x" * 4000, "session_id": "s" * 128, "city": "c" * 100},
        ).status_code
        == 200
    )


def test_chat_message_city_overrides_city_field(client: TestClient) -> None:
    payload = client.post(
        "/api/chat",
        json={
            "session_id": "city-prec",
            "message": "Ongkir Classic Cotton Tee ke Jakarta berapa?",
            "city": "Bandung",
        },
    ).json()
    assert payload["intent"] == "shipping"
    assert payload["status"] == "answered"
    assert "Jakarta" in payload["reply"]
    assert "$1.50" in payload["reply"]
    assert "Bandung" not in payload["reply"]


def test_root_returns_json_hint_when_index_missing(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    payload = response.json()
    assert payload["name"] == "Troli"
    assert payload["health"] == "/api/health"
    assert payload["chat"] == "/api/chat"
    assert payload["docs"] == "/docs"


def test_root_and_static_serve_index_when_present(workdir: Path) -> None:
    static_dir = workdir / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text(
        "<!doctype html><html><body><h1>Troli Test Storefront</h1></body></html>",
        encoding="utf-8",
    )
    (static_dir / "app.js").write_text("console.log('troli-static');\n", encoding="utf-8")
    client = TestClient(create_app(static_dir=static_dir))

    root = client.get("/")
    assert root.status_code == 200
    assert root.headers["content-type"].startswith("text/html")
    assert "Troli Test Storefront" in root.text

    js = client.get("/static/app.js")
    assert js.status_code == 200
    assert "troli-static" in js.text


def test_missing_static_directory_is_tolerated(workdir: Path) -> None:
    missing = workdir / "no-static-here"
    client = TestClient(create_app(static_dir=missing))
    root = client.get("/")
    assert root.status_code == 200
    assert root.headers["content-type"].startswith("application/json")
    assert client.get("/static/app.js").status_code == 404


def test_module_level_app_is_importable_and_serves_health() -> None:
    assert isinstance(module_app, FastAPI)
    client = TestClient(module_app)
    assert client.get("/api/health").json()["status"] == "ok"
    root = client.get("/")
    assert root.status_code == 200
    assert root.headers["content-type"].split(";")[0] in {"application/json", "text/html"}


def test_fresh_apps_do_not_share_state(workdir: Path) -> None:
    first = TestClient(create_app(static_dir=workdir))
    second = TestClient(create_app(static_dir=workdir))
    first.post("/api/chat", json={"message": "mau refund"})
    assert len(first.get("/api/handoffs").json()) == 1
    assert second.get("/api/handoffs").json() == []
    assert second.get("/api/metrics").json()["questions"] == 0
