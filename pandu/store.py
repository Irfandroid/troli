from __future__ import annotations

import os
import re
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock

from .models import Catalog, HandoffTicket, Product, SessionState, Variant
from .shopify_csv import load_products

DEFAULT_CSV_PATH = Path(__file__).resolve().parent.parent / "data" / "shopify-dummy-products.csv"
DEFAULT_SHOP_DOMAIN = "pandu-demo.myshopify.com"
STORE_NAME = "Demo Store"

FREE_SHIPPING_MIN = 7_500

CITY_ALIASES: dict[str, str] = {
    "jakarta": "Jakarta",
    "dki jakarta": "Jakarta",
    "jakarta selatan": "Jakarta",
    "jakarta barat": "Jakarta",
    "jakarta timur": "Jakarta",
    "jakarta utara": "Jakarta",
    "jakarta pusat": "Jakarta",
    "jaksel": "Jakarta",
    "jakbar": "Jakarta",
    "jaktim": "Jakarta",
    "jakut": "Jakarta",
    "jakpus": "Jakarta",
    "tangerang": "Tangerang",
    "tangerang selatan": "Tangerang",
    "tangsel": "Tangerang",
    "depok": "Depok",
    "bekasi": "Bekasi",
    "bogor": "Bogor",
    "bandung": "Bandung",
    "semarang": "Semarang",
    "yogyakarta": "Yogyakarta",
    "jogja": "Yogyakarta",
    "jogjakarta": "Yogyakarta",
    "yogya": "Yogyakarta",
    "surabaya": "Surabaya",
    "malang": "Malang",
    "medan": "Medan",
    "makassar": "Makassar",
    "ujung pandang": "Makassar",
    "denpasar": "Denpasar",
    "bali": "Denpasar",
    "palembang": "Palembang",
}

SUPPORTED_CITIES: list[str] = [
    "Jakarta",
    "Tangerang",
    "Depok",
    "Bekasi",
    "Bogor",
    "Bandung",
    "Semarang",
    "Yogyakarta",
    "Surabaya",
    "Malang",
    "Medan",
    "Makassar",
    "Denpasar",
    "Palembang",
]

SHIPPING_COSTS: dict[str, int] = {
    "jakarta": 150,
    "tangerang": 200,
    "depok": 200,
    "bekasi": 200,
    "bogor": 200,
    "bandung": 250,
    "semarang": 250,
    "yogyakarta": 250,
    "surabaya": 250,
    "malang": 250,
    "medan": 350,
    "makassar": 350,
    "denpasar": 350,
    "palembang": 350,
}

ZONE_ETA_DAYS: dict[str, int] = {
    "jakarta": 2,
    "tangerang": 2,
    "depok": 2,
    "bekasi": 2,
    "bogor": 2,
    "bandung": 3,
    "semarang": 3,
    "yogyakarta": 3,
    "surabaya": 3,
    "malang": 3,
    "medan": 5,
    "makassar": 5,
    "denpasar": 5,
    "palembang": 5,
}

SIZE_LETTERS = {"xs", "s", "m", "l", "xl", "xxl", "xxxl"}
SIZE_WORDS = SIZE_LETTERS | {"ukuran", "size", "sz", "uk"}

