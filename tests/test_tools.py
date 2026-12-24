from __future__ import annotations

import pytest

from pandu.models import ToolResult
from pandu.store import CatalogStore, HandoffStore
from pandu.tools import ToolBox


@pytest.fixture()
def env() -> tuple[ToolBox, CatalogStore, HandoffStore]:
    catalog = CatalogStore.load()
    handoffs = HandoffStore()
    return ToolBox(catalog, handoffs), catalog, handoffs


def test_search_products_returns_cards(env: tuple[ToolBox, CatalogStore, HandoffStore]) -> None:
    tools, _, _ = env
    result = tools.search_products("kaos basic")
    assert result.ok is True
    assert result.error is None
    assert result.data is not None
    assert result.data["count"] == 1
    card = result.data["products"][0]
    assert card["id"] == "kaos-basic-putih"
    assert card["title"] == "Kaos Basic Cotton Combed 30s"
    assert card["price_idr"] == 129000
    assert {variant["id"] for variant in card["variants"]} == {
        "100101",
        "100102",
        "100103",
        "100104",
        "100105",
    }


def test_search_products_handles_multiple_empty_and_limit(env: tuple[ToolBox, CatalogStore, HandoffStore]) -> None:
    tools, _, _ = env
    multiple = tools.search_products("atasan")
    assert multiple.ok is True and multiple.data is not None
    assert multiple.data["count"] == 2
    unknown = tools.search_products("sepatu")
    assert unknown.ok is True and unknown.data is not None
    assert unknown.data["products"] == []
    assert unknown.data["count"] == 0
    empty = tools.search_products("")
    assert empty.ok is True and empty.data is not None and empty.data["products"] == []
    limited = tools.search_products("atasan", limit=1)
    assert limited.ok is True and limited.data is not None and limited.data["count"] == 1


def test_get_product_found_and_errors(env: tuple[ToolBox, CatalogStore, HandoffStore]) -> None:
    tools, _, _ = env
    ok = tools.get_product("tote-canvas-aksen")
    assert ok.ok is True and ok.data is not None
    assert ok.data["product"]["price_idr"] == 89000
    missing = tools.get_product("produk-tidak-ada")
    assert missing.ok is False
    assert missing.data is None
    assert missing.error is not None
    assert missing.error.code == "product_not_found"


def test_check_stock_all_variants_and_exact_filters(env: tuple[ToolBox, CatalogStore, HandoffStore]) -> None:
    tools, _, _ = env
    everything = tools.check_stock("kaos-basic-putih")
    assert everything.ok is True and everything.data is not None
    assert everything.data["matched"] is True
    assert len(everything.data["variants"]) == 5
    assert len(everything.data["in_stock_variants"]) == 4

    size_only = tools.check_stock("kaos-basic-putih", size="m")
    assert size_only.ok is True and size_only.data is not None
    assert [variant["id"] for variant in size_only.data["variants"]] == ["100102", "100104"]

    exact = tools.check_stock("kaos-basic-putih", size="M", color="hitam")
    assert exact.ok is True and exact.data is not None
    assert exact.data["matched"] is True
    assert [variant["id"] for variant in exact.data["variants"]] == ["100104"]
    assert exact.data["variants"][0]["stock"] == 4

    zero_stock = tools.check_stock("kaos-basic-putih", size="L", color="Putih")
    assert zero_stock.ok is True and zero_stock.data is not None
    assert zero_stock.data["matched"] is True
    assert zero_stock.data["variants"][0]["stock"] == 0


def test_check_stock_unmatched_filter_and_missing_product(env: tuple[ToolBox, CatalogStore, HandoffStore]) -> None:
    tools, _, _ = env
    unmatched = tools.check_stock("kaos-basic-putih", size="XL")
    assert unmatched.ok is True and unmatched.data is not None
    assert unmatched.data["matched"] is False
    assert unmatched.data["variants"] == []

    bad_color = tools.check_stock("linen-shirt-sage", color="pink")
    assert bad_color.ok is True and bad_color.data is not None
    assert bad_color.data["matched"] is False

    missing = tools.check_stock("tidak-ada")
    assert missing.ok is False and missing.error is not None
    assert missing.error.code == "product_not_found"


@pytest.mark.parametrize(
    ("city", "cost"),
    [
        ("Jakarta", 12000),
        ("Tangerang", 18000),
        ("Depok", 18000),
        ("Bekasi", 18000),
        ("Bogor", 18000),
        ("Bandung", 22000),
        ("Semarang", 22000),
        ("Yogyakarta", 22000),
        ("Surabaya", 22000),
        ("Malang", 22000),
        ("Medan", 32000),
        ("Makassar", 32000),
        ("Denpasar", 32000),
        ("Palembang", 32000),
    ],
)
def test_shipping_quote_zones(env: tuple[ToolBox, CatalogStore, HandoffStore], city: str, cost: int) -> None:
    tools, _, _ = env
    result = tools.shipping_quote(city, subtotal_idr=100_000)
    assert result.ok is True and result.data is not None
    assert result.data["city"] == city
    assert result.data["carrier"] == "JNE REG"
    assert result.data["cost_idr"] == cost
    assert result.data["free_shipping"] is False
    assert isinstance(result.data["eta_days"], int) and result.data["eta_days"] > 0


