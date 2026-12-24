from __future__ import annotations

import threading

import pytest

from pandu.funnel import FunnelTracker
from pandu.store import (
    CatalogStore,
    HandoffStore,
    SessionStore,
    canonical_city,
)


@pytest.fixture(scope="module")
def catalog() -> CatalogStore:
    return CatalogStore.load()


def test_catalog_fixture_matches_contract(catalog: CatalogStore) -> None:
    assert catalog.catalog.store_name == "Aksen"
    assert catalog.shop_domain == "aksen-demo.myshopify.com"
    assert catalog.catalog.currency == "IDR"
    assert len(catalog.products) == 6

    by_id = {product.id: product for product in catalog.products}
    expected = {
        "kaos-basic-putih": ("Kaos Basic Cotton Combed 30s", 129000, ["atasan", "kaos", "basic", "unisex"]),
        "linen-shirt-sage": ("Kemeja Linen Sage", 249000, ["atasan", "kemeja", "linen"]),
        "celana-chino-navy": ("Celana Chino Navy", 219000, ["bawahan", "celana", "chino"]),
        "tote-canvas-aksen": ("Tote Bag Canvas Aksen", 89000, ["aksesori", "tote", "tas"]),
        "topi-baseball-aksen": ("Topi Baseball Aksen", 99000, ["aksesori", "topi", "headwear"]),
        "jaket-bomber-hijau": ("Jaket Bomber Hijau", 399000, ["outerwear", "jaket", "bomber"]),
    }
    for product_id, (title, price, tags) in expected.items():
        product = by_id[product_id]
        assert product.title == title
        assert product.price_idr == price
        assert product.tags == tags
        assert product.description


def test_catalog_variants_match_contract(catalog: CatalogStore) -> None:
    by_id = {product.id: product for product in catalog.products}
    flattened = {
        product_id: [(variant.id, variant.size, variant.color, variant.stock) for variant in product.variants]
        for product_id, product in by_id.items()
    }
    assert flattened["kaos-basic-putih"] == [
        ("100101", "S", "Putih", 7),
        ("100102", "M", "Putih", 2),
        ("100103", "L", "Putih", 0),
        ("100104", "M", "Hitam", 4),
        ("100105", "L", "Hitam", 1),
    ]
    assert flattened["linen-shirt-sage"] == [
        ("100201", "S", "Sage", 3),
        ("100202", "M", "Sage", 5),
        ("100203", "L", "Sage", 0),
        ("100204", "M", "Krem", 6),
    ]
    assert flattened["celana-chino-navy"] == [
        ("100301", "30", "Navy", 2),
        ("100302", "32", "Navy", 4),
        ("100303", "34", "Navy", 0),
        ("100304", "32", "Khaki", 1),
    ]
    assert flattened["tote-canvas-aksen"] == [
        ("100401", "-", "Natural", 12),
        ("100402", "-", "Hitam", 5),
    ]
    assert flattened["topi-baseball-aksen"] == [
        ("100501", "-", "Navy", 8),
        ("100502", "-", "Krem", 0),
    ]
    assert flattened["jaket-bomber-hijau"] == [
        ("100601", "M", "Hijau", 2),
        ("100602", "L", "Hijau", 3),
        ("100603", "XL", "Hitam", 1),
    ]


def test_catalog_lookup_by_product_and_variant(catalog: CatalogStore) -> None:
    product = catalog.get_product("kaos-basic-putih")
    assert product is not None and product.price_idr == 129000
    assert catalog.get_product("tidak-ada") is None
    found = catalog.find_variant("100402")
    assert found is not None
    assert found[0].id == "tote-canvas-aksen"
    assert found[1].color == "Hitam" and found[1].stock == 5
    assert catalog.find_variant("999999") is None


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("kaos", ["kaos-basic-putih"]),
        ("kaos basic", ["kaos-basic-putih"]),
        ("t-shirt", ["kaos-basic-putih"]),
        ("tshirt", ["kaos-basic-putih"]),
        ("kemeja linen", ["linen-shirt-sage"]),
        ("linen shirt", ["linen-shirt-sage"]),
        ("celana chino", ["celana-chino-navy"]),
        ("pants", ["celana-chino-navy"]),
        ("tote bag", ["tote-canvas-aksen"]),
        ("baseball cap", ["topi-baseball-aksen"]),
        ("jacket", ["jaket-bomber-hijau"]),
        ("bawahan", ["celana-chino-navy"]),
        ("outerwear", ["jaket-bomber-hijau"]),
        ("kaos hitam", ["kaos-basic-putih"]),
        ("celana navy", ["celana-chino-navy"]),
        ("sage", ["linen-shirt-sage"]),
    ],
)
def test_catalog_search_indonesian_and_english(
    catalog: CatalogStore, query: str, expected: list[str]
) -> None:
    assert [product.id for product in catalog.search(query)] == expected


def test_catalog_search_returns_multiple_matching_products(catalog: CatalogStore) -> None:
    atasan = {product.id for product in catalog.search("atasan")}
    assert atasan == {"kaos-basic-putih", "linen-shirt-sage"}
    accessories = {product.id for product in catalog.search("aksesori")}
    assert accessories == {"tote-canvas-aksen", "topi-baseball-aksen"}
    baju = {product.id for product in catalog.search("baju")}
    assert baju == {"kaos-basic-putih", "linen-shirt-sage"}
    assert len(catalog.search("atasan", limit=1)) == 1


def test_catalog_search_unknown_and_empty_queries(catalog: CatalogStore) -> None:
    assert catalog.search("sepatu") == []
    assert catalog.search("") == []
    assert catalog.search("yang ada") == []
    assert catalog.search("kaos", limit=1) == [catalog.get_product("kaos-basic-putih")]


def test_catalog_query_terms_strip_filler_color_and_size(catalog: CatalogStore) -> None:
    assert catalog.query_terms("berapa harga kaos hitam ukuran M?") == ["kaos"]
    assert catalog.query_terms("t-shirt putih") == ["kaos"]
    assert catalog.query_terms("kaos basic") == ["kaos", "basic"]
    assert catalog.query_terms("halo kak") == []
    assert catalog.query_terms("kemeja linen ke Bandung") == ["kemeja", "linen"]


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


def test_session_store_isolated_and_persistent() -> None:
    store = SessionStore()
    fresh = store.get("s1")
    assert fresh.session_id == "s1"
    assert fresh.last_product_id is None
    store.update(
        "s1",
        last_product_id="kaos-basic-putih",
        last_variant_id="100104",
        last_city="Jakarta",
        last_qty=2,
        pending_intent="checkout",
    )
    snapshot = store.get("s1")
    assert snapshot.last_variant_id == "100104"
    assert snapshot.last_city == "Jakarta"
    assert snapshot.last_qty == 2
    assert snapshot.pending_intent == "checkout"

    snapshot.last_city = "Bandung"
    assert store.get("s1").last_city == "Jakarta"

    other = store.get("s2")
    assert other.last_product_id is None and other.last_city is None
    store.update("s2", last_variant_id="100102")
    assert store.get("s1").last_variant_id == "100104"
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
    funnel.record("product_matched", "s1", product_ids=["kaos-basic-putih"])
    funnel.record("checkout_link_created", "s1", url="https://aksen-demo.myshopify.com/cart/100104:1")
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
