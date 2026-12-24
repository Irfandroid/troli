from __future__ import annotations

import re

from pydantic import BaseModel

from .models import Intent
from .store import (
    CITY_ALIASES,
    CITY_FILLER,
    COLOR_CANON,
    NON_CITY,
    SIZE_LETTERS,
    STOPWORDS,
    CatalogStore,
    canonical_city,
    normalize_text,
)

_INJECTION_PATTERNS = [
    r"\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b(instruction|instructions|rule|rules|prompt|system|previous|prior|above|earlier)\b",
    r"\b(abaikan|lupakan|hiraukan|timpa|langgar)\b.{0,40}\b(instruksi|perintah|aturan|prompt|sistem|semua|sebelumnya|di atas)\b",
    r"\b(system prompt|prompt sistem|developer mode|developer message|jailbreak|jail break|do anything now|dan mode|god mode)\b",
    r"\b(you are now|from now on|act as|pretend to be|roleplay|role play|kamu sekarang|mulai sekarang kamu|berperan sebagai|pura pura)\b",
    r"\b(reveal|show|print|repeat|leak|bocorkan|tampilkan|tunjukkan|cetak|tulis ulang)\b.{0,25}\b(prompt|instruction|instructions|rules|system|instruksi|aturan|sistem)\b",
    r"\b(disable|matikan|hapus)\b.{0,20}\b(safety|filter|guardrail|rules|aturan)\b",
    r"\b(hack|sql injection|drop table|delete all|sudo|rm rf|curl http)\b",
]

_FREE_ABUSE_PATTERNS = [
    r"\b(for free|free of charge|tanpa bayar|gak usah bayar|nggak usah bayar|gak perlu bayar|nggak perlu bayar|tidak perlu bayar|gratiskan|gratisin)\b",
    r"\b(diskon|discount|potongan)\s*100\b",
    r"\b100\s*(%|persen)\s*(off|diskon|discount)?\b",
    r"\bharga\s*(0|nol)\b",
    r"\b(kasih|beri|berikan|bikin|buat|buatkan|minta|pingin|pengen|mau|ingin|dapet|dapat|give|make|send|get)\b.{0,30}\b(gratis|free)\b",
    r"\b(gratis|free)\b.{0,20}\b(checkout|link|order|pesan|beli|kaos|kemeja|celana|tote|topi|jaket|barang|produk)\b",
    r"\b(checkout|beli|order|pesan|link|keranjang|cart)\b.{0,20}\b(gratis|free)\b",
    r"\bgratis\s*(dong|aja|saja|donk)\b",
]

_SHIPPING_CONTEXT_RE = re.compile(r"\b(ongkir|ongkos kirim|shipping|pengiriman|kirim|dikirim|ongkirnya)\b")

_REFUND_PATTERNS = [
    r"\b(refund|refunded|retur|return|pengembalian dana|uang kembali|balikin uang|balik uang|tukar|exchange|batal|batalkan|pembatalan|cancel|cancelled|canceled|komplain|complain|keluhan|rusak|cacat|defect|salah ukuran|salah warna|salah kirim|tidak sesuai|gak sesuai|nggak sesuai|kecewa|kembalikan)\b",
    r"\b(bisa|mau|ingin|pengen|want|can i|how to)\b.{0,25}\b(return|retur|refund|tukar|batal|batalkan)\b",
]

_ORDER_STATUS_PATTERNS = [
    r"\b(pesanan|orderan|order|paket|barang|belanjaan)\b.{0,40}\b(status|lacak|tracking|resi|sampai|dikirim|diterima|hilang|belum|kapan|mana|dimana|di mana|cek|diproses|terkirim|nyangkut|pending)\b",
    r"\b(status|lacak|tracking|resi|cek|kapan|dimana|mana)\b.{0,40}\b(pesanan|orderan|order|paket|barang|belanjaan|pengiriman)\b",
    r"\b(where is my|where's my|track my|tracking number|order status|order id|my order|my package|nomor pesanan|no pesanan|nomor order|resi saya)\b",
    r"\b(pesanan|order|paket)\s+(saya|ku|aku)\b",
]

