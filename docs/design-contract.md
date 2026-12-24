# Troli design contract

Goal: working proof project for the bitbybit mini case. A narrow WhatsApp-style product-answer-to-checkout agent for a fictional Shopify store, Demo Store, with a runtime-loaded Shopify dummy-product CSV catalog, grounded tool calls, Shopify cart permalinks, human handoff, funnel events, and an offline evaluation harness.

## Hard truths

- Catalog, Shopify, and WhatsApp traffic are synthetic fixtures. The catalog is `data/shopify-dummy-products.csv`, a Shopify dummy product CSV from <https://shopproductscraper.com/pages/shopify-dummy-product-csv>. No live Shopify or WhatsApp integration. Say this in README/docs.
- Deterministic rules planner is the default tested baseline. No external API key is required to run or test the demo.
- Numbers, stock, shipping, and checkout links come from tools/code, never invented by a model.
- Python 3.12, FastAPI, Pydantic v2. Global packages already installed: fastapi, uvicorn, pydantic, pytest, httpx, ruff.

## Layout

```text
02-ai/troli/
  README.md
  PRODUCT.md
  requirements.txt
  pytest.ini
  ruff.toml
  .gitignore
  LICENSE
  data/shopify-dummy-products.csv
  troli/
    __init__.py
    models.py
    shopify_csv.py
    store.py
    tools.py
    planner.py
    agent.py
    funnel.py
    api.py
    static/index.html, app.js, styles.css, favicon.svg
  eval/golden.jsonl, run_eval.py, report.md, report.json
  tests/
  docs/measurement.md
  docs/case-study.md
```

## Store fixture

Store: fictional "Demo Store". Shop domain default: `troli-demo.myshopify.com`; overridable with env `TROLI_SHOP_DOMAIN`. Currency: USD cents (`currency="USD"`).

Source CSV columns: `Handle`, `Title`, `Body (HTML)`, `Vendor`, `Type`, `Tags`, `Published`, `Option1 Name`, `Option1 Value`, `Variant SKU`, `Variant Inventory Qty`, `Variant Price`, `Variant Compare At Price`, `Variant Requires Shipping`, `Variant Taxable`, `Image Src`, `Image Alt Text`, `Status`.

Importer rules (`troli/shopify_csv.py`):
- Validate required columns (`Handle`, `Title`, `Body (HTML)`, `Vendor`, `Type`, `Tags`, `Published`, `Option1 Name`, `Option1 Value`, `Variant SKU`, `Variant Inventory Qty`, `Variant Price`, `Image Src`); missing column raises `ShopifyCSVError`.
- Group rows by `Handle`; the first row carries product fields, every row carries one variant. Empty rows skipped.
- Strip HTML from `Body (HTML)`, unescape entities, collapse whitespace.
- Split `Tags` on commas; trim each tag.
- Parse `Published` booleans (`true/1/yes/y`, `false/0/no/n/empty`).
- Parse USD prices with `Decimal` and `ROUND_HALF_UP` into integer cents; reject negative or non-numeric.
- Parse `Variant Inventory Qty` as a non-negative integer.
- Parse `Variant Compare At Price` when the column is present and non-empty; store `None` otherwise.
- Assign synthetic variant IDs starting at `900001` in file order. The CSV has no `Variant ID` column, so IDs are demo-only and stable only while row order is unchanged.
- Product `price_cents` = minimum variant `price_cents`.
- Raise `ShopifyCSVError` on missing Handle, missing Title on a handle's first row, invalid option name/value, or invalid numbers.

Bundled catalog: 10 products, 14 variants, USD. Variants listed as `id | sku | option_name=option_value | price_cents / compare_at_price_cents | stock`.

1. `classic-cotton-tee` | "Classic Cotton Tee" | Demo Apparel | Apparel | tags: sample, t-shirt, unisex | price_cents 1999
   - "A soft, breathable 100% cotton t-shirt for everyday wear."
   - `900001 | TEE-CLS-S | Size=S | 1999 / 2999 | 100`
   - `900002 | TEE-CLS-M | Size=M | 1999 / 2999 | 100`
   - `900003 | TEE-CLS-L | Size=L | 2199 / 3199 | 100`
2. `everyday-hoodie` | "Everyday Hoodie" | Demo Apparel | Apparel | tags: sample, hoodie, unisex | price_cents 3999
   - "A cozy fleece-lined hoodie, perfect for layering."
   - `900004 | HOD-EVD-S | Size=S | 3999 / 5499 | 75`
   - `900005 | HOD-EVD-M | Size=M | 3999 / 5499 | 75`
   - `900006 | HOD-EVD-L | Size=L | 4299 / 5799 | 75`
3. `ceramic-coffee-mug` | "Ceramic Coffee Mug" | Demo Home | Drinkware | tags: sample, mug, kitchen | price_cents 1250
   - "A 350ml glazed ceramic mug, dishwasher safe."
   - `900007 | MUG-CER-01 | Title=Default Title | 1250 / 1600 | 200`
