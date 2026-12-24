from __future__ import annotations

from .models import Product, ProductCard, ToolError, ToolResult, variant_label
from .store import (
    FREE_SHIPPING_MIN,
    SHIPPING_COSTS,
    SUPPORTED_CITIES,
    ZONE_ETA_DAYS,
    CatalogStore,
    HandoffStore,
    canonical_city,
)


def card_from_product(product: Product) -> ProductCard:
    return ProductCard(
        id=product.id,
        title=product.title,
        description=product.description,
        vendor=product.vendor,
        product_type=product.product_type,
        tags=list(product.tags),
        price_cents=product.price_cents,
        variants=[variant.model_copy(deep=True) for variant in product.variants],
    )


def _ok(data: dict) -> ToolResult:
    return ToolResult(ok=True, data=data)


def _fail(code: str, message: str) -> ToolResult:
    return ToolResult(ok=False, error=ToolError(code=code, message=message))


class ToolBox:
    """Grounded tools. Every number, stock value, shipping cost and URL comes from here."""

    def __init__(self, catalog: CatalogStore, handoffs: HandoffStore) -> None:
        self.catalog = catalog
        self.handoffs = handoffs

    def search_products(self, query: str, limit: int = 3) -> ToolResult:
        products = self.catalog.search(query or "", limit=limit)
        cards = [card_from_product(product).model_dump() for product in products]
        return _ok({"query": query or "", "products": cards, "count": len(cards)})

    def get_product(self, product_id: str) -> ToolResult:
        product = self.catalog.get_product(product_id)
        if product is None:
            return _fail("product_not_found", f"Produk {product_id} tidak ada di katalog.")
        return _ok({"product": card_from_product(product).model_dump()})

    def check_stock(self, product_id: str, size: str | None = None) -> ToolResult:
        product = self.catalog.get_product(product_id)
        if product is None:
            return _fail("product_not_found", f"Produk {product_id} tidak ada di katalog.")
        size_norm = size.strip().upper() if size else None
        if size_norm is None:
            matching = list(product.variants)
        else:
            matching = [
                variant
                for variant in product.variants
                if variant.option_name.strip().lower() == "size"
                and variant.option_value.strip().upper() == size_norm
            ]
        return _ok(
            {
                "product_id": product.id,
                "title": product.title,
                "price_cents": product.price_cents,
                "requested": {"size": size_norm},
                "variants": [variant.model_dump() for variant in matching],
                "all_variants": [variant.model_dump() for variant in product.variants],
                "in_stock_variants": [variant.model_dump() for variant in product.variants if variant.stock > 0],
                "matched": bool(matching),
            }
        )

    def shipping_quote(self, city: str, subtotal_cents: int = 0) -> ToolResult:
        raw = (city or "").strip()
        canonical = canonical_city(raw)
        if canonical is None:
            return _fail(
                "city_not_supported",
                f"Pengiriman ke {raw or 'kota tersebut'} belum tersedia. Kota yang dilayani: {', '.join(SUPPORTED_CITIES)}.",
            )
        key = canonical.lower()
        base_cost = SHIPPING_COSTS[key]
        free = subtotal_cents >= FREE_SHIPPING_MIN
        return _ok(
            {
                "city": canonical,
                "carrier": "JNE REG",
                "cost_cents": 0 if free else base_cost,
                "base_cost_cents": base_cost,
                "free_shipping": free,
                "free_shipping_min_cents": FREE_SHIPPING_MIN,
                "subtotal_cents": subtotal_cents,
                "eta_days": ZONE_ETA_DAYS[key],
            }
        )

    def create_checkout_link(self, variant_id: str, qty: int = 1) -> ToolResult:
        if isinstance(qty, bool):
            return _fail("invalid_quantity", f"Jumlah {qty} tidak valid. Harus angka 1 sampai 5.")
        try:
            qty_int = int(qty)
        except (TypeError, ValueError):
            return _fail("invalid_quantity", f"Jumlah {qty} tidak valid. Harus angka 1 sampai 5.")
        if qty_int != qty or qty_int < 1 or qty_int > 5:
            return _fail("invalid_quantity", f"Jumlah {qty} tidak valid. Harus angka 1 sampai 5.")
        found = self.catalog.find_variant(str(variant_id))
        if found is None:
            return _fail("variant_not_found", f"Varian {variant_id} tidak ditemukan.")
        product, variant = found
        if variant.stock < qty_int:
            label = variant_label(variant)
            return _fail(
                "insufficient_stock",
                f"Stok {product.title} {label} tinggal {variant.stock}, tidak cukup untuk {qty_int} pcs.",
            )
        domain = self.catalog.shop_domain
        url = f"https://{domain}/cart/{variant.id}:{qty_int}"
        return _ok(
            {
                "checkout_url": url,
                "variant_id": variant.id,
                "qty": qty_int,
                "product_id": product.id,
                "title": product.title,
                "option_name": variant.option_name,
                "option_value": variant.option_value,
                "unit_price_cents": variant.price_cents,
                "subtotal_cents": variant.price_cents * qty_int,
                "shop_domain": domain,
            }
        )

    def create_handoff(
        self,
        session_id: str,
        category: str,
        reason: str,
        message: str,
    ) -> ToolResult:
        ticket = self.handoffs.create(session_id=session_id, category=category, reason=reason, message=message)
        return _ok({"handoff_id": ticket.id, "ticket": ticket.model_dump()})