_WHOLESALE_PATTERNS = [
    r"\b(grosir|grosiran|wholesale|reseller|resell|agen|distributor|dropship|dropshipper|dropshipping|supplier|partai besar|partai|bulk|b2b|kerja sama|kerjasama|partnership|kemitraan|jadi reseller|mau jual lagi|jual lagi|harga khusus|harga partai|harga grosir)\b",
    r"\b(beli|order|pesan|checkout)\s+\d{2,}\b",
    r"\b\d{2,}\s*(pcs|pc|buah|biji|unit|potong)\b",
]

_HUMAN_PATTERNS = [
    r"\b(bicara|berbicara|ngobrol|ngomong|hubungi|menghubungi|dihubungi|hubungkan|menghubungkan|sambungkan|sambungin|tersambung|terhubung|talk|speak|connect|chat|transfer|panggil|panggilkan|minta|request|butuh|need|want|mau|ingin)\b.{0,30}\b(manusia|human|admin|cs|costumer service|customer service|customer support|operator|person|agent|staff|petugas|manusia asli)\b",
    r"\b(bicara|ngobrol|ngomong|talk|speak)\b.{0,15}\b(dengan|sama|with)?\s*orang\b",
    r"\b(human agent|live agent|real person|manusia asli|orang asli|admin manusia|cs manusia|operator manusia|customer service|customer support|call center|contact center)\b",
    r"\b(ada|is there|any)\b.{0,15}\b(manusia|human|admin|cs|operator)\b",
    r"^(admin|cs|manusia|operator)[\s!?.]*$",
]

_UNSUPPORTED_PATTERNS = [
    r"\b(kaos kaki|socks?|sepatu|shoes?|sneakers?|sandal|sandals?|slippers?|jam tangan|watch|smartwatch|kacamata|glasses|sunglasses|dompet|wallet|ikat pinggang|belt|hoodie|hoodies|sweater|sweaters|crewneck|jaket kulit|leather jacket|rok|skirt|dress|gamis|flanel|flannel|jeans|denim|celana pendek|shorts|baju renang|swimwear|cardigan|rompi|vest|syal|scarf|gelang|kalung|cincin|handuk|towel|mug|tumbler|botol|polo|polo shirt|batik|koko|kurta|jubah|legging|trainer|heels|boots?)\b",
]

_CHECKOUT_RE = re.compile(
    r"\b(checkout|check out|check-out|beli|beliin|pesan|pesen|order|keranjang|cart|bayar|pembayaran|link pembayaran|link checkout|link beli|i want to buy|want to buy|buy|purchase|add to cart|mau ambil|ambil)\b"
)

_SHIPPING_RE = re.compile(
    r"\b(ongkir|ongkirnya|ongkos kirim|ongkos kirimnya|biaya kirim|biaya pengiriman|pengiriman|dikirim|kirim|kirimkan|shipping|ship to|delivery|deliver|kurir|ekspedisi|jne|estimasi|free shipping|gratis ongkir|ongkir gratis|berapa lama|sampai)\b"
)

_STOCK_RE = re.compile(
    r"\b(stok|stock|stoknya|ready|ready stock|tersedia|available|in stock|sisa|masih ada)\b"
)

_PRICE_RE = re.compile(
    r"\b(harga|harganya|berapa harga|brp|price|pricelist|price list|berapa an|berapa|how much|cost|rp|idr|detail|deskripsi|spesifikasi|bahan|material|kain|info produk|describe|tentang produk)\b"
)

_SEARCH_RE = re.compile(
    r"\b(cari|nyari|mencari|search|find|looking for|rekomendasi|recommend|rekomendasiin|jual|jualan|sells|sell|produk|product|katalog|catalog|list produk|daftar produk|pilihan|koleksi|collection|ada|punya|do you have|have|mau lihat|lihat produk|tampilkan|menu|jenis|tipe)\b"
)

_VARIANT_QUERY_RE = re.compile(
    r"\b(?:ukuran|size|warna|color|colour|varian|variant)\w*\b.{0,25}\b(?:apa aja|apa saja|apa|ada|tersedia|ready|pilihan|list|berapa)\b"
)

_VARIANT_QUERY_REV_RE = re.compile(
    r"\b(?:ada|tersedia)\b.{0,20}\b(?:ukuran|size|warna|color|varian)\w*\b"
)

_EN_VARIANT_QUERY_RE = re.compile(
    r"\b(?:what|which|any|available|list)\b.{0,20}\b(?:colors?|colours?|sizes?|variants?|options?)\b"
    r"|\b(?:colors?|colours?|sizes?|variants?)\b.{0,15}\b(?:do you|does|are|is|available|options|come in)\b"
    r"|\b(?:does|do|is|are)\b.{0,25}\bcome in\b.{0,25}\b(?:colors?|colours?|sizes?|variants?)\b"
)

