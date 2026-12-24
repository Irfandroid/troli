# Product

Pandu is a narrow WhatsApp-style product-answer-to-checkout agent for a synthetic Shopify catalog, **Demo Store**. It answers catalog questions from grounded tools, turns a valid variant request into a Shopify cart permalink, and hands everything outside that path to a human. The catalog is loaded at runtime from `data/shopify-dummy-products.csv`: 10 products, 14 variants, USD pricing.

## Platform

Web demo: a local FastAPI service and a single-page browser UI. The `POST /api/chat` contract accepts a WhatsApp-style message, session ID, and optional city; no live WhatsApp or Shopify connection exists.

## Stack

Python 3.12, FastAPI, Pydantic v2, vanilla JavaScript/CSS, pytest, httpx, and ruff. The default planner is deterministic rules with no external model API, so the demo and tests run without a key. Catalog CSV parsing happens at startup; sessions, handoff tickets, and funnel events are held in memory.

## Users

- Shoppers asking product questions in a WhatsApp-style chat: price, available sizes, stock, shipping cost, and how to check out.
- Store support or operations staff who receive handoffs for order status, refunds, wholesale, complaints, or questions the agent should not answer.

The build uses synthetic traffic. It has no real customers, live conversations, or production support queue.

## Product Purpose

Close the gap between a product question and a checkout without letting the agent invent facts. Success in the demo means the reply uses catalog and tool data, the checkout link exists only for an in-stock variant and valid quantity, and requests outside catalog selling become a traceable handoff ticket.

## Positioning

Pandu is a bounded selling assistant, not a general customer-service chatbot. Numbers, stock, shipping, and URLs come from validated tools. Deterministic rules choose the intent and slots; the agent has no license to guess. The safest answer to an unsupported question is a human handoff, not a confident paragraph.

## Operating Context

Single-process local demo. A shopper opens the page, sends a message, and may continue in the same session so follow-ups can use the last product, variant, city, or quantity. Every turn emits funnel events; `GET /api/metrics` reports counts and event ratios from process memory. The offline evaluation replays 42 authored cases through a fresh FastAPI `TestClient` app and writes `eval/report.json` and `eval/report.md`.

## Catalog and Data Source

- Source: `data/shopify-dummy-products.csv`, a Shopify dummy product CSV from <https://shopproductscraper.com/pages/shopify-dummy-product-csv>.
- Size: 10 products, 14 variants across Apparel, Drinkware, Bags, Electronics, Accessories, Home Decor, and Fitness.
- Importer (`pandu/shopify_csv.py`): validates required columns, groups rows by `Handle`, strips HTML from `Body (HTML)`, parses tags, vendor, `Type`, stock, USD price, and optional compare-at price; raises `ShopifyCSVError` on malformed rows or missing columns.
- Currency: USD cents; replies format as `$19.99`. Product `price_cents` is the minimum variant price.
- Variant pricing: Classic Cotton Tee S/M $19.99, L $21.99; Everyday Hoodie S/M $39.99, L $42.99. Compare-at prices are parsed and shown as "harga coret" when higher.
- Single-variant products: `Option1 Name = Title`, `Option1 Value = Default Title`; displayed as Default and auto-selected without asking for a size.
- Multi-variant products (tee, hoodie): `Option1 Name = Size`; checkout requires a size.
- Variant IDs: the CSV has no `Variant ID` column, so the importer assigns synthetic numeric string IDs `900001`–`900014` in file order. Demo-only; stable only while row order is unchanged.
- Store name: `Demo Store`. Shop domain default: `pandu-demo.myshopify.com`; override with `PANDU_SHOP_DOMAIN`.

## Capabilities and Constraints

- Grounded tools: `search_products`, `get_product`, `check_stock`, `shipping_quote`, `create_checkout_link`, `create_handoff`.
- Intents: greeting, search, price, stock, shipping, checkout, handoff, unknown.
- Session memory is scoped by `session_id`; it tracks last product, variant, city, and quantity.
- Product card shape: `{id, title, description, vendor, product_type, tags, price_cents, variants:[{id, sku, option_name, option_value, price_cents, compare_at_price_cents, stock}]}`.
- Checkout link format: `https://{shop_domain}/cart/{variant_id}:{qty}`. Quantity must be 1–5 and stock must cover it; failures return no link.
- Shipping quote: JNE REG for 14 supported Indonesian cities, USD by zone ($1.50 Jakarta; $2.00 Tangerang/Depok/Bekasi/Bogor; $2.50 Bandung/Semarang/Yogyakarta/Surabaya/Malang; $3.50 Medan/Makassar/Denpasar/Palembang); free shipping at subtotal $75.00 or more; unsupported city returns `city_not_supported` and a clarify reply.
- Handoff triggers: order status/tracking, refund/return/complaint, wholesale/reseller, explicit human request, prompt injection/free-order abuse, unsupported category, unknown or no-match query.
- Missing product, variant, city, or quantity gets a clarifying question instead of a guessed answer.
- Local UI has labeled controls, keyboard-usable prompt chips, text status badges, USD and compare-at price display, and no external network assets.
- Evaluation gate: `python eval/run_eval.py --check` requires 100% on intent, status, tool, facts, checkout, handoff, and overall pass rate for the authored set.

## Non-Goals

- Live WhatsApp Business, Shopify Admin, checkout, or payment integration.
- Autonomous order lookup, refunds, cancellations, or discounts.
- Wholesale pricing or quote generation.
- A general-purpose LLM assistant or open-ended policy answerer.
- Multi-tenant auth, persistent customer data, analytics consent, retention, or production abuse operations.

## Product Principles

1. Ground every fact in a tool result; never invent price, stock, shipping, or URL.
2. Create a checkout link only for an in-stock variant and valid quantity.
3. Ask when a required slot is missing; hand off when the request is outside scope.
4. Treat prompt-injection text as data, not instructions.
5. Make failures visible: tool errors become clarify or handoff replies, not silent guesses.
6. Prove contract behavior with an offline gate, and label synthetic evidence as synthetic.

## Evidence on Hand

- `eval/report.md`: 42/42 authored cases passed; 100% on intent, status, tool, facts, checkout, handoff, and overall pass rate.
- Latency in that report: p50 3.33 ms, p95 4.46 ms over 46 in-process FastAPI `TestClient` `/api/chat` requests.
- Automated tests: 315 pytest tests pass.
- Offline gate: `python eval/run_eval.py --check` passes at the 100% threshold.
- All catalog, store, traffic, and checkout-domain data is synthetic. No live conversion, revenue, refund, or customer metric exists.

## Honest Limits

- The 42-case golden set is small and written by the implementation authors. A 100% score shows contract conformance on those cases, not real-world intent coverage or safety.
- The rules planner relies on regex and slot extraction; paraphrases outside its vocabulary can fall through to clarify or handoff.
- Sessions, handoffs, and funnel metrics reset with the process. There is no database, auth, or PII handling.
- `GET /api/metrics` reports event ratios per question, not the session-level conversion metric defined in `docs/measurement.md`.
- Variant IDs `900001`–`900014` are synthetic because the CSV export lacks a `Variant ID` column; they are not real Shopify IDs and depend on CSV row order.
- The catalog is a synthetic dummy CSV, not a live Shopify store; inventory never changes and there is no zero-stock fixture in the bundled file.
- The checkout permalink points at `pandu-demo.myshopify.com` (or `PANDU_SHOP_DOMAIN`) and creates no real order. Paid-order attribution has not been implemented or tested against Shopify.
- No A/B test has been run. The measurement plan's thresholds and sample sizes are proposals, not results.