STOPWORDS: set[str] = {
    # Indonesian / English function words and filler
    "yang", "di", "ke", "dari", "untuk", "buat", "buatku", "saya", "aku", "ku", "kamu", "anda", "kita", "kami",
    "mau", "ingin", "pengen", "pingin", "pengin", "pen", "gak", "ga", "nggak", "ngga", "tidak", "enggak", "bukan",
    "tau", "tahu", "kalau", "kalo", "klo", "kl",
    "ada", "adakah", "apa", "apakah", "aja", "saja", "dong", "kak", "kakak", "min", "mimin", "admin", "mas", "mbak",
    "ya", "kah", "deh", "nih", "sih", "kok", "kan", "pun", "please", "tolong", "bantu", "bisa", "bisakah", "boleh",
    "berapakah", "berapa", "brp", "harganya", "harga", "price", "cost", "stok", "stock", "stoknya", "ready", "tersedia",
    "available", "sisa", "ukuran", "size", "sz", "warna", "color", "colour", "varian", "variant", "model", "tipe",
    "type", "jenis",
    "ongkir", "ongkirnya", "ongkos", "kirim", "kirimkan", "dikirim", "dikirimkan", "pengiriman", "shipping", "delivery",
    "kurir", "ekspedisi", "sampai", "estimasi", "hari", "lama", "gratis", "free",
    "checkout", "check", "out", "beli", "beliin", "pesan", "pesen", "order", "orderan", "cart", "keranjang", "bayar",
    "pembayaran", "ambil", "link", "checkoutnya",
    "cari", "nyari", "mencari", "search", "find", "looking", "for", "recommend", "rekomendasi", "jual", "jualan",
    "sells", "sell", "produk", "product", "barang", "item", "katalog", "catalog", "list", "pilihan", "koleksi",
    "collection",
    "the", "a", "an", "i", "me", "my", "your", "our", "want", "to", "buy", "purchase", "how", "much", "is", "are",
    "do", "you", "have", "has", "it", "this", "that", "of", "in", "on", "at", "and", "or", "with", "can", "could",
    "would", "what", "which", "show", "any",
    "ini", "itu", "nya", "punya", "dengan", "dan", "atau", "si", "sang", "para", "lagi", "udah", "sudah", "belum",
    "masih",
    "info", "informasi", "detail", "deskripsi", "spesifikasi", "tentang", "soal", "mohon", "tanya", "nanya",
    "bertanya", "pcs", "pc", "buah", "biji", "unit", "potong", "lembar", "pasang", "x", "qty", "jumlah", "sebanyak",
    "banyaknya", "banyak", "kasih", "lihat", "cek", "tengok",
    # greeting vocabulary (never a product term)
    "hai", "halo", "hallo", "hello", "hi", "hey", "pagi", "siang", "sore", "malam", "selamat", "assalamualaikum",
    "permisi", "tes", "test", "ping", "p", "bro", "sis", "semua", "kenapa", "gimana", "bagaimana", "donk",
}

CITY_FILLER: set[str] = {
    "kak", "kakak", "min", "mimin", "admin", "mas", "mbak", "bang", "bro", "sis", "ka", "ya", "dong", "donk", "deh",
    "nih", "sih", "aja", "saja", "mau", "ingin", "pingin", "pengen", "nya", "ini", "itu", "saya", "aku", "ku", "kamu",
    "anda", "buat", "untuk", "dengan", "dan", "atau", "yang", "di", "ke", "dari", "kota", "kabupaten", "kab",
    "kecamatan", "kelurahan", "provinsi", "prov", "gak", "ga", "nggak", "tidak", "tau", "tahu", "kalau", "kalo", "klo", "kl",
    "gratis", "free",
    "bisa", "bisakah", "berapa", "brp",
    "kapan", "estimasi", "hari", "ongkirnya", "ongkir", "ongkos", "kirim", "dikirim", "pengiriman", "tujuan", "sampai",
    "pakai", "pake", "via", "lewat", "kurir", "ekspedisi", "jne", "reg", "reguler", "express", "yes", "oke", "ok",
    "sip", "mohon", "tolong", "bantu", "produk", "barang", "item", "halo", "hai", "tanya", "nanya",
    "sekarang", "nanti", "besok", "kah", "kali", "yaa", "yah",
}

NON_CITY: set[str] = CITY_FILLER | {
    "rumah", "alamat", "kantor", "kos", "kontrakan", "apartemen", "apt", "sini", "situ", "sana", "mana", "luar",
    "negeri", "tempat", "toko", "gudang", "lingkungan", "dekat", "kampung", "jalan", "jl",
}

_COLOR_WORDS: set[str] = {
    "hitam", "putih", "merah", "biru", "hijau", "kuning", "pink", "ungu", "coklat", "cokelat",
    "abu", "oranye", "orange", "krem", "cream", "beige", "tosca", "maroon", "burgundy",
    "black", "white", "red", "blue", "green", "yellow", "brown", "grey", "gray", "navy",
    "khaki", "sage", "natural", "silver", "gold", "emas", "perak", "teal", "olive", "ivory",
    "violet", "purple", "magenta", "cyan", "pastel", "neon", "muda", "tua",
}

_SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
    ("tee", "tees", "tshirt", "tshirts", "shirt", "shirts", "kaos"),
    ("hoodie", "hoodies", "jaket"),
    ("apparel", "clothing", "clothes", "pakaian", "baju", "fashion"),
    ("mug", "mugs", "cangkir", "gelas"),
    ("tote", "totes", "bag", "bags", "tas"),
    ("bottle", "bottles", "botol", "tumbler", "minum"),
    ("earbud", "earbuds", "earphone", "earphones", "headphone", "headphones"),
    ("wallet", "wallets", "dompet"),
    ("candle", "candles", "lilin"),
    ("clock", "clocks", "jam", "dinding"),
    ("yoga", "mat", "mats", "matras", "tikar"),
    ("cotton", "katun"),
    ("canvas", "kanvas"),
    ("leather", "kulit"),
    ("steel", "stainless"),
)