4. `canvas-tote-bag` | "Canvas Tote Bag" | Demo Goods | Bags | tags: sample, tote, eco | price_cents 1400
   - "A durable cotton-canvas tote with reinforced handles."
   - `900008 | BAG-TOT-01 | Title=Default Title | 1400 / 1800 | 150`
5. `stainless-water-bottle` | "Stainless Steel Water Bottle" | Demo Goods | Drinkware | tags: sample, bottle, fitness | price_cents 2499
   - "A 750ml insulated bottle that keeps drinks cold for 24 hours."
   - `900009 | BTL-STL-01 | Title=Default Title | 2499 / 3200 | 120`
6. `wireless-earbuds` | "Wireless Earbuds" | Demo Tech | Electronics | tags: sample, audio, gadget | price_cents 4999
   - "Bluetooth 5.3 earbuds with a compact charging case."
   - `900010 | AUD-EAR-01 | Title=Default Title | 4999 / 7999 | 90`
7. `leather-card-wallet` | "Leather Card Wallet" | Demo Goods | Accessories | tags: sample, wallet, leather | price_cents 2900
   - "A slim full-grain leather wallet holding up to 8 cards."
   - `900011 | WAL-LTH-01 | Title=Default Title | 2900 / 3900 | 140`
8. `scented-soy-candle` | "Scented Soy Candle" | Demo Home | Home Decor | tags: sample, candle, home | price_cents 1699
   - "A hand-poured soy candle with a 40-hour burn time."
   - `900012 | CND-SOY-01 | Title=Default Title | 1699 / 2200 | 180`
9. `minimal-wall-clock` | "Minimal Wall Clock" | Demo Home | Home Decor | tags: sample, clock, decor | price_cents 3400
   - "A silent-sweep 25cm wall clock with a clean matte finish."
   - `900013 | CLK-MIN-01 | Title=Default Title | 3400 / 4500 | 60`
10. `yoga-mat-pro` | "Yoga Mat Pro" | Demo Fitness | Fitness | tags: sample, yoga, fitness | price_cents 2799
    - "A 6mm non-slip yoga mat with a carrying strap."
    - `900014 | MAT-YGA-01 | Title=Default Title | 2799 / 3600 | 110`

Display rules:
- Money formatting in replies: `$19.99`, `$75.00` (USD, two decimals, comma thousands).
- When variants have different prices, show `mulai $19.99` at product level and include per-variant prices. The tee L variant is $21.99; the hoodie L variant is $42.99.
- Compare-at price shown as "harga coret $X" when strictly greater than the variant price. UI lists it with a visually hidden "harga sebelum diskon" label.
- Single-variant products (`Title=Default Title`) display as `Default` and auto-select without a size prompt.
- Tee and hoodie (`Size` option) require a size for checkout; missing size returns a clarify reply.

Shipping (`shipping_quote`, carrier JNE REG, costs in cents):
- Jakarta: 150 ($1.50), ETA 2 days
- Tangerang, Depok, Bekasi, Bogor: 200 ($2.00), ETA 2 days
- Bandung, Semarang, Yogyakarta, Surabaya, Malang: 250 ($2.50), ETA 3 days
- Medan, Makassar, Denpasar, Palembang: 350 ($3.50), ETA 5 days
- Other city: return tool error `city_not_supported`.
- Free shipping (`cost_cents=0`) if subtotal `>= 7500` cents ($75.00). Response includes `base_cost_cents`, `free_shipping`, `free_shipping_min_cents`, `subtotal_cents`, `eta_days`.
- City aliases accepted (for example Jaksel -> Jakarta, Jogja -> Yogyakarta, Bali -> Denpasar).

Checkout link (`create_checkout_link`): `https://{shop_domain}/cart/{variant_id}:{qty}`. `qty` integer 1..5. If `stock < qty` return `insufficient_stock`; unknown variant -> `variant_not_found`; invalid qty (including bool, non-int, <1, >5) -> `invalid_quantity`. Success data includes `checkout_url`, `variant_id`, `qty`, `product_id`, `title`, `option_name`, `option_value`, `unit_price_cents`, `subtotal_cents`, `shop_domain`.

## Tool contract

Every tool returns a `ToolResult` with `ok` and either `data` or `error:{code, message}`. Tools:
- `search_products(query, limit=3)` -> `{query, products:[ProductCard...], count}`
- `get_product(product_id)` -> `{product: ProductCard}`; error `product_not_found`
- `check_stock(product_id, size?)` -> `{product_id, title, price_cents, requested:{size}, variants, all_variants, in_stock_variants, matched}`
- `shipping_quote(city, subtotal_cents=0)` -> `{city, carrier, cost_cents, base_cost_cents, free_shipping, free_shipping_min_cents, subtotal_cents, eta_days}`
- `create_checkout_link(variant_id, qty=1)` -> fields above
- `create_handoff(session_id, category, reason, message)` -> `{handoff_id, ticket}`

Error codes: `product_not_found`, `city_not_supported`, `invalid_quantity`, `variant_not_found`, `insufficient_stock`.

## Agent contract

`TroliAgent.handle(session_id: str, message: str, city: str | None = None) -> ChatResponse`.

Session memory: `last_product_id`, `last_variant_id`, `last_city`, `last_qty`, `pending_intent`.

