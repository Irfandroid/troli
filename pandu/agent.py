from __future__ import annotations

import time
import uuid
from collections.abc import Callable

from .funnel import FunnelTracker
from .models import (
    ChatMeta,
    ChatResponse,
    ProductCard,
    SessionState,
    ToolResult,
    Variant,
    format_money,
    variant_label,
)
from .planner import Plan, Planner
from .store import SUPPORTED_CITIES, SessionStore
from .tools import ToolBox, card_from_product

HANDOFF_REPLIES: dict[str, str] = {
    "prompt_injection": (
        "Maaf, aku cuma bisa bantu soal produk dan checkout di Demo Store, jadi permintaan itu nggak aku proses. "
        "Aku teruskan ke admin manusia ya. Tiket: {ticket_id}."
    ),
    "human_request": (
        "Baik, aku sambungkan ke admin manusia ya. Tiket: {ticket_id}. Admin akan membalas di chat ini."
    ),
    "order_status": (
        "Untuk cek status atau resi pesanan, aku sambungkan ke admin ya. Tiket: {ticket_id}. "
        "Siapkan nomor pesanan kalau ada."
    ),
    "refund_return": (
        "Untuk refund, retur, atau komplain, aku sambungkan ke tim admin ya. Tiket: {ticket_id}. "
        "Sertakan nomor pesanan dan foto produk kalau ada."
    ),
    "wholesale": (
        "Untuk grosir, reseller, atau kerja sama, aku sambungkan ke admin ya. Tiket: {ticket_id}. "
        "Tim kami akan bantu penawaran harga khusus."
    ),
    "unsupported_category": (
        "Maaf, produk atau kategori itu belum ada di katalog Demo Store. Aku teruskan ke admin untuk bantu cek. "
        "Tiket: {ticket_id}."
    ),
    "no_match": (
        "Maaf, aku belum menemukan produk yang cocok di katalog Demo Store. Aku teruskan ke admin ya. Tiket: {ticket_id}."
    ),
    "unknown": (
        "Maaf, aku belum paham pertanyaannya atau di luar cakupan produk dan checkout Demo Store. "
        "Aku teruskan ke admin ya. Tiket: {ticket_id}."
    ),
}

HANDOFF_REASONS: dict[str, str] = {
    "prompt_injection": "Pesan berisi prompt injection atau permintaan pesanan gratis di luar kebijakan.",
    "human_request": "Minta disambungkan ke admin manusia.",
    "order_status": "Minta cek status atau resi pesanan.",
    "refund_return": "Minta refund, retur, pembatalan, atau komplain.",
    "wholesale": "Minta pembelian grosir, reseller, atau kerja sama.",
    "unsupported_category": "Menanyakan kategori produk yang tidak dijual Demo Store.",
    "no_match": "Pencarian produk tidak menemukan hasil yang cocok dengan katalog.",
    "unknown": "Pertanyaan tidak dikenali atau di luar cakupan produk dan checkout.",
}

GREETING_REPLY = (
    "Halo! Aku Pandu dari Demo Store. Aku bisa bantu cari produk, cek harga dan stok, hitung ongkir, "
    "sampai bikin link checkout. Lagi cari produk apa?"
)

EMPTY_REPLY = 'Pesanmu kosong. Tulis produk yang kamu cari, misalnya "Classic Cotton Tee ukuran M".'


def _unique(items: list[str]) -> list[str]:
    seen: list[str] = []
    for item in items:
        if item not in seen:
            seen.append(item)
    return seen


def _prices_differ(product: ProductCard) -> bool:
    return len({variant.price_cents for variant in product.variants}) > 1


def _starting_price_text(product: ProductCard) -> str:
    if _prices_differ(product):
        return f"mulai {format_money(product.price_cents)}"
    return format_money(product.price_cents)


def _variant_price_text(variant: Variant) -> str:
    text = format_money(variant.price_cents)
    if variant.compare_at_price_cents is not None and variant.compare_at_price_cents > variant.price_cents:
        text += f" (harga coret {format_money(variant.compare_at_price_cents)})"
    return text


def _variant_option_text(variant: Variant, product: ProductCard) -> str:
    price = f" {format_money(variant.price_cents)}" if _prices_differ(product) else ""
    return f"{variant_label(variant)}{price} (stok {variant.stock})"


