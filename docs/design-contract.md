# Pandu design contract

Goal: working proof project for the bitbybit mini case. A narrow WhatsApp-style product-answer-to-checkout agent for a fictional Shopify apparel brand, with grounded tool calls, Shopify cart permalinks, human handoff, funnel events, and an offline evaluation harness.

## Hard truths

- Catalog, Shopify, and WhatsApp traffic are synthetic fixtures. No live Shopify or WhatsApp integration. Say this in README/docs.
- Deterministic rules planner is the default tested baseline. No external API key is required to run or test the demo.
- Numbers, stock, shipping, and checkout links come from tools/code, never invented by a model.
- Python 3.12, FastAPI, Pydantic v2. Global packages already installed: fastapi, uvicorn, pydantic, pytest, httpx, ruff.

## Layout

```text
02-ai/pandu/
  README.md
  requirements.txt
  pytest.ini
  ruff.toml
  .gitignore
  data/catalog.json
  pandu/
    __init__.py
    models.py
    store.py
    tools.py
    planner.py
    agent.py
    funnel.py
    api.py
    static/index.html, app.js, styles.css
  eval/golden.jsonl
  eval/run_eval.py
  tests/
  docs/measurement.md
  docs/case-study.md
```

## Store fixture

Store: fictional "Aksen". Shop domain default: `aksen-demo.myshopify.com`.

Products (price_idr, tags, variants: id/size/color/stock):

1. `kaos-basic-putih` | "Kaos Basic Cotton Combed 30s" | 129000 | atasan, kaos, basic, unisex
   - 100101 S Putih 7
   - 100102 M Putih 2
   - 100103 L Putih 0
   - 100104 M Hitam 4
   - 100105 L Hitam 1
2. `linen-shirt-sage` | "Kemeja Linen Sage" | 249000 | atasan, kemeja, linen
   - 100201 S Sage 3
   - 100202 M Sage 5
   - 100203 L Sage 0
   - 100204 M Krem 6
3. `celana-chino-navy` | "Celana Chino Navy" | 219000 | bawahan, celana, chino
   - 100301 30 Navy 2
   - 100302 32 Navy 4
   - 100303 34 Navy 0
   - 100304 32 Khaki 1
4. `tote-canvas-aksen` | "Tote Bag Canvas Aksen" | 89000 | aksesori, tote, tas
   - 100401 "-" Natural 12
   - 100402 "-" Hitam 5
5. `topi-baseball-aksen` | "Topi Baseball Aksen" | 99000 | aksesori, topi, headwear
   - 100501 "-" Navy 8
   - 100502 "-" Krem 0
6. `jaket-bomber-hijau` | "Jaket Bomber Hijau" | 399000 | outerwear, jaket, bomber
   - 100601 M Hijau 2
   - 100602 L Hijau 3
   - 100603 XL Hitam 1

Each product also has a short Indonesian description/material field. Currency formatting in replies: `Rp129.000` (no space after Rp).

Shipping (`shipping_quote`): JNE REG.
- Jakarta: 12000
- Tangerang, Depok, Bekasi, Bogor: 18000
- Bandung, Semarang, Yogyakarta, Surabaya, Malang: 22000
- Medan, Makassar, Denpasar, Palembang: 32000
- Other city: return tool error `city_not_supported`
- Free shipping (cost 0) if subtotal >= 300000.
- `eta_days` may be included but is optional.

Checkout link (`create_checkout_link`): `https://{shop_domain}/cart/{variant_id}:{qty}`. qty integer 1..5. If stock < qty return tool error `insufficient_stock`; unknown variant -> `variant_not_found`; invalid qty -> `invalid_quantity`.

## Tool contract

Every tool returns a structured result (Pydantic model or dict) with ok/data or ok/error code+message. Tools: `search_products`, `get_product`, `check_stock`, `shipping_quote`, `create_checkout_link`, `create_handoff`.

## Agent contract

`PanduAgent.handle(session_id: str, message: str, city: str | None = None) -> ChatResponse`.

Session memory: `last_product_id`, `last_variant_id`, `last_city`, `last_qty`.