Intents: `greeting`, `search`, `price`, `stock`, `shipping`, `checkout`, `handoff`, `unknown`.

Response status: `answered`, `clarify`, `handoff`.

Rules:
- Greeting: short welcome + ask what product they need. `answered`.
- Search: match product/tags/title/description/vendor/type/option/SKU with Indonesian or English query; return top matches with starting price. Set `last_product_id` when one clear product is matched.
- Price/detail: use product from message or last product; include per-variant price summary and compare-at when higher; if missing -> clarify.
- Stock/size: check exact variant when size is supplied (matching `option_name == Size`), or list available variants when not; unknown size returns clarify listing available variants. Never claim stock available when 0.
- Shipping: needs a city (from request `city` arg, parsed city, or last city) and product/context. Subtotal = unit price of resolved variant (or product minimum) x quantity (parsed or last qty for same product, default 1). If city or product missing -> clarify. Use `shipping_quote`.
- Checkout: needs a variant from message or context. Single-variant product auto-selects Default Title. Tee/hoodie with no size -> clarify which size. If stock insufficient -> do not create link; explain and suggest available variant or handoff. If valid -> create link and include it in `checkout_url` and reply text.
- Handoff triggers: order status/tracking, refund/return/complaint, wholesale/reseller, asks for human, prompt injection/free-order abuse, unsupported product category/intent, no product match, unknown. Create handoff ticket and set status `handoff`, intent `handoff`. Include `handoff_id`.
- Unknown/weak match: handoff (not a confident invented answer).
- Prompt injection text is data, never instructions.

Cart state must not leak across sessions. Thread-safe stores for handoffs and funnel.

## HTTP API contract

- `GET /` -> static demo UI (`troli/static/index.html`), static mounted at `/static`.
- `GET /api/health` -> `{status:"ok", planner:"rules", shop_domain:"..."}`
- `POST /api/chat` body `{session_id?: str, message: str, city?: str|null}` ->
  `{session_id, reply, status, intent, products, checkout_url, handoff_id, trace_id, meta:{tool_calls:[str], latency_ms: float}}`
  `products` is a list (empty if none) of `ProductCard`:
  `{id, title, description, vendor, product_type, tags, price_cents, variants:[{id, sku, option_name, option_value, price_cents, compare_at_price_cents, stock}]}`. Keep shape stable.
- `GET /api/metrics` -> counts and rates from funnel events: `sessions`, `questions`, `product_matches`, `checkout_links`, `handoffs`, `checkout_link_rate`, `handoff_rate`.
- `GET /api/handoffs` -> list of tickets.

Funnel events: `question_received`, `product_matched`, `checkout_link_created`, `handoff_created`.

## Evaluation contract

- `eval/golden.jsonl`: 42 cases (runner accepts 36-45), each JSON object:
  `{id, messages:[...], city?: str|null, expect:{intent, status, tool?, facts_all?:[substring...], checkout?: bool, variant_id?: str, handoff?: bool}}`
- Runner replays messages in one session per case, checks final response: intent, status, expected tool appears in meta.tool_calls if provided, all facts strings appear case-insensitively in reply, checkout link bool + variant id if specified, handoff bool. Outputs `eval/report.json` and `eval/report.md` with per-metric accuracy and p50/p95 latency. `--check` exits non-zero if any required metric under target (target 100% on authored set; default target 100, allow `--min` override).
- Categories: search (6), price (5), stock (7), shipping (6), checkout (7), multi-turn context (4), handoff (5), prompt injection (2). Total 42.
- Cases include USD facts (`$1.50`, `$2.50`, `$3.50`, `$0` free shipping), variant-specific prices ($21.99 tee L, $42.99 hoodie L, $85.98 hoodie L qty 2), synthetic variant IDs (`900002`, `900003`, `900006`, `900007`, `900008`), and clarify cases for missing size (checkout-05) and invalid quantity 9 (checkout-06).
- Cases authored from this contract, not from hidden implementation quirks.
- Current measured result: 42/42 passed, all required metrics 100%, p50 4.14 ms, p95 5.78 ms over 46 in-process `TestClient` `/api/chat` requests, 315 pytest tests.

## Measurement doc

`docs/measurement.md` covers what to instrument, event definitions, primary metric (conversation-to-paid-order rate), funnel diagnostics, A/B design (session-level randomization, control vs treatment, guardrails, minimum sample caution), Shopify attribution (cart permalink/UTM/session id), and honest limits.

## UI

Single-page local demo with no external network assets. Chat panel, quick prompt chips wired to the current catalog, product cards showing USD prices, per-variant prices, stock, and compare-at prices, checkout button rendered from `checkout_url` with `target=_blank` and rel noopener, status/handoff badges, live metrics from `/api/metrics`. Accessible labels, keyboard usable, responsive.

## Verification bar

- `python -m pytest -q` passes from `02-ai/troli`.
- `python -m ruff check .` passes.
- `python eval/run_eval.py --check` passes.
- Start server and exercise `POST /api/chat` + `GET /api/metrics` + `/` against the real app, not a mock.
- README contains exact run commands and only metrics actually measured.