@pytest.mark.parametrize(
    ("raw_city", "expected_city", "cost"),
    [
        ("jakarta selatan", "Jakarta", 12000),
        ("Jogja", "Yogyakarta", 22000),
        ("kabupaten bandung", "Bandung", 22000),
        ("Tangsel", "Tangerang", 18000),
        ("Bali", "Denpasar", 32000),
    ],
)
def test_shipping_quote_city_aliases(
    env: tuple[ToolBox, CatalogStore, HandoffStore], raw_city: str, expected_city: str, cost: int
) -> None:
    tools, _, _ = env
    result = tools.shipping_quote(raw_city, subtotal_idr=0)
    assert result.ok is True and result.data is not None
    assert result.data["city"] == expected_city
    assert result.data["cost_idr"] == cost


def test_shipping_quote_free_threshold(env: tuple[ToolBox, CatalogStore, HandoffStore]) -> None:
    tools, _, _ = env
    below = tools.shipping_quote("Jakarta", subtotal_idr=299_999)
    assert below.ok is True and below.data is not None
    assert below.data["cost_idr"] == 12000 and below.data["free_shipping"] is False

    at_threshold = tools.shipping_quote("Jakarta", subtotal_idr=300_000)
    assert at_threshold.ok is True and at_threshold.data is not None
    assert at_threshold.data["cost_idr"] == 0
    assert at_threshold.data["free_shipping"] is True
    assert at_threshold.data["base_cost_idr"] == 12000

    above_outer = tools.shipping_quote("Medan", subtotal_idr=399_000)
    assert above_outer.ok is True and above_outer.data is not None
    assert above_outer.data["cost_idr"] == 0 and above_outer.data["free_shipping"] is True
    assert above_outer.data["base_cost_idr"] == 32000


@pytest.mark.parametrize("city", ["Manado", "Papua", "", "   "])
def test_shipping_quote_unknown_city_is_tool_error(
    env: tuple[ToolBox, CatalogStore, HandoffStore], city: str
) -> None:
    tools, _, _ = env
    result = tools.shipping_quote(city, subtotal_idr=500_000)
    assert result.ok is False
    assert result.data is None
    assert result.error is not None
    assert result.error.code == "city_not_supported"
    assert "Jakarta" in result.error.message


def test_create_checkout_link_success_shape(env: tuple[ToolBox, CatalogStore, HandoffStore]) -> None:
    tools, _, _ = env
    result = tools.create_checkout_link("100101", qty=3)
    assert result.ok is True and result.data is not None
    data = result.data
    assert data["checkout_url"] == "https://aksen-demo.myshopify.com/cart/100101:3"
    assert data["variant_id"] == "100101"
    assert data["qty"] == 3
    assert data["product_id"] == "kaos-basic-putih"
    assert data["unit_price_idr"] == 129000
    assert data["subtotal_idr"] == 387000
    assert data["shop_domain"] == "aksen-demo.myshopify.com"


@pytest.mark.parametrize("qty", [0, 6, -1, 2.5, True])
def test_create_checkout_link_invalid_quantity(env: tuple[ToolBox, CatalogStore, HandoffStore], qty: object) -> None:
    tools, _, _ = env
    result = tools.create_checkout_link("100101", qty=qty)  # type: ignore[arg-type]
    assert result.ok is False and result.data is None
    assert result.error is not None
    assert result.error.code == "invalid_quantity"


def test_create_checkout_link_unknown_variant(env: tuple[ToolBox, CatalogStore, HandoffStore]) -> None:
    tools, _, _ = env
    result = tools.create_checkout_link("999999", qty=1)
    assert result.ok is False and result.data is None
    assert result.error is not None
    assert result.error.code == "variant_not_found"


@pytest.mark.parametrize(("variant_id", "qty"), [("100103", 1), ("100105", 2), ("100502", 1), ("100304", 2)])
def test_create_checkout_link_insufficient_stock(
    env: tuple[ToolBox, CatalogStore, HandoffStore], variant_id: str, qty: int
) -> None:
    tools, _, _ = env
    result = tools.create_checkout_link(variant_id, qty=qty)
    assert result.ok is False
    assert result.data is None
    assert result.error is not None
    assert result.error.code == "insufficient_stock"


def test_create_handoff_persists_ticket(env: tuple[ToolBox, CatalogStore, HandoffStore]) -> None:
    tools, _, handoffs = env
    result = tools.create_handoff("s1", "order_status", "Cek pesanan", "status pesanan saya")
    assert result.ok is True and result.data is not None
    ticket_id = result.data["handoff_id"]
    assert ticket_id == "PND-0001"
    assert result.data["ticket"]["category"] == "order_status"
    stored = handoffs.get(ticket_id)
    assert stored is not None
    assert stored.session_id == "s1"
    assert stored.message == "status pesanan saya"
    assert handoffs.count() == 1


def test_tool_results_are_serializable_models(env: tuple[ToolBox, CatalogStore, HandoffStore]) -> None:
    tools, _, _ = env
    result = tools.get_product("nope")
    assert isinstance(result, ToolResult)
    payload = result.model_dump()
    assert payload["ok"] is False
    assert payload["error"]["code"] == "product_not_found"
    assert payload["data"] is None