PRODUCT_ALIASES: dict[str, tuple[str, ...]] = {
    term: tuple(other for other in group if other != term)
    for group in _SYNONYM_GROUPS
    for term in group
}

_PHRASE_FIXES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bt[\s-]?shirts?\b"), "kaos"),
    (re.compile(r"\btees\b"), "tee"),
]

_TOKEN_RE = re.compile(r"[a-z0-9]+")
MIN_SEARCH_SCORE = 3.0

STOPWORDS |= set(CITY_ALIASES)
STOPWORDS |= {word for alias in CITY_ALIASES for word in alias.split()}
STOPWORDS |= {city.lower() for city in SUPPORTED_CITIES}
STOPWORDS |= _COLOR_WORDS


def normalize_text(text: str) -> str:
    lowered = text.lower().replace("-", " ")
    for pattern, replacement in _PHRASE_FIXES:
        lowered = pattern.sub(replacement, lowered)
    return lowered


def canonical_city(raw: str) -> str | None:
    key = re.sub(r"\s+", " ", (raw or "").lower().strip())
    if not key:
        return None
    key = re.sub(r"^(kota|kabupaten|kab\.?)\s+", "", key)
    if key in CITY_ALIASES:
        return CITY_ALIASES[key]
    for alias in sorted(CITY_ALIASES, key=len, reverse=True):
        if re.search(rf"(?<![a-z]){re.escape(alias)}(?![a-z])", key):
            return CITY_ALIASES[alias]
    return None


class CatalogStore:
    def __init__(self, catalog: Catalog) -> None:
        self.catalog = catalog
        self._by_id = {product.id: product for product in catalog.products}
        self._variant_index: dict[str, tuple[Product, Variant]] = {
            variant.id: (product, variant) for product in catalog.products for variant in product.variants
        }
        self._index = {product.id: self._build_index(product) for product in catalog.products}

    @classmethod
    def load(cls, csv_path: Path | str | None = None, shop_domain: str | None = None) -> CatalogStore:
        path = Path(csv_path) if csv_path else DEFAULT_CSV_PATH
        products = load_products(path)
        resolved_domain = shop_domain if shop_domain is not None else os.environ.get("PANDU_SHOP_DOMAIN", "")
        domain = (resolved_domain or "").strip() or DEFAULT_SHOP_DOMAIN
        catalog = Catalog(
            store_name=STORE_NAME,
            shop_domain=domain,
            currency="USD",
            products=products,
        )
        return cls(catalog)

    @property
    def products(self) -> list[Product]:
        return list(self.catalog.products)

    @property
    def shop_domain(self) -> str:
        return self.catalog.shop_domain

    def get_product(self, product_id: str) -> Product | None:
        return self._by_id.get(product_id)

    def find_variant(self, variant_id: str) -> tuple[Product, Variant] | None:
        return self._variant_index.get(str(variant_id))

    def query_terms(self, text: str) -> list[str]:
        return [
            token
            for token in self._tokens(text)
            if token not in STOPWORDS and token not in SIZE_WORDS and not token.isdigit()
        ]

    def search(self, query: str, limit: int = 3) -> list[Product]:
        tokens = [
            token
            for token in self._tokens(query)
            if token not in STOPWORDS and token not in SIZE_WORDS and not token.isdigit()
        ]
        if not tokens:
            return []
        norm_query = normalize_text(query)
        scored = []
        for product in self.catalog.products:
            score = self._score(product, tokens, norm_query)
            if score > 0:
                scored.append((score, product))
        if not scored:
            return []
        scored.sort(key=lambda item: (-item[0], item[1].id))
        top = scored[0][0]
        if top < MIN_SEARCH_SCORE:
            return []
        cutoff = max(MIN_SEARCH_SCORE, top * 0.5)
        return [product for score, product in scored if score >= cutoff][:limit]

    @staticmethod
    def _tokens(text: str) -> list[str]:
        return _TOKEN_RE.findall(normalize_text(text))

    @staticmethod
    def _build_index(product: Product) -> dict[str, object]:
        title = normalize_text(product.title)
        desc = normalize_text(product.description)
        tag_tokens: set[str] = set()
        for tag in product.tags:
            lowered = normalize_text(tag).strip()
            if lowered:
                tag_tokens.add(lowered)
            tag_tokens.update(_TOKEN_RE.findall(lowered))
        vendor = normalize_text(product.vendor).strip()
        vendor_tokens = set(_TOKEN_RE.findall(vendor))
        if vendor:
            vendor_tokens.add(vendor)
        product_type = normalize_text(product.product_type).strip()
        type_tokens = set(_TOKEN_RE.findall(product_type))
        if product_type:
            type_tokens.add(product_type)
        option_tokens: set[str] = set()
        sku_tokens: set[str] = set()
        for variant in product.variants:
            option_value = normalize_text(variant.option_value).strip()
            if option_value and option_value != "default title":
                option_tokens.add(option_value)
                option_tokens.update(_TOKEN_RE.findall(option_value))
            sku = normalize_text(variant.sku).strip()
            if sku:
                sku_tokens.add(sku)
                sku_tokens.update(_TOKEN_RE.findall(sku))
        return {
            "id": normalize_text(product.id),
            "title": title,
            "title_tokens": set(_TOKEN_RE.findall(title)),
            "tags": tag_tokens,
            "vendor_tokens": vendor_tokens,
            "type_tokens": type_tokens,
            "option_tokens": option_tokens,
            "sku_tokens": sku_tokens,
            "desc_tokens": set(_TOKEN_RE.findall(desc)),
        }

    def _score(self, product: Product, tokens: list[str], norm_query: str) -> float:
        index = self._index[product.id]
        id_text = str(index["id"])
        title = str(index["title"])
        title_tokens = index["title_tokens"]
        field_tokens = (
            index["tags"]
            | index["vendor_tokens"]
            | index["type_tokens"]
            | index["option_tokens"]
            | index["sku_tokens"]
        )
        desc_tokens = index["desc_tokens"]

        score = 0.0
        if title and title in norm_query:
            score += 8.0
        if id_text and id_text in norm_query:
            score += 10.0
        for token in tokens:
            expansions = {token, *PRODUCT_ALIASES.get(token, ())}
            best = 0.0
            for term in expansions:
                in_title = term in title_tokens
                in_field = term in field_tokens
                if in_title and in_field:
                    best = max(best, 6.0)
                elif in_title or in_field:
                    best = max(best, 3.0)
                elif term in desc_tokens:
                    best = max(best, 1.0)
            score += best
        return score


