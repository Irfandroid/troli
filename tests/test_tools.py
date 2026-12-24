from __future__ import annotations

import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from pandu.models import ToolResult
from pandu.store import CatalogStore, HandoffStore
from pandu.tools import ToolBox

CSV_HEADER = (
    "Handle,Title,Body (HTML),Vendor,Type,Tags,Published,Option1 Name,Option1 Value,"
    "Variant SKU,Variant Inventory Qty,Variant Price,Variant Compare At Price,"
    "Variant Requires Shipping,Variant Taxable,Image Src,Image Alt Text,Status"
)


@pytest.fixture()
def temp_dir() -> Iterator[Path]:
    path = Path(tempfile.mkdtemp(prefix="pandu-test-"))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def _write_csv(path: Path, rows: list[str]) -> Path:
    path.write_text("\n".join([CSV_HEADER, *rows]) + "\n", encoding="utf-8")
    return path


def _limited_env(tmp_path: Path) -> tuple[ToolBox, CatalogStore]:
    csv_path = _write_csv(
        tmp_path / "limited.csv",
        [
            'limited-tee,Limited Tee,"<p>Low stock tee.</p>",Demo Apparel,Apparel,"sample, tee",TRUE,Size,S,LIM-S,0,10.00,15.00,TRUE,TRUE,,,active',
            "limited-tee,,,,,,,Size,M,LIM-M,1,11.00,16.00,TRUE,TRUE,,,,",
            "limited-tee,,,,,,,Size,L,LIM-L,5,12.00,17.00,TRUE,TRUE,,,,",
            'empty-mug,Empty Mug,"<p>Sold out mug.</p>",Demo Home,Drinkware,"sample, mug",TRUE,Title,Default Title,MUG-0,0,5.00,7.00,TRUE,TRUE,,,active',
        ],
    )
    catalog = CatalogStore.load(csv_path=csv_path)
    return ToolBox(catalog, HandoffStore()), catalog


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
    assert set(card) == {"id", "title", "description", "vendor", "product_type", "tags", "price_cents", "variants"}
    assert card["id"] == "classic-cotton-tee"
    assert card["title"] == "Classic Cotton Tee"
    assert card["vendor"] == "Demo Apparel"
    assert card["product_type"] == "Apparel"
    assert card["price_cents"] == 1999
    assert card["tags"] == ["sample", "t-shirt", "unisex"]
    assert {variant["id"] for variant in card["variants"]} == {"900001", "900002", "900003"}
    assert set(card["variants"][0]) == {
        "id",
        "sku",
        "option_name",
        "option_value",
        "price_cents",
        "compare_at_price_cents",
        "stock",
    }


def test_search_products_handles_multiple_empty_and_limit(
    env: tuple[ToolBox, CatalogStore, HandoffStore],
) -> None:
    tools, _, _ = env
    multiple = tools.search_products("apparel")
    assert multiple.ok is True and multiple.data is not None
    assert multiple.data["count"] == 2
    unknown = tools.search_products("sepatu")
    assert unknown.ok is True and unknown.data is not None
    assert unknown.data["products"] == []
    assert unknown.data["count"] == 0
    empty = tools.search_products("")
    assert empty.ok is True and empty.data is not None and empty.data["products"] == []
    limited = tools.search_products("apparel", limit=1)
    assert limited.ok is True and limited.data is not None and limited.data["count"] == 1


def test_get_product_found_and_errors(env: tuple[ToolBox, CatalogStore, HandoffStore]) -> None:
    tools, _, _ = env
    ok = tools.get_product("canvas-tote-bag")
    assert ok.ok is True and ok.data is not None
    assert ok.data["product"]["price_cents"] == 1400
    assert ok.data["product"]["vendor"] == "Demo Goods"
    missing = tools.get_product("produk-tidak-ada")
    assert missing.ok is False
    assert missing.data is None
    assert missing.error is not None
    assert missing.error.code == "product_not_found"