def _variant_stock_text(variant: Variant, product: ProductCard) -> str:
    price = f" {format_money(variant.price_cents)}" if _prices_differ(product) else ""
    return f"{variant_label(variant)}{price} (stok {variant.stock})"


def _variant_stock_line(variant: Variant, product: ProductCard) -> str:
    suffix = " (habis)" if variant.stock == 0 else ""
    price = f" (harga {format_money(variant.price_cents)})" if _prices_differ(product) else ""
    return f"- {variant_label(variant)}: stok {variant.stock}{suffix}{price}"


def _matches_size(variant: Variant, size: str) -> bool:
    return (
        variant.option_name.strip().lower() == "size"
        and variant.option_value.strip().upper() == size.strip().upper()
    )


def _matching_variants(product: ProductCard, size: str | None) -> list[Variant]:
    if size is None:
        return list(product.variants)
    return [variant for variant in product.variants if _matches_size(variant, size)]


def _pick_variant(
    product: ProductCard,
    plan: Plan,
    state: SessionState,
    *,
    use_last: bool = True,
) -> tuple[Variant | None, list[Variant], bool]:
    if not plan.size:
        if use_last and state.last_product_id == product.id and state.last_variant_id:
            for variant in product.variants:
                if variant.id == state.last_variant_id:
                    return variant, [variant], False
        if len(product.variants) == 1:
            return product.variants[0], [product.variants[0]], False
        return None, [], False
    candidates = _matching_variants(product, plan.size)
    if use_last and state.last_product_id == product.id and state.last_variant_id:
        for variant in candidates:
            if variant.id == state.last_variant_id:
                return variant, candidates, True
    if len(candidates) == 1:
        return candidates[0], candidates, True
    return None, candidates, True


class _Turn:
    def __init__(self, session_id: str, state: SessionState, message: str) -> None:
        self.session_id = session_id
        self.state = state
        self.message = message
        self.calls: list[str] = []
        self.products: list[ProductCard] = []
        self.checkout_url: str | None = None
        self.handoff_id: str | None = None


