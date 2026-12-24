from __future__ import annotations

import threading

import pytest

from pandu.funnel import FunnelTracker
from pandu.store import (
    DEFAULT_CSV_PATH,
    DEFAULT_SHOP_DOMAIN,
    CatalogStore,
    HandoffStore,
    SessionStore,
    canonical_city,
)


@pytest.fixture(scope="module")
def catalog() -> CatalogStore:
    return CatalogStore.load()


def test_catalog_fixture_matches_contract(catalog: CatalogStore) -> None:
    assert catalog.catalog.store_name == "Demo Store"
    assert catalog.shop_domain == "pandu-demo.myshopify.com"
    assert catalog.catalog.currency == "USD"
    assert len(catalog.products) == 10
    assert DEFAULT_CSV_PATH.name == "shopify-dummy-products.csv"
    assert DEFAULT_CSV_PATH.is_file()
    assert not (DEFAULT_CSV_PATH.parent / "catalog.json").exists()

    by_id = {product.id: product for product in catalog.products}
    expected = {
        "classic-cotton-tee": ("Classic Cotton Tee", 1999, "Demo Apparel", "Apparel", ["sample", "t-shirt", "unisex"]),
        "everyday-hoodie": ("Everyday Hoodie", 3999, "Demo Apparel", "Apparel", ["sample", "hoodie", "unisex"]),
        "ceramic-coffee-mug": ("Ceramic Coffee Mug", 1250, "Demo Home", "Drinkware", ["sample", "mug", "kitchen"]),
        "canvas-tote-bag": ("Canvas Tote Bag", 1400, "Demo Goods", "Bags", ["sample", "tote", "eco"]),
        "stainless-water-bottle": (
            "Stainless Steel Water Bottle",
            2499,
            "Demo Goods",
            "Drinkware",
            ["sample", "bottle", "fitness"],
        ),
        "wireless-earbuds": ("Wireless Earbuds", 4999, "Demo Tech", "Electronics", ["sample", "audio", "gadget"]),
        "leather-card-wallet": (
            "Leather Card Wallet",
            2900,
            "Demo Goods",
            "Accessories",
            ["sample", "wallet", "leather"],
        ),
        "scented-soy-candle": ("Scented Soy Candle", 1699, "Demo Home", "Home Decor", ["sample", "candle", "home"]),
        "minimal-wall-clock": ("Minimal Wall Clock", 3400, "Demo Home", "Home Decor", ["sample", "clock", "decor"]),
        "yoga-mat-pro": ("Yoga Mat Pro", 2799, "Demo Fitness", "Fitness", ["sample", "yoga", "fitness"]),
    }
    for product_id, (title, price, vendor, product_type, tags) in expected.items():
        product = by_id[product_id]
        assert product.title == title
        assert product.price_cents == price
        assert product.vendor == vendor
        assert product.product_type == product_type
        assert product.tags == tags
        assert product.description
        assert product.published is True
        assert product.image_src and product.image_src.startswith("https://")


def test_catalog_variants_match_contract(catalog: CatalogStore) -> None:
    by_id = {product.id: product for product in catalog.products}
    flattened = {
        product_id: [
            (
                variant.id,
                variant.sku,
                variant.option_name,
                variant.option_value,
                variant.price_cents,
                variant.compare_at_price_cents,
                variant.stock,
            )
            for variant in product.variants
        ]
        for product_id, product in by_id.items()
    }
    assert flattened["classic-cotton-tee"] == [
        ("900001", "TEE-CLS-S", "Size", "S", 1999, 2999, 100),
        ("900002", "TEE-CLS-M", "Size", "M", 1999, 2999, 100),
        ("900003", "TEE-CLS-L", "Size", "L", 2199, 3199, 100),
    ]
    assert flattened["everyday-hoodie"] == [
        ("900004", "HOD-EVD-S", "Size", "S", 3999, 5499, 75),
        ("900005", "HOD-EVD-M", "Size", "M", 3999, 5499, 75),
        ("900006", "HOD-EVD-L", "Size", "L", 4299, 5799, 75),
    ]
    assert flattened["ceramic-coffee-mug"] == [
        ("900007", "MUG-CER-01", "Title", "Default Title", 1250, 1600, 200),
    ]
    assert flattened["canvas-tote-bag"] == [
        ("900008", "BAG-TOT-01", "Title", "Default Title", 1400, 1800, 150),
    ]
    assert flattened["stainless-water-bottle"] == [
        ("900009", "BTL-STL-01", "Title", "Default Title", 2499, 3200, 120),
    ]
    assert flattened["wireless-earbuds"] == [
        ("900010", "AUD-EAR-01", "Title", "Default Title", 4999, 7999, 90),
    ]
    assert flattened["leather-card-wallet"] == [
        ("900011", "WAL-LTH-01", "Title", "Default Title", 2900, 3900, 140),
    ]
    assert flattened["scented-soy-candle"] == [
        ("900012", "CND-SOY-01", "Title", "Default Title", 1699, 2200, 180),
    ]
    assert flattened["minimal-wall-clock"] == [
        ("900013", "CLK-MIN-01", "Title", "Default Title", 3400, 4500, 60),
    ]
    assert flattened["yoga-mat-pro"] == [
        ("900014", "MAT-YGA-01", "Title", "Default Title", 2799, 3600, 110),
    ]