def test_check_stock_all_variants_and_size_filters(env: tuple[ToolBox, CatalogStore, HandoffStore]) -> None:
    tools, _, _ = env
    everything = tools.check_stock("classic-cotton-tee")
    assert everything.ok is True and everything.data is not None
    assert everything.data["matched"] is True
    assert len(everything.data["variants"]) == 3
    assert len(everything.data["in_stock_variants"]) == 3
    assert everything.data["requested"] == {"size": None}

    size_m = tools.check_stock("classic-cotton-tee", size="m")
    assert size_m.ok is True and size_m.data is not None
    assert size_m.data["matched"] is True
    assert [variant["id"] for variant in size_m.data["variants"]] == ["900002"]
    assert size_m.data["variants"][0]["stock"] == 100
    assert size_m.data["variants"][0]["price_cents"] == 1999

    size_l = tools.check_stock("classic-cotton-tee", size="L")
    assert size_l.ok is True and size_l.data is not None
    assert size_l.data["variants"][0]["id"] == "900003"
    assert size_l.data["variants"][0]["price_cents"] == 2199


def test_check_stock_title_products_and_unmatched_filters(
    env: tuple[ToolBox, CatalogStore, HandoffStore],
) -> None:
    tools, _, _ = env
    mug = tools.check_stock("ceramic-coffee-mug")
    assert mug.ok is True and mug.data is not None
    assert mug.data["matched"] is True
    assert [variant["id"] for variant in mug.data["variants"]] == ["900007"]
    assert mug.data["variants"][0]["option_value"] == "Default Title"

    mug_with_size = tools.check_stock("ceramic-coffee-mug", size="M")
    assert mug_with_size.ok is True and mug_with_size.data is not None
    assert mug_with_size.data["matched"] is False
    assert mug_with_size.data["variants"] == []

    unmatched = tools.check_stock("classic-cotton-tee", size="XL")
    assert unmatched.ok is True and unmatched.data is not None
    assert unmatched.data["matched"] is False
    assert unmatched.data["variants"] == []

    missing = tools.check_stock("tidak-ada")
    assert missing.ok is False and missing.error is not None
    assert missing.error.code == "product_not_found"


@pytest.mark.parametrize(
    ("city", "cost", "eta"),
    [
        ("Jakarta", 150, 2),
        ("Tangerang", 200, 2),
        ("Depok", 200, 2),
        ("Bekasi", 200, 2),
        ("Bogor", 200, 2),
        ("Bandung", 250, 3),
        ("Semarang", 250, 3),
        ("Yogyakarta", 250, 3),
        ("Surabaya", 250, 3),
        ("Malang", 250, 3),
        ("Medan", 350, 5),
        ("Makassar", 350, 5),
        ("Denpasar", 350, 5),
        ("Palembang", 350, 5),
    ],
)
def test_shipping_quote_zones(
    env: tuple[ToolBox, CatalogStore, HandoffStore], city: str, cost: int, eta: int
) -> None:
    tools, _, _ = env
    result = tools.shipping_quote(city, subtotal_cents=1_000)
    assert result.ok is True and result.data is not None
    assert result.data["city"] == city
    assert result.data["carrier"] == "JNE REG"
    assert result.data["cost_cents"] == cost
    assert result.data["base_cost_cents"] == cost
    assert result.data["free_shipping"] is False
    assert result.data["subtotal_cents"] == 1_000
    assert result.data["eta_days"] == eta


@pytest.mark.parametrize(
    ("raw_city", "expected_city", "cost"),
    [
        ("jakarta selatan", "Jakarta", 150),
        ("Jogja", "Yogyakarta", 250),
        ("kabupaten bandung", "Bandung", 250),
        ("Tangsel", "Tangerang", 200),
        ("Bali", "Denpasar", 350),
    ],
)
def test_shipping_quote_city_aliases(
    env: tuple[ToolBox, CatalogStore, HandoffStore], raw_city: str, expected_city: str, cost: int
) -> None:
    tools, _, _ = env
    result = tools.shipping_quote(raw_city, subtotal_cents=0)
    assert result.ok is True and result.data is not None
    assert result.data["city"] == expected_city
    assert result.data["cost_cents"] == cost


