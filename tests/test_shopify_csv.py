from __future__ import annotations

import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from pandu.shopify_csv import (
    FIRST_VARIANT_ID,
    ShopifyCSVError,
    load_products,
    parse_products,
    strip_html,
)

DATA_CSV = Path(__file__).resolve().parent.parent / "data" / "shopify-dummy-products.csv"

HEADER = (
    "Handle,Title,Body (HTML),Vendor,Type,Tags,Published,Option1 Name,Option1 Value,"
    "Variant SKU,Variant Inventory Qty,Variant Price,Variant Compare At Price,"
    "Variant Requires Shipping,Variant Taxable,Image Src,Image Alt Text,Status"
)


def _csv(rows: list[str], header: str = HEADER) -> str:
    return "\n".join([header, *rows]) + "\n"


def _row(**overrides: str) -> str:
    base = {
        "Handle": "demo-tee",
        "Title": "Demo Tee",
        "Body (HTML)": "<p>Soft cotton tee.</p>",
        "Vendor": "Demo Vendor",
        "Type": "Apparel",
        "Tags": '"sample, tee"',
        "Published": "TRUE",
        "Option1 Name": "Size",
        "Option1 Value": "M",
        "Variant SKU": "DEMO-M",
        "Variant Inventory Qty": "5",
        "Variant Price": "19.99",
        "Variant Compare At Price": "29.99",
        "Variant Requires Shipping": "TRUE",
        "Variant Taxable": "TRUE",
        "Image Src": "https://example.test/tee.jpg",
        "Image Alt Text": "Demo Tee",
        "Status": "active",
    }
    base.update(overrides)
    return ",".join(base.values())


def test_parse_bundled_catalog_products() -> None:
    products = load_products(DATA_CSV)
    assert len(products) == 10
    assert [product.id for product in products] == [
        "classic-cotton-tee",
        "everyday-hoodie",
        "ceramic-coffee-mug",
        "canvas-tote-bag",
        "stainless-water-bottle",
        "wireless-earbuds",
        "leather-card-wallet",
        "scented-soy-candle",
        "minimal-wall-clock",
        "yoga-mat-pro",
    ]
    tee = products[0]
    assert tee.title == "Classic Cotton Tee"
    assert tee.description == "A soft, breathable 100% cotton t-shirt for everyday wear."
    assert tee.vendor == "Demo Apparel"
    assert tee.product_type == "Apparel"
    assert tee.tags == ["sample", "t-shirt", "unisex"]
    assert tee.published is True
    assert tee.image_src == "https://placehold.co/1000x1000?text=Cotton+Tee"
    assert tee.price_cents == 1999

    hoodie = products[1]
    assert hoodie.price_cents == 3999
    assert hoodie.tags == ["sample", "hoodie", "unisex"]
    assert hoodie.variants[-1].price_cents == 4299

    mug = products[2]
    assert mug.price_cents == 1250
    assert mug.variants[0].option_name == "Title"
    assert mug.variants[0].option_value == "Default Title"


def test_parse_bundled_catalog_variant_ids_and_fields() -> None:
    products = load_products(DATA_CSV)
    all_ids = [variant.id for product in products for variant in product.variants]
    assert all_ids == [str(FIRST_VARIANT_ID + offset) for offset in range(14)]
    assert all_ids[0] == "900001"
    assert all_ids[-1] == "900014"

    tee = products[0]
    assert [
        (v.id, v.sku, v.option_name, v.option_value, v.price_cents, v.compare_at_price_cents, v.stock)
        for v in tee.variants
    ] == [
        ("900001", "TEE-CLS-S", "Size", "S", 1999, 2999, 100),
        ("900002", "TEE-CLS-M", "Size", "M", 1999, 2999, 100),
        ("900003", "TEE-CLS-L", "Size", "L", 2199, 3199, 100),
    ]

    expected_products = {
        "ceramic-coffee-mug": ("900007", "MUG-CER-01", 1250, 1600, 200),
        "canvas-tote-bag": ("900008", "BAG-TOT-01", 1400, 1800, 150),
        "stainless-water-bottle": ("900009", "BTL-STL-01", 2499, 3200, 120),
        "wireless-earbuds": ("900010", "AUD-EAR-01", 4999, 7999, 90),
        "leather-card-wallet": ("900011", "WAL-LTH-01", 2900, 3900, 140),
        "scented-soy-candle": ("900012", "CND-SOY-01", 1699, 2200, 180),
        "minimal-wall-clock": ("900013", "CLK-MIN-01", 3400, 4500, 60),
        "yoga-mat-pro": ("900014", "MAT-YGA-01", 2799, 3600, 110),
    }
    by_id = {product.id: product for product in products}
    for product_id, (vid, sku, price, compare, stock) in expected_products.items():
        variant = by_id[product_id].variants[0]
        assert (variant.id, variant.sku, variant.price_cents, variant.compare_at_price_cents, variant.stock) == (
            vid,
            sku,
            price,
            compare,
            stock,
        )
        assert variant.option_name == "Title"
        assert variant.option_value == "Default Title"
        assert by_id[product_id].price_cents == price

    hoodie_l = products[1].variants[2]
    assert (hoodie_l.id, hoodie_l.sku, hoodie_l.option_value, hoodie_l.price_cents, hoodie_l.stock) == (
        "900006",
        "HOD-EVD-L",
        "L",
        4299,
        75,
    )