def test_catalog_lookup_by_product_and_variant(catalog: CatalogStore) -> None:
    product = catalog.get_product("classic-cotton-tee")
    assert product is not None and product.price_cents == 1999
    assert catalog.get_product("tidak-ada") is None
    found = catalog.find_variant("900003")
    assert found is not None
    assert found[0].id == "classic-cotton-tee"
    assert found[1].option_value == "L" and found[1].price_cents == 2199 and found[1].stock == 100
    mug = catalog.find_variant("900007")
    assert mug is not None and mug[0].id == "ceramic-coffee-mug" and mug[1].stock == 200
    assert catalog.find_variant("999999") is None


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("kaos", ["classic-cotton-tee"]),
        ("kaos basic", ["classic-cotton-tee"]),
        ("t-shirt", ["classic-cotton-tee"]),
        ("tshirt", ["classic-cotton-tee"]),
        ("tee", ["classic-cotton-tee"]),
        ("classic cotton tee", ["classic-cotton-tee"]),
        ("katun", ["classic-cotton-tee"]),
        ("jaket", ["everyday-hoodie"]),
        ("hoodie", ["everyday-hoodie"]),
        ("cangkir", ["ceramic-coffee-mug"]),
        ("gelas", ["ceramic-coffee-mug"]),
        ("mug", ["ceramic-coffee-mug"]),
        ("ceramic coffee mug", ["ceramic-coffee-mug"]),
        ("MUG-CER-01", ["ceramic-coffee-mug"]),
        ("tas", ["canvas-tote-bag"]),
        ("tote bag", ["canvas-tote-bag"]),
        ("bag", ["canvas-tote-bag"]),
        ("canvas", ["canvas-tote-bag"]),
        ("kanvas", ["canvas-tote-bag"]),
        ("botol", ["stainless-water-bottle"]),
        ("botol minum", ["stainless-water-bottle"]),
        ("tumbler", ["stainless-water-bottle"]),
        ("bottle", ["stainless-water-bottle"]),
        ("earbuds", ["wireless-earbuds"]),
        ("earphone", ["wireless-earbuds"]),
        ("headphone", ["wireless-earbuds"]),
        ("earbuds bluetooth", ["wireless-earbuds"]),
        ("dompet", ["leather-card-wallet"]),
        ("wallet", ["leather-card-wallet"]),
        ("kulit", ["leather-card-wallet"]),
        ("lilin", ["scented-soy-candle"]),
        ("candle", ["scented-soy-candle"]),
        ("jam dinding", ["minimal-wall-clock"]),
        ("clock", ["minimal-wall-clock"]),
        ("yoga mat", ["yoga-mat-pro"]),
        ("tikar yoga", ["yoga-mat-pro"]),
        ("matras yoga", ["yoga-mat-pro"]),
    ],
)
def test_catalog_search_indonesian_and_english(
    catalog: CatalogStore, query: str, expected: list[str]
) -> None:
    assert [product.id for product in catalog.search(query)] == expected


def test_catalog_search_returns_multiple_matching_products(catalog: CatalogStore) -> None:
    apparel = {product.id for product in catalog.search("apparel")}
    assert apparel == {"classic-cotton-tee", "everyday-hoodie"}
    drinkware = {product.id for product in catalog.search("drinkware")}
    assert drinkware == {"ceramic-coffee-mug", "stainless-water-bottle"}
    assert len(catalog.search("apparel", limit=1)) == 1
    assert catalog.search("apparel", limit=1)[0].id == "classic-cotton-tee"


def test_catalog_search_by_vendor_type_tag_and_sku(catalog: CatalogStore) -> None:
    assert [product.id for product in catalog.search("tech")] == ["wireless-earbuds"]
    assert [product.id for product in catalog.search("decor")] == [
        "minimal-wall-clock",
        "scented-soy-candle",
    ]
    assert [product.id for product in catalog.search("eco")] == ["canvas-tote-bag"]
    assert [product.id for product in catalog.search("BAG-TOT-01")] == ["canvas-tote-bag"]


def test_catalog_search_unknown_and_empty_queries(catalog: CatalogStore) -> None:
    assert catalog.search("sepatu") == []
    assert catalog.search("kemeja linen") == []
    assert catalog.search("") == []
    assert catalog.search("yang ada") == []
    assert catalog.search("kaos", limit=1) == [catalog.get_product("classic-cotton-tee")]