class PanduAgent:
    def __init__(
        self,
        tools: ToolBox,
        sessions: SessionStore,
        funnel: FunnelTracker,
        planner: Planner | None = None,
    ) -> None:
        self.tools = tools
        self.sessions = sessions
        self.funnel = funnel
        self.planner = planner or Planner(tools.catalog)

    def handle(self, session_id: str, message: str, city: str | None = None) -> ChatResponse:
        started = time.perf_counter()
        sid = (session_id or "").strip() or f"ses-{uuid.uuid4().hex[:12]}"
        trace_id = f"trc-{uuid.uuid4().hex[:12]}"
        state = self.sessions.get(sid)
        text = (message or "").strip()
        turn = _Turn(sid, state, text)
        if not text:
            reply = EMPTY_REPLY
            status, intent = "clarify", "unknown"
        else:
            plan = self.planner.plan(text, city)
            plan.intent = self._effective_intent(plan, state)
            if plan.city and plan.city_known:
                turn.state = self.sessions.update(sid, last_city=plan.city)
            reply, status, intent = self._dispatch(turn, plan)
        response = ChatResponse(
            session_id=sid,
            reply=reply,
            status=status,
            intent=intent,
            products=turn.products,
            checkout_url=turn.checkout_url,
            handoff_id=turn.handoff_id,
            trace_id=trace_id,
            meta=ChatMeta(
                tool_calls=list(turn.calls),
                latency_ms=round((time.perf_counter() - started) * 1000, 3),
            ),
        )
        self._record_funnel(turn, intent, status)
        return response

    def _effective_intent(self, plan: Plan, state: SessionState) -> str:
        pending = state.pending_intent
        if not pending:
            return plan.intent
        candidate = plan.intent == "unknown" or (plan.intent == "search" and plan.fallback)
        if not candidate:
            return plan.intent
        if pending == "shipping":
            if plan.city is not None or plan.has_product_match or not plan.explicit_product:
                return "shipping"
        elif pending in {"checkout", "stock"}:
            has_slot = plan.size is not None or plan.qty is not None
            if has_slot or (plan.explicit_product and plan.has_product_match):
                return pending
        elif pending == "price":
            if plan.explicit_product and plan.has_product_match:
                return "price"
        return plan.intent

    def _dispatch(self, turn: _Turn, plan: Plan) -> tuple[str, str, str]:
        if plan.intent in {"handoff", "unknown"}:
            return self._handle_handoff(turn, plan.handoff_category or "unknown", plan.handoff_reason)
        if plan.intent == "greeting":
            self._update_session(turn, pending_intent=None)
            return GREETING_REPLY, "answered", "greeting"
        if plan.intent == "search":
            return self._handle_search(turn, plan)
        if plan.intent == "price":
            return self._handle_price(turn, plan)
        if plan.intent == "stock":
            return self._handle_stock(turn, plan)
        if plan.intent == "shipping":
            return self._handle_shipping(turn, plan)
        return self._handle_checkout(turn, plan)

    def _call(self, turn: _Turn, name: str, fn: Callable[..., ToolResult], **kwargs: object) -> ToolResult:
        if name not in turn.calls:
            turn.calls.append(name)
        return fn(**kwargs)

    def _update_session(self, turn: _Turn, **fields: object) -> None:
        turn.state = self.sessions.update(turn.session_id, **fields)

    def _get_product(self, turn: _Turn, product_id: str) -> ProductCard | None:
        result = self._call(turn, "get_product", self.tools.get_product, product_id=product_id)
        if not result.ok or not result.data:
            return None
        return ProductCard.model_validate(result.data["product"])

    def _resolve_product(
        self,
        turn: _Turn,
        plan: Plan,
        *,
        allow_context: bool = True,
    ) -> tuple[ProductCard | None, list[ProductCard], str]:
        if plan.explicit_product:
            result = self._call(
                turn, "search_products", self.tools.search_products, query=plan.query, limit=3
            )
            matches = (
                [ProductCard.model_validate(card) for card in result.data.get("products", [])]
                if result.ok and result.data
                else []
            )
            if not matches:
                return None, [], "no_match"
            if len(matches) > 1:
                return None, matches, "ambiguous"
            product = self._get_product(turn, matches[0].id)
            if product is None:
                return None, [], "no_match"
            return product, [product], "ok"
        if allow_context and turn.state.last_product_id:
            product = self._get_product(turn, turn.state.last_product_id)
            if product is not None:
                return product, [product], "ok"
        return None, [], "no_context"

    @staticmethod
    def _context_updates(
        turn: _Turn,
        product: ProductCard,
        plan: Plan,
        chosen: Variant | None,
    ) -> dict[str, object]:
        same_product = turn.state.last_product_id == product.id
        updates: dict[str, object] = {"last_product_id": product.id}
        if not same_product:
            updates["last_variant_id"] = None
            updates["last_qty"] = None
        if chosen is not None:
            updates["last_variant_id"] = chosen.id
        elif plan.size or not same_product:
            updates["last_variant_id"] = None
        return updates

    def _handle_search(self, turn: _Turn, plan: Plan) -> tuple[str, str, str]:
        result = self._call(turn, "search_products", self.tools.search_products, query=plan.query, limit=3)
        if not result.ok or not result.data:
            error = result.error
            code = error.code if error else "error"
            return f"Maaf, pencarian katalog gagal ({code}). Coba lagi ya.", "clarify", "search"
        cards = [ProductCard.model_validate(card) for card in result.data.get("products", [])]
        if not cards and not self.tools.catalog.query_terms(plan.query):
            all_cards = [card_from_product(product) for product in self.tools.catalog.products]
            turn.products = all_cards
            lines = ["Produk Demo Store yang tersedia:"]
            lines += [f"- {card.title}: {_starting_price_text(card)}" for card in all_cards]
            lines.append("Mau cek detail produk yang mana?")
            self._update_session(
                turn,
                last_product_id=None,
                last_variant_id=None,
                last_qty=None,
                pending_intent=None,
            )
            return "\n".join(lines), "answered", "search"
        if not cards:
            return self._handle_handoff(
                turn, "no_match", "Pencarian produk tidak menemukan hasil yang cocok dengan katalog."
            )
        turn.products = cards
        if len(cards) == 1:
            product = cards[0]
            sizes = _unique(
                [
                    variant.option_value
                    for variant in product.variants
                    if variant.option_name.strip().lower() == "size"
                ]
            )
            chosen, candidates, _ = _pick_variant(product, plan, turn.state, use_last=False)
            lines = [
                f"Ketemu: {product.title} - {_starting_price_text(product)}.",
                product.description,
            ]
            if sizes:
                lines.append(f"Ukuran: {', '.join(sizes)}.")
            else:
                lines.append(f"Varian: {', '.join(_unique([variant_label(v) for v in product.variants]))}.")
            if _prices_differ(product):
                price_parts = [
                    f"{variant_label(variant)} {format_money(variant.price_cents)}"
                    for variant in product.variants
                ]
                lines.append("Harga: " + ", ".join(price_parts) + ".")
            if plan.size:
                if candidates:
                    lines.append(
                        "Varian: " + ", ".join(_variant_option_text(v, product) for v in candidates) + "."
                    )
                else:
                    options = ", ".join(_variant_option_text(v, product) for v in product.variants)
                    lines.append(f"Ukuran {plan.size} tidak tersedia. Varian yang ada: {options}.")
            lines.append("Mau cek stok, ongkir, atau langsung checkout?")
            updates = self._context_updates(turn, product, plan, chosen)
            updates["pending_intent"] = None
            self._update_session(turn, **updates)
            return "\n".join(lines), "answered", "search"
        lines = [f"Ada {len(cards)} produk yang cocok:"]
        for index, card in enumerate(cards, 1):
            lines.append(f"{index}. {card.title} - {_starting_price_text(card)}")
        lines.append("Mau yang mana? Sebut nama produknya ya.")
        self._update_session(
            turn,
            last_product_id=None,
            last_variant_id=None,
            last_qty=None,
            pending_intent=None,
        )
        return "\n".join(lines), "answered", "search"

    def _handle_price(self, turn: _Turn, plan: Plan) -> tuple[str, str, str]:
        product, matches, outcome = self._resolve_product(turn, plan)
        if outcome == "ambiguous":
            turn.products = matches
            lines = ["Ada beberapa produk yang cocok:"]
            lines += [f"- {card.title}: {_starting_price_text(card)}" for card in matches]
            lines.append("Sebut produk mana yang mau dicek detailnya ya.")
            self._update_session(
                turn,
                last_product_id=None,
                last_variant_id=None,
                last_qty=None,
                pending_intent="price",
            )
            return "\n".join(lines), "clarify", "price"
        if outcome == "no_match":
            return self._handle_handoff(
                turn, "unsupported_category", "Harga produk yang tidak ada di katalog ditanyakan."
            )
        if outcome == "no_context" or product is None:
            self._update_session(turn, pending_intent="price")
            return (
                "Produk mana yang mau dicek harganya? Sebut nama produknya, misalnya Classic Cotton Tee, "
                "Everyday Hoodie, atau Ceramic Coffee Mug.",
                "clarify",
                "price",
            )
        turn.products = [product]
        chosen, candidates, _ = _pick_variant(product, plan, turn.state, use_last=False)
        if plan.size and not candidates:
            options = ", ".join(_variant_option_text(v, product) for v in product.variants)
            reply = (
                f"Ukuran {plan.size} tidak tersedia untuk {product.title}. "
                f"Harga mulai {format_money(product.price_cents)}. Varian yang ada: {options}."
            )
            updates = self._context_updates(turn, product, plan, None)
            updates["pending_intent"] = "price"
            self._update_session(turn, **updates)
            return reply, "clarify", "price"
        if plan.size and chosen is None:
            options = ", ".join(_variant_option_text(v, product) for v in candidates)
            reply = (
                f"{product.title} ukuran {plan.size} ada beberapa varian: {options}. Mau yang mana?"
            )
            updates = self._context_updates(turn, product, plan, None)
            updates["pending_intent"] = "price"
            self._update_session(turn, **updates)
            return reply, "clarify", "price"
        if plan.size and chosen is not None:
            headline = (
                f"{product.title} ukuran {variant_label(chosen)} harganya {_variant_price_text(chosen)}."
            )
        elif chosen is not None:
            headline = f"{product.title} harganya {_variant_price_text(chosen)}."
        else:
            headline = f"{product.title} harganya mulai {format_money(product.price_cents)}."
        summary = ", ".join(_variant_stock_text(variant, product) for variant in product.variants)
        reply = f"{headline}\n{product.description}\nVarian: {summary}."
        updates = self._context_updates(turn, product, plan, chosen)
        updates["pending_intent"] = None
        self._update_session(turn, **updates)
        return reply, "answered", "price"

    def _handle_stock(self, turn: _Turn, plan: Plan) -> tuple[str, str, str]:
        product, matches, outcome = self._resolve_product(turn, plan)
        if outcome == "ambiguous":
            turn.products = matches
            lines = ["Produk mana yang mau dicek stoknya?"]
            lines += [f"- {card.title}" for card in matches]
            lines.append("Sebut nama produknya ya.")
            self._update_session(
                turn,
                last_product_id=None,
                last_variant_id=None,
                last_qty=None,
                pending_intent="stock",
            )
            return "\n".join(lines), "clarify", "stock"
        if outcome == "no_match":
            return self._handle_handoff(
                turn, "unsupported_category", "Cek stok untuk produk yang tidak ada di katalog."
            )
        if outcome == "no_context" or product is None:
            self._update_session(turn, pending_intent="stock")
            return (
                'Produk mana yang mau dicek stoknya? Sebut nama produknya, misalnya "stok Classic Cotton Tee ukuran M".',
                "clarify",
                "stock",
            )
        turn.products = [product]
        result = self._call(
            turn,
            "check_stock",
            self.tools.check_stock,
            product_id=product.id,
            size=plan.size,
        )
        if not result.ok or not result.data:
            error = result.error
            code = error.code if error else "error"
            message = error.message if error else ""
            return f"Maaf, cek stok gagal ({code}). {message}".strip(), "clarify", "stock"
        variants = [Variant.model_validate(item) for item in result.data.get("variants", [])]
        filtered = bool(plan.size)
        if filtered and not variants:
            ready = ", ".join(
                _variant_stock_text(v, product) for v in product.variants if v.stock > 0
            )
            reply = (
                f"Ukuran {plan.size} tidak tersedia untuk {product.title}. "
                f"Pilihan yang ready: {ready or 'belum ada'}."
            )
            updates = self._context_updates(turn, product, plan, None)
            updates["pending_intent"] = "stock"
            self._update_session(turn, **updates)
            return reply, "clarify", "stock"
        if filtered and len(variants) == 1:
            variant = variants[0]
            state_text = "ready" if variant.stock > 0 else "habis"
            reply = (
                f"{product.title} {variant_label(variant)}: stok {variant.stock} ({state_text}). "
                f"Harga {_variant_price_text(variant)}."
            )
            if variant.stock == 0:
                alternatives = [v for v in product.variants if v.stock > 0]
                if alternatives:
                    reply += " Pilihan yang ready: " + ", ".join(
                        _variant_stock_text(v, product) for v in alternatives
                    ) + "."
                else:
                    reply += " Semua varian sedang habis."
            updates = self._context_updates(turn, product, plan, variant)
            updates["pending_intent"] = None
            self._update_session(turn, **updates)
            return reply, "answered", "stock"
        header_price = (
            f"mulai {format_money(product.price_cents)}"
            if _prices_differ(product)
            else format_money(product.price_cents)
        )
        header = (
            f"Stok {product.title} untuk ukuran {plan.size} ({header_price}):"
            if filtered
            else f"Stok {product.title} ({header_price}):"
        )
        lines = [header] + [_variant_stock_line(v, product) for v in variants]
        chosen = product.variants[0] if len(product.variants) == 1 else None
        updates = self._context_updates(turn, product, plan, chosen)
        updates["pending_intent"] = None
        self._update_session(turn, **updates)
        return "\n".join(lines), "answered", "stock"

    def _handle_shipping(self, turn: _Turn, plan: Plan) -> tuple[str, str, str]:
        pending_shipping = turn.state.pending_intent == "shipping"
        qty_hint = plan.qty if plan.qty is not None and 1 <= plan.qty <= 5 else (
            turn.state.last_qty
            if pending_shipping and turn.state.last_qty is not None and 1 <= turn.state.last_qty <= 5
            else None
        )
        product, matches, outcome = self._resolve_product(turn, plan)
        if outcome == "no_match":
            return self._handle_handoff(
                turn, "no_match", "Ongkir untuk produk yang tidak ada di katalog ditanyakan."
            )
        if outcome == "ambiguous":
            turn.products = matches
            lines = ["Produk mana yang mau dihitung ongkirnya?"]
            lines += [f"- {card.title}" for card in matches]
            lines.append("Sebut nama produknya ya.")
            updates: dict[str, object] = {
                "last_product_id": None,
                "last_variant_id": None,
                "last_qty": None,
                "pending_intent": "shipping",
            }
            if qty_hint is not None:
                updates["last_qty"] = qty_hint
            if plan.city and plan.city_known:
                updates["last_city"] = plan.city
            self._update_session(turn, **updates)
            return "\n".join(lines), "clarify", "shipping"
        if outcome == "no_context" or product is None:
            pending_city = plan.city or turn.state.last_city
            if pending_city:
                quote = self._call(
                    turn, "shipping_quote", self.tools.shipping_quote, city=pending_city, subtotal_cents=0
                )
                if not quote.ok or not quote.data:
                    error = quote.error
                    code = error.code if error else "error"
                    self._update_session(turn, pending_intent="shipping")
                    if code == "city_not_supported":
                        reply = (
                            f"Maaf, pengiriman ke {pending_city} belum tersedia. Kota yang dilayani JNE REG: "
                            f"{', '.join(SUPPORTED_CITIES)}. Mau kirim ke kota mana?"
                        )
                    else:
                        reply = f"Maaf, cek ongkir gagal ({code}). Coba lagi ya."
                    return reply, "clarify", "shipping"
                canonical = str(quote.data.get("city", pending_city))
                self._update_session(turn, pending_intent="shipping", last_city=canonical)
                return (
                    f"Ongkir ke {canonical} untuk produk yang mana? Sebut nama produknya dulu ya.",
                    "clarify",
                    "shipping",
                )
            self._update_session(turn, pending_intent="shipping")
            return (
                "Ongkir ke kota mana dan untuk produk apa? Sebut nama produk dan kotanya ya.",
                "clarify",
                "shipping",
            )
        turn.products = [product]
        candidates = _matching_variants(product, plan.size) if plan.size else []
        if plan.size and not candidates:
            options = ", ".join(_variant_option_text(v, product) for v in product.variants)
            reply = (
                f"Ukuran {plan.size} tidak tersedia untuk {product.title}. "
                f"Varian yang ada: {options}."
            )
            updates = self._context_updates(turn, product, plan, None)
            updates["pending_intent"] = "shipping"
            if qty_hint is not None:
                updates["last_qty"] = qty_hint
            self._update_session(turn, **updates)
            return reply, "clarify", "shipping"
        city = plan.city or turn.state.last_city
        if not city:
            updates = self._context_updates(turn, product, plan, None)
            updates["pending_intent"] = "shipping"
            if qty_hint is not None:
                updates["last_qty"] = qty_hint
            self._update_session(turn, **updates)
            reply = (
                f"Mau dikirim ke kota mana untuk {product.title}? "
                f"Ongkir JNE REG tersedia untuk: {', '.join(SUPPORTED_CITIES)}."
            )
            return reply, "clarify", "shipping"
        same_product = turn.state.last_product_id == product.id
        variant, candidates, _ = _pick_variant(product, plan, turn.state, use_last=True)
        if plan.size and variant is None:
            options = ", ".join(_variant_option_text(v, product) for v in candidates)
            reply = (
                f"{product.title} ukuran {plan.size} ada beberapa varian: {options}. Mau yang mana?"
            )
            updates = self._context_updates(turn, product, plan, None)
            updates["pending_intent"] = "shipping"
            if qty_hint is not None:
                updates["last_qty"] = qty_hint
            self._update_session(turn, **updates)
            return reply, "clarify", "shipping"
        unit_price = variant.price_cents if variant is not None else product.price_cents
        qty = (
            plan.qty
            if plan.qty and plan.qty > 0
            else ((turn.state.last_qty or 1) if (same_product or pending_shipping) else 1)
        )
        subtotal = unit_price * qty
        result = self._call(
            turn, "shipping_quote", self.tools.shipping_quote, city=city, subtotal_cents=subtotal
        )
        updates = self._context_updates(turn, product, plan, variant)
        if not result.ok or not result.data:
            error = result.error
            code = error.code if error else "error"
            if code == "city_not_supported":
                reply = (
                    f"Maaf, pengiriman ke {city} belum tersedia. Kota yang dilayani JNE REG: "
                    f"{', '.join(SUPPORTED_CITIES)}. Mau kirim ke kota mana?"
                )
            else:
                reply = f"Maaf, cek ongkir gagal ({code}). Coba lagi ya."
            updates["pending_intent"] = "shipping"
            self._update_session(turn, **updates)
            return reply, "clarify", "shipping"
        data = result.data
        canonical = str(data["city"])
        cost = int(data["cost_cents"])
        free = bool(data["free_shipping"])
        eta = data["eta_days"]
        threshold = int(data["free_shipping_min_cents"])
        carrier = str(data["carrier"])
        title_text = product.title
        if (
            variant is not None
            and variant.option_name.strip().lower() == "size"
            and (plan.size or same_product)
        ):
            title_text = f"{product.title} {variant_label(variant)}"
        if free:
            reply = (
                f"Ongkir {carrier} ke {canonical}: $0 (gratis). Subtotal {qty}x {title_text} = "
                f"{format_money(subtotal)}, sudah memenuhi gratis ongkir minimal {format_money(threshold)}. "
                f"Estimasi {eta} hari."
            )
        else:
            reply = (
                f"Ongkir {carrier} ke {canonical}: {format_money(cost)}. Subtotal {qty}x {title_text} = "
                f"{format_money(subtotal)}. Estimasi {eta} hari. "
                f"Gratis ongkir mulai subtotal {format_money(threshold)}."
            )
        updates["pending_intent"] = None
        updates["last_city"] = canonical
        if qty > 0 and (plan.qty is not None or pending_shipping):
            updates["last_qty"] = qty
        self._update_session(turn, **updates)
        return reply, "answered", "shipping"

    def _handle_checkout(self, turn: _Turn, plan: Plan) -> tuple[str, str, str]:
        pending_checkout = turn.state.pending_intent == "checkout"
        qty_hint = plan.qty if plan.qty is not None and 1 <= plan.qty <= 5 else (
            turn.state.last_qty
            if pending_checkout and turn.state.last_qty is not None and 1 <= turn.state.last_qty <= 5
            else None
        )
        product, matches, outcome = self._resolve_product(turn, plan)
        if outcome == "ambiguous":
            turn.products = matches
            lines = ["Produk mana yang mau di-checkout?"]
            lines += [f"- {card.title}" for card in matches]
            lines.append("Sebut nama produknya ya.")
            updates: dict[str, object] = {
                "last_product_id": None,
                "last_variant_id": None,
                "last_qty": None,
                "pending_intent": "checkout",
            }
            if qty_hint is not None:
                updates["last_qty"] = qty_hint
            self._update_session(turn, **updates)
            return "\n".join(lines), "clarify", "checkout"
        if outcome == "no_match":
            return self._handle_handoff(
                turn, "unsupported_category", "Checkout untuk produk yang tidak ada di katalog."
            )
        if outcome == "no_context" or product is None:
            updates = {"pending_intent": "checkout"}
            if qty_hint is not None:
                updates["last_qty"] = qty_hint
            self._update_session(turn, **updates)
            return (
                'Mau checkout produk apa? Sebut nama produknya, misalnya "checkout Classic Cotton Tee ukuran M".',
                "clarify",
                "checkout",
            )
        turn.products = [product]
        variant, candidates, filtered = _pick_variant(product, plan, turn.state, use_last=True)
        if variant is None:
            options_all = ", ".join(_variant_option_text(v, product) for v in product.variants)
            if filtered and not candidates:
                reply = (
                    f"Ukuran {plan.size} tidak tersedia untuk {product.title}. "
                    f"Varian yang ada: {options_all}. Mau yang mana?"
                )
            elif filtered and len(candidates) > 1:
                options = ", ".join(_variant_option_text(v, product) for v in candidates)
                reply = (
                    f"{product.title} ukuran {plan.size} ada beberapa varian: {options}. Pilih ukurannya ya."
                )
            else:
                reply = f"Mau checkout {product.title} ukuran apa? Varian tersedia: {options_all}."
            updates = self._context_updates(turn, product, plan, None)
            updates["pending_intent"] = "checkout"
            if qty_hint is not None:
                updates["last_qty"] = qty_hint
            self._update_session(turn, **updates)
            return reply, "clarify", "checkout"
        same_product = turn.state.last_product_id == product.id
        qty = (
            plan.qty
            if plan.qty is not None
            else ((turn.state.last_qty or 1) if (same_product or pending_checkout) else 1)
        )
        result = self._call(
            turn, "create_checkout_link", self.tools.create_checkout_link, variant_id=variant.id, qty=qty
        )
        updates = self._context_updates(turn, product, plan, variant)
        if result.ok and result.data:
            data = result.data
            url = str(data["checkout_url"])
            subtotal = int(data["subtotal_cents"])
            unit = int(data["unit_price_cents"])
            qty_done = int(data["qty"])
            reply = (
                f"Link checkout {data['title']} {variant_label(variant)} x{qty_done}: "
                f"{format_money(unit)} x {qty_done} = {format_money(subtotal)}.\n{url}"
            )
            turn.checkout_url = url
            updates["pending_intent"] = None
            updates["last_qty"] = qty_done
            self._update_session(turn, **updates)
            return reply, "answered", "checkout"
        error = result.error
        code = error.code if error else "error"
        message = error.message if error else ""
        if code == "insufficient_stock":
            alternatives = [v for v in product.variants if v.stock > 0 and v.id != variant.id]
            alt_text = (
                ", ".join(_variant_stock_text(v, product) for v in alternatives)
                or "belum ada varian lain yang ready"
            )
            if variant.stock == 0:
                reply = (
                    f"Stok {product.title} {variant_label(variant)} 0 (habis), jadi link checkout "
                    f"tidak dibuat. Pilihan yang ready: {alt_text}."
                )
            else:
                reply = (
                    f"Stok {product.title} {variant_label(variant)} tinggal {variant.stock}, "
                    f"tidak cukup untuk {qty}. Link checkout tidak dibuat. "
                    f"Pilihan yang ready: {alt_text}."
                )
        elif code == "invalid_quantity":
            reply = (
                f"Jumlah {qty} tidak bisa diproses. Maksimal 5 pcs per checkout. "
                f"Stok {product.title} {variant_label(variant)}: {variant.stock}. Mau checkout berapa?"
            )
        else:
            reply = f"Maaf, link checkout gagal dibuat ({code}). {message}".strip()
        updates["pending_intent"] = "checkout"
        if code == "insufficient_stock":
            updates["last_qty"] = qty
        self._update_session(turn, **updates)
        if code == "insufficient_stock":
            return reply, "answered", "checkout"
        return reply, "clarify", "checkout"

    def _handle_handoff(
        self, turn: _Turn, category: str, reason: str | None = None
    ) -> tuple[str, str, str]:
        reason_text = reason or HANDOFF_REASONS.get(category, HANDOFF_REASONS["unknown"])
        result = self._call(
            turn,
            "create_handoff",
            self.tools.create_handoff,
            session_id=turn.session_id,
            category=category,
            reason=reason_text,
            message=turn.message[:500],
        )
        self._update_session(turn, pending_intent=None)
        if not result.ok or not result.data:
            error = result.error
            code = error.code if error else "error"
            return (
                f"Maaf, aku gagal membuat tiket ke admin ({code}). Coba kirim ulang pesannya ya.",
                "clarify",
                "handoff",
            )
        ticket_id = str(result.data["handoff_id"])
        turn.handoff_id = ticket_id
        template = HANDOFF_REPLIES.get(category, HANDOFF_REPLIES["unknown"])
        return template.format(ticket_id=ticket_id), "handoff", "handoff"

    def _record_funnel(self, turn: _Turn, intent: str, status: str) -> None:
        self.funnel.record("question_received", turn.session_id, intent=intent, status=status)
        if turn.products:
            self.funnel.record(
                "product_matched", turn.session_id, product_ids=[p.id for p in turn.products]
            )
        if turn.checkout_url:
            self.funnel.record("checkout_link_created", turn.session_id, url=turn.checkout_url)
        if turn.handoff_id:
            self.funnel.record("handoff_created", turn.session_id, handoff_id=turn.handoff_id)