def test_grouping_rows_by_handle_and_stripping_html() -> None:
    text = _csv(
        [
            _row(**{"Body (HTML)": '"<p>Hello <strong>world</strong> &amp; friends</p><br/>Line two"'}),
            _row(
                Handle="demo-tee",
                Title="",
                **{
                    "Body (HTML)": "",
                    "Vendor": "",
                    "Type": "",
                    "Tags": "",
                    "Published": "",
                    "Option1 Value": "L",
                    "Variant SKU": "DEMO-L",
                    "Variant Inventory Qty": "7",
                    "Variant Price": "21.00",
                    "Variant Compare At Price": "",
                    "Image Src": "",
                    "Image Alt Text": "",
                    "Status": "",
                },
            ),
            "",
            "   ",
            _row(Handle="demo-mug", Title="Demo Mug", **{"Body (HTML)": "<p>Ceramic &amp; safe</p>",
                                                          "Option1 Name": "Title", "Option1 Value": "Default Title",
                                                          "Variant SKU": "MUG-1", "Variant Price": "12.50",
                                                          "Variant Compare At Price": "", "Image Src": ""}),
        ]
    )
    products = parse_products(text)
    assert len(products) == 2
    tee = products[0]
    assert tee.description == "Hello world & friends Line two"
    assert tee.published is True
    assert [variant.id for variant in tee.variants] == ["900001", "900002"]
    assert [variant.option_value for variant in tee.variants] == ["M", "L"]
    assert tee.variants[1].price_cents == 2100
    assert tee.variants[1].compare_at_price_cents is None
    assert tee.price_cents == 1999
    mug = products[1]
    assert mug.description == "Ceramic & safe"
    assert mug.image_src is None
    assert mug.variants[0].id == "900003"


def test_strip_html_handles_empty_and_entities() -> None:
    assert strip_html("") == ""
    assert strip_html("  <p>One</p>\n\n<p>Two&nbsp;three</p>  ") == "One Two three"
    assert strip_html("<div>A &lt; B &amp; C</div>") == "A < B & C"


def test_compare_at_column_optional() -> None:
    header = (
        "Handle,Title,Body (HTML),Vendor,Type,Tags,Published,Option1 Name,Option1 Value,"
        "Variant SKU,Variant Inventory Qty,Variant Price,Image Src"
    )
    row = "demo-bottle,Demo Bottle,<p>Bottle</p>,Demo,Drinkware,\"bottle, demo\",FALSE,Title,Default Title,BTL-1,4,9.5,"
    products = parse_products(_csv([row], header=header))
    assert len(products) == 1
    product = products[0]
    assert product.id == "demo-bottle"
    assert product.title == "Demo Bottle"
    assert product.published is False
    assert product.image_src is None
    assert product.price_cents == 950
    variant = product.variants[0]
    assert variant.id == "900001"
    assert variant.compare_at_price_cents is None
    assert variant.stock == 4


def test_parse_products_accepts_bom_and_custom_start_variant_id() -> None:
    text = "\ufeff" + _csv([_row()])
    products = parse_products(text, start_variant_id=5)
    assert products[0].variants[0].id == "5"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "CSV is empty"),
        ("Handle,Title\nx,y\n", "CSV missing required columns"),
        (HEADER + "\n", "CSV has no product rows"),
        (_csv([_row(Handle="")]), "missing Handle"),
        (_csv([_row(Title="")]), "missing Title"),
        (_csv([_row(**{"Variant Price": ""})]), "missing Variant Price"),
        (_csv([_row(**{"Variant Price": "abc"})]), "invalid Variant Price"),
        (_csv([_row(**{"Variant Price": "-1"})]), "invalid Variant Price"),
        (_csv([_row(**{"Variant Price": "1e100"})]), "invalid Variant Price"),
        (_csv([_row(**{"Variant Compare At Price": "oops"})]), "invalid Variant Compare At Price"),
        (_csv([_row(**{"Variant Compare At Price": "1e100"})]), "invalid Variant Compare At Price"),
        (_csv([_row(**{"Variant Inventory Qty": ""})]), "missing Variant Inventory Qty"),
        (_csv([_row(**{"Variant Inventory Qty": "many"})]), "invalid Variant Inventory Qty"),
        (_csv([_row(**{"Variant Inventory Qty": "-3"})]), "invalid Variant Inventory Qty"),
        (_csv([_row(Published="maybe")]), "invalid Published"),
        (_csv([_row(**{"Option1 Name": ""})]), "missing Option1 Name"),
        (_csv([_row(**{"Option1 Value": ""})]), "missing Option1 Value"),
    ],
)
def test_parse_products_validates_bad_input(text: str, message: str) -> None:
    with pytest.raises(ShopifyCSVError, match=message):
        parse_products(text)


@pytest.fixture()
def temp_dir() -> Iterator[Path]:
    path = Path(tempfile.mkdtemp(prefix="pandu-test-"))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def test_load_products_missing_file_raises_clear_error(temp_dir: Path) -> None:
    with pytest.raises(ShopifyCSVError, match="cannot read catalog CSV"):
        load_products(temp_dir / "missing.csv")