def test_catalog_query_terms_strip_filler_size_and_city(catalog: CatalogStore) -> None:
    assert catalog.query_terms("berapa harga kaos ukuran M?") == ["kaos"]
    assert catalog.query_terms("t-shirt") == ["kaos"]
    assert catalog.query_terms("kaos basic") == ["kaos", "basic"]
    assert catalog.query_terms("halo kak") == []
    assert catalog.query_terms("kemeja linen ke Bandung") == ["kemeja", "linen"]
    assert catalog.query_terms("berapa harga Classic Cotton Tee ukuran L?") == ["classic", "cotton", "tee"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Jakarta", "Jakarta"),
        ("jakarta selatan", "Jakarta"),
        ("DKI Jakarta", "Jakarta"),
        ("kota Bandung", "Bandung"),
        ("Kabupaten Tangerang", "Tangerang"),
        ("Tangsel", "Tangerang"),
        ("jogja", "Yogyakarta"),
        ("bali", "Denpasar"),
        ("Bandung, Jawa Barat", "Bandung"),
    ],
)
def test_canonical_city_aliases(raw: str, expected: str) -> None:
    assert canonical_city(raw) == expected


@pytest.mark.parametrize("raw", ["Manado", "Papua", "", "   "])
def test_canonical_city_unknown(raw: str) -> None:
    assert canonical_city(raw) is None


def test_load_defaults_and_env_shop_domain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PANDU_SHOP_DOMAIN", raising=False)
    assert CatalogStore.load().shop_domain == DEFAULT_SHOP_DOMAIN
    assert DEFAULT_SHOP_DOMAIN == "pandu-demo.myshopify.com"

    monkeypatch.setenv("PANDU_SHOP_DOMAIN", "env-demo.myshopify.com")
    assert CatalogStore.load().shop_domain == "env-demo.myshopify.com"
    assert CatalogStore.load(shop_domain="explicit-demo.myshopify.com").shop_domain == "explicit-demo.myshopify.com"


def test_session_store_isolated_and_persistent() -> None:
    store = SessionStore()
    fresh = store.get("s1")
    assert fresh.session_id == "s1"
    assert fresh.last_product_id is None
    store.update(
        "s1",
        last_product_id="classic-cotton-tee",
        last_variant_id="900003",
        last_city="Jakarta",
        last_qty=2,
        pending_intent="checkout",
    )
    snapshot = store.get("s1")
    assert snapshot.last_variant_id == "900003"
    assert snapshot.last_city == "Jakarta"
    assert snapshot.last_qty == 2
    assert snapshot.pending_intent == "checkout"

    snapshot.last_city = "Bandung"
    assert store.get("s1").last_city == "Jakarta"

    other = store.get("s2")
    assert other.last_product_id is None and other.last_city is None
    store.update("s2", last_variant_id="900002")
    assert store.get("s1").last_variant_id == "900003"
    assert store.count() == 2


def test_session_store_rejects_unknown_field() -> None:
    store = SessionStore()
    store.get("s1")
    with pytest.raises(KeyError):
        store.update("s1", bogus="value")


def test_handoff_store_creates_readable_ids_and_returns_copies() -> None:
    store = HandoffStore()
    first = store.create("s1", "order_status", "Cek pesanan", "status pesanan saya")
    second = store.create("s2", "refund_return", "Retur", "mau retur")
    assert first.id == "PND-0001"
    assert second.id == "PND-0002"
    assert first.status == "open"
    assert first.created_at
    assert store.get("PND-0001") is not None
    assert store.get("PND-0001").category == "order_status"
    assert store.get("PND-9999") is None

    listed = store.list()
    assert [ticket.id for ticket in listed] == ["PND-0001", "PND-0002"]
    listed[0].status = "closed"
    assert store.get("PND-0001").status == "open"


def test_handoff_store_is_thread_safe() -> None:
    store = HandoffStore()
    ids: list[str] = []
    lock = threading.Lock()

    def worker(index: int) -> None:
        ticket = store.create(f"s{index}", "unknown", "reason", "message")
        with lock:
            ids.append(ticket.id)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(40)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(set(ids)) == 40
    assert sorted(ids) == [f"PND-{index:04d}" for index in range(1, 41)]
    assert store.count() == 40


def test_funnel_metrics_counts_and_rates() -> None:
    funnel = FunnelTracker()
    assert funnel.metrics() == {
        "sessions": 0,
        "questions": 0,
        "product_matches": 0,
        "checkout_links": 0,
        "handoffs": 0,
        "checkout_link_rate": 0.0,
        "handoff_rate": 0.0,
    }
    funnel.record("question_received", "s1")
    funnel.record("question_received", "s1")
    funnel.record("question_received", "s2")
    funnel.record("product_matched", "s1", product_ids=["classic-cotton-tee"])
    funnel.record("checkout_link_created", "s1", url="https://pandu-demo.myshopify.com/cart/900002:1")
    funnel.record("handoff_created", "s2", handoff_id="PND-0001")

    metrics = funnel.metrics()
    assert metrics["sessions"] == 2
    assert metrics["questions"] == 3
    assert metrics["product_matches"] == 1
    assert metrics["checkout_links"] == 1
    assert metrics["handoffs"] == 1
    assert metrics["checkout_link_rate"] == round(1 / 3, 4)
    assert metrics["handoff_rate"] == round(1 / 3, 4)
    assert len(funnel.events()) == 6


def test_funnel_is_thread_safe() -> None:
    funnel = FunnelTracker()

    def worker(index: int) -> None:
        for _ in range(10):
            funnel.record("question_received", f"s{index % 5}")

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    counts = funnel.counts()
    assert counts["questions"] == 100
    assert counts["sessions"] == 5