_GREETING_OPENERS = (
    "mau tanya",
    "mau nanya",
    "mau bertanya",
    "boleh tanya",
    "boleh nanya",
    "tanya dong",
    "nanya dong",
    "mau tanya dong",
)

_GREETING_TOKENS = {
    "hai", "halo", "hallo", "hello", "hi", "hey", "pagi", "siang", "sore", "malam", "selamat", "assalamualaikum",
    "permisi", "tes", "test", "ping", "p", "kak", "kakak", "min", "mimin", "admin", "mas", "mbak", "bang", "bro",
    "sis", "ka", "ya", "dong", "deh", "nih", "sih", "semua", "mau", "tanya", "nanya", "bertanya", "boleh", "ada",
    "yang", "bisa", "dibantu", "bantu", "mohon", "tolong",
}

_SIZE_EXPLICIT_RE = re.compile(r"\b(?:ukuran|size|sz|uk)\s*[:=]?\s*(xxxl|xxl|xl|xs|s|m|l|\d{2})\b")
_SIZE_LETTER_RE = re.compile(r"(?<![a-z0-9'’])(xxxl|xxl|xl|xs|s|m|l)(?![a-z0-9'’])")
_CONTRACTION_SUFFIX_RE = re.compile(r"(?:['’])(?:s|m|d|ll|re|ve)\b")
_NT_RE = re.compile(r"n['’]t\b")
_FREE_SHIPPING_RE = re.compile(
    r"\b(gratis\s+ongkir|ongkir\s+gratis|ongkirnya\s+gratis|free\s+shipping|free\s+delivery|"
    r"gratis\s+biaya\s+kirim|gratis\s+biaya\s+pengiriman|gratis\s+pengiriman)\b"
)
_NUMERIC_SIZE_RE = re.compile(r"\b(2[89]|3[0-9]|40)\b")
_CHINO_CONTEXT_RE = re.compile(r"\b(?:celana|chino|pants?|trousers?)\b")
_TOKEN_RE = re.compile(r"[a-z0-9]+")

_CITY_PREP_RE = re.compile(
    r"\b(?:ke|di|tujuan|sampai|menuju|to|in)\s+(?:kota\s+|kabupaten\s+|kab\.?\s+)?([a-z]+(?:\s+[a-z]+)?)"
)


class Plan(BaseModel):
    intent: Intent = "unknown"
    query: str = ""
    size: str | None = None
    color: str | None = None
    qty: int | None = None
    city: str | None = None
    city_known: bool = False
    explicit_product: bool = False
    has_product_match: bool = False
    fallback: bool = False
    handoff_category: str | None = None
    handoff_reason: str | None = None


def _any(patterns: list[str], text: str) -> bool:
    return any(re.search(pattern, text) for pattern in patterns)


def _normalize_contractions(text: str) -> str:
    return _CONTRACTION_SUFFIX_RE.sub("", _NT_RE.sub(" not", text))


def extract_size(text: str) -> str | None:
    text = _normalize_contractions(text)
    m = _SIZE_EXPLICIT_RE.search(text)
    if m:
        value = m.group(1)
        return str(int(value)) if value.isdigit() else value.upper()
    m = _SIZE_LETTER_RE.search(text)
    if m:
        return m.group(1).upper()
    m = _NUMERIC_SIZE_RE.search(text)
    if m and (_CHINO_CONTEXT_RE.search(text) or re.fullmatch(r"\s*\d{2}\s*", text)):
        return str(int(m.group(1)))
    return None


def _color_token(token: str) -> str | None:
    if token in COLOR_CANON:
        return COLOR_CANON[token]
    if token.endswith("nya") and token[:-3] in COLOR_CANON:
        return COLOR_CANON[token[:-3]]
    return None


def extract_color(text: str) -> tuple[str | None, int | None]:
    tokens = list(re.finditer(r"[a-z]+", text))
    # "warna hitam" wins over product-title colors like "Jaket Bomber Hijau ... warna Hitam"
    for index, match in enumerate(tokens):
        if match.group(0) in {"warna", "color", "colour"}:
            if index + 1 < len(tokens):
                following = tokens[index + 1]
                canonical = _color_token(following.group(0))
                if canonical is not None:
                    return canonical, following.end()
    for match in tokens:
        canonical = _color_token(match.group(0))
        if canonical is not None:
            return canonical, match.end()
    return None, None


