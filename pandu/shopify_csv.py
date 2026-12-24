"""Parse the Shopify product CSV export into catalog models.

Rows are grouped by ``Handle``. The first row for a handle carries the
product-level fields (title, body, vendor, type, tags, published, image);
every row, including the first, carries one variant.

The export has no Variant ID column, so variant ids are synthetic numeric
strings assigned in file order starting at ``900001`` (900001..900014 for the
bundled catalog). They stay stable only while the CSV row order is unchanged.
"""

from __future__ import annotations

import csv
import html
import io
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from .models import Product, Variant

FIRST_VARIANT_ID = 900001
COMPARE_AT_COLUMN = "Variant Compare At Price"

REQUIRED_COLUMNS = (
    "Handle",
    "Title",
    "Body (HTML)",
    "Vendor",
    "Type",
    "Tags",
    "Published",
    "Option1 Name",
    "Option1 Value",
    "Variant SKU",
    "Variant Inventory Qty",
    "Variant Price",
    "Image Src",
)

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


class ShopifyCSVError(ValueError):
    """Raised when the Shopify product CSV cannot be parsed safely."""


def strip_html(value: str) -> str:
    without_tags = _TAG_RE.sub(" ", value or "")
    return _WS_RE.sub(" ", html.unescape(without_tags)).strip()


def _parse_bool(raw: str, *, row_num: int, column: str) -> bool:
    value = (raw or "").strip().lower()
    if value in {"true", "1", "yes", "y"}:
        return True
    if value in {"false", "0", "no", "n", ""}:
        return False
    raise ShopifyCSVError(f"row {row_num}: invalid {column} value {raw!r}")


def _parse_cents(raw: str, *, row_num: int, column: str) -> int:
    value = (raw or "").strip()
    if not value:
        raise ShopifyCSVError(f"row {row_num}: missing {column}")
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ShopifyCSVError(f"row {row_num}: invalid {column} value {raw!r}") from exc
    if not amount.is_finite() or amount < 0:
        raise ShopifyCSVError(f"row {row_num}: invalid {column} value {raw!r}")
    try:
        cents = (amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, OverflowError) as exc:
        raise ShopifyCSVError(f"row {row_num}: invalid {column} value {raw!r}") from exc
    return int(cents)


def _parse_int(raw: str, *, row_num: int, column: str) -> int:
    value = (raw or "").strip()
    if not value:
        raise ShopifyCSVError(f"row {row_num}: missing {column}")
    try:
        number = int(value)
    except ValueError as exc:
        raise ShopifyCSVError(f"row {row_num}: invalid {column} value {raw!r}") from exc
    if number < 0:
        raise ShopifyCSVError(f"row {row_num}: invalid {column} value {raw!r}")
    return number


def parse_products(text: str, *, start_variant_id: int = FIRST_VARIANT_ID) -> list[Product]:
    reader = csv.DictReader(io.StringIO(text or "", newline=""))
    if not reader.fieldnames:
        raise ShopifyCSVError("CSV is empty: missing header row")
    fieldnames = [name.strip().lstrip("\ufeff") for name in reader.fieldnames]
    reader.fieldnames = fieldnames

    missing = [column for column in REQUIRED_COLUMNS if column not in fieldnames]
    if missing:
        raise ShopifyCSVError("CSV missing required columns: " + ", ".join(missing))
    has_compare_at = COMPARE_AT_COLUMN in fieldnames

    product_fields: dict[str, dict[str, object]] = {}
    product_variants: dict[str, list[Variant]] = {}
    next_variant_id = start_variant_id

    for row in reader:
        row_num = reader.line_num
        cleaned = {key: (row.get(key) or "").strip() for key in fieldnames}
        if not any(cleaned.values()):
            continue
        handle = cleaned["Handle"]
        if not handle:
            raise ShopifyCSVError(f"row {row_num}: missing Handle")

        if handle not in product_fields:
            title = cleaned["Title"]
            if not title:
                raise ShopifyCSVError(f"row {row_num}: missing Title for handle {handle}")
            product_fields[handle] = {
                "id": handle,
                "title": title,
                "description": strip_html(cleaned["Body (HTML)"]),
                "vendor": cleaned["Vendor"],
                "product_type": cleaned["Type"],
                "tags": [tag.strip() for tag in cleaned["Tags"].split(",") if tag.strip()],
                "published": _parse_bool(cleaned["Published"], row_num=row_num, column="Published"),
                "image_src": cleaned["Image Src"] or None,
            }
            product_variants[handle] = []

        option_name = cleaned["Option1 Name"]
        option_value = cleaned["Option1 Value"]
        if not option_name:
            raise ShopifyCSVError(f"row {row_num}: missing Option1 Name for handle {handle}")
        if not option_value:
            raise ShopifyCSVError(f"row {row_num}: missing Option1 Value for handle {handle}")

        price_cents = _parse_cents(
            cleaned["Variant Price"], row_num=row_num, column=f"Variant Price for handle {handle}"
        )
        compare_raw = cleaned.get(COMPARE_AT_COLUMN, "") if has_compare_at else ""
        compare_at_cents = (
            _parse_cents(
                compare_raw,
                row_num=row_num,
                column=f"Variant Compare At Price for handle {handle}",
            )
            if compare_raw
            else None
        )
        stock = _parse_int(
            cleaned["Variant Inventory Qty"],
            row_num=row_num,
            column=f"Variant Inventory Qty for handle {handle}",
        )

        product_variants[handle].append(
            Variant(
                id=str(next_variant_id),
                sku=cleaned["Variant SKU"],
                option_name=option_name,
                option_value=option_value,
                price_cents=price_cents,
                compare_at_price_cents=compare_at_cents,
                stock=stock,
            )
        )
        next_variant_id += 1

    if not product_fields:
        raise ShopifyCSVError("CSV has no product rows")

    products: list[Product] = []
    for handle, fields in product_fields.items():
        variants = product_variants[handle]
        products.append(
            Product(
                **fields,
                price_cents=min(variant.price_cents for variant in variants),
                variants=variants,
            )
        )
    return products


def load_products(path: str | Path) -> list[Product]:
    csv_path = Path(path)
    try:
        text = csv_path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ShopifyCSVError(f"cannot read catalog CSV {csv_path}: {exc}") from exc
    return parse_products(text)