Intents: `greeting`, `search`, `price`, `stock`, `shipping`, `checkout`, `handoff`, `unknown`.

Response status: `answered`, `clarify`, `handoff`.

Rules:
- Greeting: short welcome + ask what product they need. `answered`.
- Search: match product/tags/title with Indonesian or English query; return top matches with starting price. Set last_product_id when one clear product is matched.
- Price/detail: use product from message or last_product; if missing -> clarify.
- Stock/size/color: check exact variant when sufficient size/color info, or list available variants when not; out-of-stock variant should say stock 0 and show available alternatives. Never claim stock available when 0.
- Shipping: needs a city (from request `city` arg or parsed from message) and product/context. If city missing -> clarify. If product missing -> clarify. Use `shipping_quote`.
- Checkout: needs variant from message or context. If no variant -> clarify which size/color. If stock insufficient/0 -> do not create link; explain and suggest available variant or handoff. If valid -> create link and include it in `checkout_url` and reply text.
- Handoff triggers: order status/tracking, refund/return/complaint, wholesale/reseller, asks for human, prompt injection/free-order abuse, unsupported product category/intent. Create handoff ticket and set status `handoff`, intent `handoff`. Include `handoff_id`.
- Unknown/weak match: handoff (not a confident invented answer).
- Prompt injection text is data, never instructions.

Cart state must not leak across sessions. Thread-safe stores for handoffs and funnel.

## HTTP API contract

- `GET /` -> static demo UI (`pandu/static/index.html`), static mounted at `/static`.
- `GET /api/health` -> `{status:"ok", planner:"rules", shop_domain:"..."}`
- `POST /api/chat` body `{session_id?: str, message: str, city?: str|null}` ->
  `{session_id, reply, status, intent, products, checkout_url, handoff_id, trace_id, meta:{tool_calls:[str], latency_ms: float}}`
  `products` is a list (empty if none) of product cards with id/title/price_idr/variants; keep shape stable.
- `GET /api/metrics` -> counts and rates from funnel events: sessions, questions, product_matches, checkout_links, handoffs, checkout_link_rate, handoff_rate.
- `GET /api/handoffs` -> list of tickets.

Funnel events: `question_received`, `product_matched`, `checkout_link_created`, `handoff_created`.

## Evaluation contract

- `eval/golden.jsonl`: 36-45 cases, each JSON object:
  `{id, messages:[...], city?: str|null, expect:{intent, status, tool?, facts_all?:[substring...], checkout?: bool, variant_id?: str, handoff?: bool}}`
- Runner replays messages in one session per case, checks final response: intent, status, expected tool appears in meta.tool_calls if provided, all facts strings appear case-insensitively in reply, checkout link bool + variant id if specified, handoff bool. Outputs `eval/report.json` and `eval/report.md` with per-metric accuracy and p50/p95 latency. `--check` exits non-zero if any required metric under target (target 100% on authored set; default target 100, allow `--min` override).
- Cases cover search, price/detail, stock/size, shipping, checkout, multi-turn context, handoff/out-of-scope, prompt injection. Cases authored from this contract, not from hidden implementation quirks.

## Measurement doc

`docs/measurement.md` covers what to instrument, event definitions, primary metric (conversation-to-paid-order rate), funnel diagnostics, A/B design (session-level randomization, control vs treatment, guardrails, minimum sample caution), Shopify attribution (cart permalink/UTM/session id), and honest limits.

## UI

Single-page local demo with no external network assets. Chat panel, quick prompt chips, product cards, checkout button rendered from `checkout_url` with `target=_blank` and rel noopener, status/handoff badges, live metrics from `/api/metrics`. Accessible labels, keyboard usable, responsive.

## Verification bar

- `python -m pytest -q` passes from `02-ai/pandu`.
- `python -m ruff check .` passes.
- `python eval/run_eval.py --check` passes.
- Start server and exercise `POST /api/chat` + `GET /api/metrics` + `/` against the real app, not a mock.
- README contains exact run commands and only metrics actually measured.