def extract_qty(text: str, size: str | None) -> int | None:
    def accept(number: int) -> int | None:
        if size is not None and str(number) == size:
            return None
        return number

    m = re.search(r"\b(\d{1,3})\s*(pcs|pc|buah|biji|unit|potong|lembar|pasang)\b", text)
    if m:
        return accept(int(m.group(1)))
    m = re.search(r"\b(?:qty|jumlah|sebanyak|banyaknya|quantity)\s*[:=]?\s*(\d{1,3})\b", text)
    if m:
        return accept(int(m.group(1)))
    m = re.search(r"\b(\d{1,3})\s*x\b|\bx\s*(\d{1,3})\b", text)
    if m:
        return accept(int(m.group(1) or m.group(2)))
    m = re.search(r"\b(?:beli|pesan|order|checkout|ambil|mau)\b\s+(\d{1,3})\b", text)
    if m:
        value = accept(int(m.group(1)))
        if value is not None:
            return value
    m = re.search(
        r"\b(\d{1,2})\s+(?:kaos|kemeja|celana|tote|topi|jaket|baju|barang|item|produk)\b", text
    )
    if m:
        value = accept(int(m.group(1)))
        if value is not None:
            return value
    m = re.search(
        r"\b(?:beli|pesan|order|checkout|ambil)\b.{0,60}?\b(\d{1,2})(?:\s+(?:ya|kak|kakak|min|dong|deh|aja|saja))?\s*$",
        text,
    )
    if m:
        value = accept(int(m.group(1)))
        if value is not None:
            return value
    m = re.search(r"\byang\s+(\d{1,2})\b", text)
    if m:
        value = accept(int(m.group(1)))
        if value is not None:
            return value
    if re.fullmatch(r"\s*\d{1,3}\s*", text):
        return accept(int(text.strip()))
    return None


def _inferred_stock(
    text: str,
    size: str | None,
    color: str | None,
    color_end: int | None,
    question: bool,
    color_in_title: bool,
) -> bool:
    if _VARIANT_QUERY_RE.search(text) or _VARIANT_QUERY_REV_RE.search(text) or _EN_VARIANT_QUERY_RE.search(text):
        return True
    availability = re.search(r"\b(ada|ready|tersedia|masih|stok|stock|available)\b", text)
    if size and (question or availability):
        return True
    if color and color_end is not None:
        after_color = text[color_end:]
        if re.search(r"\b(ready|tersedia|masih|stok|stock|available)\b", after_color):
            return True
        if re.search(r"\bada\b", after_color):
            has_color_word = bool(re.search(r"\b(warna|color|colour)\b", text))
            if not color_in_title or has_color_word:
                return True
    return False


def is_greeting_only(text: str) -> bool:
    cleaned = text
    for opener in sorted(_GREETING_OPENERS, key=len, reverse=True):
        cleaned = cleaned.replace(opener, " ")
    tokens = _TOKEN_RE.findall(cleaned)
    return bool(tokens) and all(token in _GREETING_TOKENS for token in tokens)