def test_shipping_quote_free_threshold(env: tuple[ToolBox, CatalogStore, HandoffStore]) -> None:
    tools, _, _ = env
    below = tools.shipping_quote("Jakarta", subtotal_cents=7_499)
    assert below.ok is True and below.data is not None
    assert below.data["cost_cents"] == 150 and below.data["free_shipping"] is False
    assert below.data["free_shipping_min_cents"] == 7_500

    at_threshold = tools.shipping_quote("Jakarta", subtotal_cents=7_500)
    assert at_threshold.ok is True and at_threshold.data is not None
    assert at_threshold.data["cost_cents"] == 0
    assert at_threshold.data["free_shipping"] is True
    assert at_threshold.data["base_cost_cents"] == 150

    above_outer = tools.shipping_quote("Medan", subtotal_cents=10_000)
    assert above_outer.ok is True and above_outer.data is not None
    assert above_outer.data["cost_cents"] == 0 and above_outer.data["free_shipping"] is True
    assert above_outer.data["base_cost_cents"] == 350


@pytest.mark.parametrize("city", ["Manado", "Papua", "", "   "])
def test_shipping_quote_unknown_city_is_tool_error(
    env: tuple[ToolBox, CatalogStore, HandoffStore], city: str
) -> None:
    tools, _, _ = env
    result = tools.shipping_quote(city, subtotal_cents=10_000)
    assert result.ok is False
    assert result.data is None
    assert result.error is not None
    assert result.error.code == "city_not_supported"
    assert "Jakarta" in result.error.message


def test_create_checkout_link_uses_variant_price(env: tuple[ToolBox, CatalogStore, HandoffStore]) -> None:
    tools, _, _ = env
    result = tools.create_checkout_link("900003", qty=2)
    assert result.ok is True and result.data is not None
    data = result.data
    assert data["checkout_url"] == "https://pandu-demo.myshopify.com/cart/900003:2"
    assert data["variant_id"] == "900003"
    assert data["qty"] == 2
    assert data["product_id"] == "classic-cotton-tee"
    assert data["title"] == "Classic Cotton Tee"
    assert data["option_name"] == "Size"
    assert data["option_value"] == "L"
    assert data["unit_price_cents"] == 2199
    assert data["subtotal_cents"] == 4398
    assert data["shop_domain"] == "pandu-demo.myshopify.com"

    single = tools.create_checkout_link("900007", qty=1)
    assert single.ok is True and single.data is not None
    assert single.data["checkout_url"] == "https://pandu-demo.myshopify.com/cart/900007:1"
    assert single.data["unit_price_cents"] == 1250
    assert single.data["subtotal_cents"] == 1250


@pytest.mark.parametrize("qty", [0, 6, -1, 2.5, True])
def test_create_checkout_link_invalid_quantity(
    env: tuple[ToolBox, CatalogStore, HandoffStore], qty: object
) -> None:
    tools, _, _ = env
    result = tools.create_checkout_link("900001", qty=qty)  # type: ignore[arg-type]
    assert result.ok is False and result.data is None
    assert result.error is not None
    assert result.error.code == "invalid_quantity"


def test_create_checkout_link_unknown_variant(env: tuple[ToolBox, CatalogStore, HandoffStore]) -> None:
    tools, _, _ = env
    result = tools.create_checkout_link("999999", qty=1)
    assert result.ok is False and result.data is None
    assert result.error is not None
    assert result.error.code == "variant_not_found"


def test_create_checkout_link_insufficient_and_zero_stock(temp_dir: Path) -> None:
    tools, _ = _limited_env(temp_dir)
    zero = tools.create_checkout_link("900001", qty=1)
    assert zero.ok is False and zero.error is not None
    assert zero.error.code == "insufficient_stock"
    assert "tinggal 0" in zero.error.message

    low = tools.create_checkout_link("900002", qty=2)
    assert low.ok is False and low.error is not None
    assert low.error.code == "insufficient_stock"
    assert "tinggal 1" in low.error.message

    ok = tools.create_checkout_link("900003", qty=5)
    assert ok.ok is True and ok.data is not None
    assert ok.data["checkout_url"] == "https://pandu-demo.myshopify.com/cart/900003:5"
    assert ok.data["unit_price_cents"] == 1200
    assert ok.data["subtotal_cents"] == 6000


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