class SessionStore:
    def __init__(self) -> None:
        self._lock = Lock()
        self._sessions: dict[str, SessionState] = {}

    def get(self, session_id: str) -> SessionState:
        with self._lock:
            state = self._sessions.get(session_id)
            if state is None:
                state = SessionState(session_id=session_id)
                self._sessions[session_id] = state
            return state.model_copy(deep=True)

    def update(self, session_id: str, **fields: object) -> SessionState:
        with self._lock:
            state = self._sessions.get(session_id) or SessionState(session_id=session_id)
            for key, value in fields.items():
                if key not in SessionState.model_fields:
                    raise KeyError(f"unknown session field: {key}")
                setattr(state, key, value)
            self._sessions[session_id] = state
            return state.model_copy(deep=True)

    def count(self) -> int:
        with self._lock:
            return len(self._sessions)


class HandoffStore:
    def __init__(self) -> None:
        self._lock = Lock()
        self._tickets: list[HandoffTicket] = []
        self._counter = 0

    def create(self, session_id: str, category: str, reason: str, message: str) -> HandoffTicket:
        with self._lock:
            self._counter += 1
            ticket = HandoffTicket(
                id=f"PND-{self._counter:04d}",
                session_id=session_id,
                category=category,
                reason=reason,
                message=message[:500],
                created_at=datetime.now(UTC).isoformat(timespec="seconds"),
            )
            self._tickets.append(ticket)
            return ticket.model_copy(deep=True)

    def list(self) -> list[HandoffTicket]:
        with self._lock:
            return [ticket.model_copy(deep=True) for ticket in self._tickets]

    def get(self, ticket_id: str) -> HandoffTicket | None:
        with self._lock:
            for ticket in self._tickets:
                if ticket.id == ticket_id:
                    return ticket.model_copy(deep=True)
        return None

    def count(self) -> int:
        with self._lock:
            return len(self._tickets)