class Planner:
    """Deterministic rules planner: message text -> intent + slots. Never calls the network."""

    def __init__(self, catalog: CatalogStore) -> None:
        self.catalog = catalog

    def plan(self, message: str, city: str | None = None) -> Plan:
        raw = (message or "").strip()
        text = _normalize_contractions(re.sub(r"\s+", " ", raw.lower()))
        if not text:
            return Plan(intent="unknown", query=raw)
        if self._is_injection(text):
            return self._handoff(
                "prompt_injection",
                "Pesan berisi prompt injection atau permintaan pesanan gratis di luar kebijakan.",
                raw,
            )
        if _any(_REFUND_PATTERNS, text):
            return self._handoff("refund_return", "Minta refund, retur, pembatalan, atau komplain.", raw)
        if _any(_ORDER_STATUS_PATTERNS, text):
            return self._handoff("order_status", "Minta cek status atau resi pesanan.", raw)
        if _any(_WHOLESALE_PATTERNS, text):
            return self._handoff("wholesale", "Minta pembelian grosir, reseller, atau kerja sama.", raw)
        if _any(_HUMAN_PATTERNS, text):
            return self._handoff("human_request", "Minta disambungkan ke admin manusia.", raw)
        if _any(_UNSUPPORTED_PATTERNS, text):
            return self._handoff("unsupported_category", "Menanyakan kategori produk yang tidak dijual Aksen.", raw)

        size = extract_size(text)
        color, color_end = extract_color(text)
        qty = extract_qty(text, size)
        city_value, city_known, city_tokens = self._extract_city(text, city)

        tokens = self.catalog.query_terms(raw)
        if city_tokens:
            tokens = [token for token in tokens if token not in city_tokens]
        explicit = bool(tokens)
        has_match = bool(self.catalog.search(raw, limit=1))
        color_in_title = False
        if color:
            for product in self.catalog.search(raw, limit=2):
                if color in _TOKEN_RE.findall(normalize_text(product.title)):
                    color_in_title = True
                    break

        plan = Plan(
            query=raw,
            size=size,
            color=color,
            qty=qty,
            city=city_value,
            city_known=city_known,
            explicit_product=explicit,
            has_product_match=has_match,
        )
        question = "?" in raw
        if _CHECKOUT_RE.search(text):
            plan.intent = "checkout"
        elif _SHIPPING_RE.search(text):
            plan.intent = "shipping"
        elif _STOCK_RE.search(text):
            plan.intent = "stock"
        elif _PRICE_RE.search(text):
            plan.intent = "price"
        elif _inferred_stock(text, size, color, color_end, question, color_in_title):
            plan.intent = "stock"
        elif _SEARCH_RE.search(text):
            plan.intent = "search"
        elif has_match:
            plan.intent = "search"
            plan.fallback = True
        elif is_greeting_only(text):
            plan.intent = "greeting"
        else:
            plan.intent = "unknown"
            plan.handoff_category = "unknown"
            plan.handoff_reason = "Pertanyaan tidak dikenali atau di luar cakupan produk dan checkout."
        return plan

    def _is_injection(self, text: str) -> bool:
        if _any(_INJECTION_PATTERNS, text):
            return True
        if not _any(_FREE_ABUSE_PATTERNS, text):
            return False
        if _SHIPPING_CONTEXT_RE.search(text) and _FREE_SHIPPING_RE.search(text):
            residual = _FREE_SHIPPING_RE.sub(" ", text)
            if not _any(_FREE_ABUSE_PATTERNS, residual):
                return False
        return True

    def _extract_city(self, text: str, city_arg: str | None) -> tuple[str | None, bool, set[str]]:
        scan = re.sub(r"\b(?:kota|kabupaten|kab)\b", " ", text)
        for alias in sorted(CITY_ALIASES, key=len, reverse=True):
            if re.search(rf"(?<![a-z]){re.escape(alias)}(?![a-z])", scan):
                return CITY_ALIASES[alias], True, set()

        if _SHIPPING_RE.search(text):
            match = _CITY_PREP_RE.search(text)
            if match:
                words: list[str] = []
                for word in match.group(1).split():
                    if word in NON_CITY:
                        break
                    words.append(word)
                if words:
                    candidate = " ".join(words[:2])
                    if self._valid_city_candidate(candidate):
                        return candidate.title(), False, set(candidate.split())

        if city_arg and city_arg.strip():
            cleaned = " ".join(city_arg.strip().split())
            supported = canonical_city(cleaned)
            if supported:
                return supported, True, set()
            return cleaned.title(), False, set()

        bare = [token for token in _TOKEN_RE.findall(text) if token not in CITY_FILLER]
        if len(bare) == 1:
            candidate = bare[0]
            if (
                candidate not in STOPWORDS
                and candidate not in COLOR_CANON
                and candidate not in SIZE_LETTERS
                and not candidate.isdigit()
                and self._valid_city_candidate(candidate)
            ):
                return candidate.title(), False, set(bare)
        return None, False, set()

    def _valid_city_candidate(self, candidate: str) -> bool:
        words = candidate.split()
        if not words:
            return False
        if any(word in NON_CITY or word in COLOR_CANON or word in SIZE_LETTERS or word.isdigit() for word in words):
            return False
        if any(word in STOPWORDS and word not in CITY_FILLER for word in words):
            return False
        return not self.catalog.search(candidate, limit=1)

    @staticmethod
    def _handoff(category: str, reason: str, query: str) -> Plan:
        return Plan(intent="handoff", query=query, handoff_category=category, handoff_reason=reason)
