# Troli

**Grounded product answers that end in a checkout link, or a human handoff.**

![Troli demo showing a grounded product reply, checkout link, and funnel metrics](docs/screenshot.jpg)

Troli is a narrow WhatsApp-style product-answer-to-checkout agent for a synthetic Shopify catalog, **Demo Store**. The catalog is loaded at runtime from a bundled Shopify dummy-product CSV: 10 products, 14 variants, priced in USD. Shoppers ask about price, stock, sizes, shipping, or checkout. Troli answers from catalog tools, creates a Shopify cart permalink only for an in-stock variant, and hands order status, refunds, wholesale, abuse, and out-of-scope questions to a human.

This is a portfolio proof project, not a production Shopify or WhatsApp integration. The catalog CSV, store, and traffic are synthetic fixtures.

## Why

A Shopify brand can answer a WhatsApp product question quickly and still lose the sale. The shopper then has to find the right variant, confirm stock and shipping, and reach a checkout link. A general chatbot makes that worse when it invents a price, claims an out-of-stock size is available, or sends a checkout link that fails.

Troli takes the narrow path: every number and URL comes from a tool, checkout links are gated by stock and quantity, and anything outside catalog selling goes to a person with a ticket.

## What it does

- Loads the catalog from `data/shopify-dummy-products.csv` with a Shopify CSV importer: groups rows by `Handle`, strips HTML from `Body (HTML)`, parses tags, vendor, `Type`, stock, price, compare-at price, and validates required columns.
- Intent and slots come from a deterministic rules planner: greeting, search, price, stock, shipping, checkout, handoff, unknown.
- Tools return structured results: `search_products`, `get_product`, `check_stock`, `shipping_quote`, `create_checkout_link`, `create_handoff`.
- Replies state prices, stock, shipping costs, and links from tool data, never from a free-running model.
- Variant prices are respected per variant: Classic Cotton Tee L is $21.99 while S/M are $19.99; Everyday Hoodie L is $42.99 while S/M are $39.99. Compare-at prices are parsed and shown as "harga coret" when higher than the price.
- Single-variant products use `Option1 Name = Title` and `Option1 Value = Default Title`, display as Default, and auto-select without asking for a size. Tee and hoodie require a size before checkout.
- Multi-turn memory tracks the last product, variant, city, and quantity per session.
- Checkout requires an in-stock variant and quantity 1–5. Out-of-stock or insufficient stock returns no link and names ready alternatives.
- Handoff covers order status/tracking, refund/return/complaint, wholesale/reseller, human requests, prompt injection/free-order abuse, unsupported categories, and unknown requests.
- Funnel events record `question_received`, `product_matched`, `checkout_link_created`, and `handoff_created`.
- An offline golden-set gate runs 42 authored cases against a fresh app before release.
- A local single-page UI exercises chat, product cards, USD prices and compare-at prices, checkout links, handoff badges, and live funnel counts.

## Catalog and data source

- **Source CSV:** `data/shopify-dummy-products.csv`, a Shopify dummy product CSV from <https://shopproductscraper.com/pages/shopify-dummy-product-csv>.
- **Contents:** 10 products and 14 variants across Apparel, Drinkware, Bags, Electronics, Accessories, Home Decor, and Fitness vendors/types.
- **Currency:** USD cents in the models. Replies format as `$19.99`, `$42.99`, `$75.00`.
- **Store name:** `Demo Store`.
- **Shop domain:** default `troli-demo.myshopify.com`; override with the `TROLI_SHOP_DOMAIN` environment variable.
- **Variant IDs:** the CSV export has no `Variant ID` column, so the importer assigns synthetic numeric string IDs in file order: `900001` through `900014`. They are demo-only and stay stable only while CSV row order is unchanged.
- **Grouping:** rows sharing a `Handle` form one product; the first row carries product-level fields and every row carries one variant. `Product.price_cents` is the minimum variant price.

### Shipping (USD)

`shipping_quote` uses JNE REG for 14 supported Indonesian cities and takes an optional subtotal for the free-shipping rule.

| Zone | Cities | Cost | ETA |
|---|---|---:|---:|
| Jakarta | Jakarta | $1.50 | 2 days |
| Greater Jakarta | Tangerang, Depok, Bekasi, Bogor | $2.00 | 2 days |
| Java | Bandung, Semarang, Yogyakarta, Surabaya, Malang | $2.50 | 3 days |
| Outer | Medan, Makassar, Denpasar, Palembang | $3.50 | 5 days |

Free shipping applies when the subtotal is at least **$75.00** (`7500` cents). Unsupported cities return tool error `city_not_supported`.

## Architecture

```text
data/shopify-dummy-products.csv
        |
        v
Shopify CSV importer (troli/shopify_csv.py)
  validate required columns, group rows by Handle,
  strip HTML body, parse tags/vendor/type/stock,
  parse USD price and compare-at cents,
  assign synthetic variant IDs 900001..900014
        |
        v
CatalogStore (troli/store.py)
  10 products, 14 variants, USD catalog,
  search index, city aliases, shipping table
        |
        v
POST /api/chat { session_id?, message, city? }
        |
        v
Rules planner (troli/planner.py)
  deterministic intent + slots: size, qty, city, handoff category
        |
        v
TroliAgent (troli/agent.py)
  per-session memory: product, variant, city, qty
        |
        v
ToolBox (troli/tools.py)
  validated tool results, never invented facts
  search_products | get_product | check_stock
  shipping_quote | create_checkout_link | create_handoff
        |
        +--> grounded reply
        |      |
        |      +--> checkout_url (only in-stock variant, qty 1..5)
        |      +--> handoff_id (human ticket)
        |
        +--> FunnelTracker events --> GET /api/metrics
               question_received, product_matched,
               checkout_link_created, handoff_created

Offline release gate
eval/golden.jsonl -> eval/run_eval.py --check -> eval/report.md
```

## Quick start

From the repository root, with Python 3.12:

```powershell
cd 02-ai/troli
pip install -r requirements.txt
python -m pytest -q
python eval/run_eval.py --check
python -m uvicorn troli.api:app --port 8020
```

Open <http://127.0.0.1:8020>. No external API key is needed; the default planner is deterministic rules.

## Demo prompts

These are the prompts wired into the local UI. On a fresh app:

| Prompt | Result |
|---|---|
| `Ada Classic Cotton Tee ukuran M?` | Answers stock 100 (ready) for size M at $19.99 with compare-at $29.99 ("harga coret"); calls `search_products`, `get_product`, `check_stock`; `intent=stock`, `status=answered`. |
| `Ongkir Classic Cotton Tee ke Bandung berapa?` | Quotes JNE REG to Bandung at $2.50, 3-day estimate, subtotal $19.99, free shipping from $75.00; calls `search_products`, `get_product`, `shipping_quote`. |
| `Mau checkout Everyday Hoodie ukuran L` | Creates `https://troli-demo.myshopify.com/cart/900006:1` for $42.99 x 1; calls `search_products`, `get_product`, `create_checkout_link`. |
| `Pesanan saya belum sampai` | Creates a handoff ticket (for example `PND-0001` in a fresh process); `status=handoff`, `intent=handoff`. |

The checkout domain is the synthetic store `troli-demo.myshopify.com`; the link is a demo cart permalink, not a live checkout. Variant IDs come from the CSV importer: `900006` is Everyday Hoodie size L.

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/` | Serves the local demo UI. |
| `GET` | `/api/health` | Returns `{status, planner, shop_domain}`. |
| `POST` | `/api/chat` | Body `{session_id?, message, city?}`. Returns `{session_id, reply, status, intent, products, checkout_url, handoff_id, trace_id, meta:{tool_calls, latency_ms}}`. |
| `GET` | `/api/metrics` | Returns in-memory funnel counts and per-question event ratios: `sessions`, `questions`, `product_matches`, `checkout_links`, `handoffs`, `checkout_link_rate`, `handoff_rate`. |
| `GET` | `/api/handoffs` | Returns handoff tickets with `id`, `session_id`, `category`, `reason`, `message`, `created_at`, `status`. |

`status` is one of `answered`, `clarify`, or `handoff`. For `POST /api/chat`, `session_id` is optional; an empty value gets a new session ID.

Each item in `products` is a `ProductCard`:

```json
{
  "id": "classic-cotton-tee",
  "title": "Classic Cotton Tee",
  "description": "A soft, breathable 100% cotton t-shirt for everyday wear.",
  "vendor": "Demo Apparel",
  "product_type": "Apparel",
  "tags": ["sample", "t-shirt", "unisex"],
  "price_cents": 1999,
  "variants": [
    {
      "id": "900001",
      "sku": "TEE-CLS-S",
      "option_name": "Size",
      "option_value": "S",
      "price_cents": 1999,
      "compare_at_price_cents": 2999,
      "stock": 100
    }
  ]
}
```

`price_cents` is the product's minimum variant price in USD cents; each variant carries its own `price_cents` and `compare_at_price_cents`. The `ProductCard` shape does not include `published` or `image_src`.

## Results

Measured in [eval/report.md](eval/report.md) on the authored 42-case golden set:

- 42/42 cases passed; all required metrics at 100%: intent, status, tool, facts, checkout, handoff, and overall pass rate.
- Latency: p50 4.14 ms, p95 5.78 ms over 46 in-process FastAPI `TestClient` `/api/chat` requests.
- Test suite: 315 pytest tests pass.
- Offline gate: `python eval/run_eval.py --check` passes at the default 100% threshold.

The eval set is small and authored by the same authors as the implementation. A 100% score proves contract conformance on those cases only, not real-world intent coverage or conversion. Latency is in-process server handling time, not network, Shopify, or WhatsApp latency.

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
  data/
    shopify-dummy-products.csv   Shopify dummy product CSV, 10 products / 14 variants, USD
  troli/
    __init__.py
    models.py                    Pydantic request/response, catalog, and tool contracts
    shopify_csv.py               CSV importer and normalizer, synthetic variant IDs
    store.py                     catalog lookup, search index, shipping, session, handoff stores
    tools.py                     grounded tools and checkout-link rules
    planner.py                   deterministic rules planner
    agent.py                     intent dispatch, replies, funnel hooks
    funnel.py                    in-memory funnel events and metrics
    api.py                       FastAPI app factory and endpoints
    static/                      local demo UI (index.html, app.js, styles.css, favicon.svg)
  eval/
    golden.jsonl                 42 authored cases
    run_eval.py                  offline runner and gate
    report.md                    measured report
    report.json                  structured report
  tests/
    test_api.py
    test_agent.py
    test_eval_guard.py
    test_shopify_csv.py
    test_store.py
    test_tools.py
  docs/
    design-contract.md           current catalog/API contract and acceptance rules
    measurement.md               proposed funnel, attribution, A/B, guardrails
    case-study.md                problem, build, evidence, mini-case answer
```

## Limitations

- No live Shopify or WhatsApp integration. The catalog CSV, inventory, shipping table, traffic, and checkout domain are synthetic fixtures.
- Variant IDs are synthetic numbers (`900001`–`900014`) assigned in CSV file order because the dummy export has no `Variant ID` column. They are not real Shopify variant IDs and drift if the CSV row order changes.
- The default planner is deterministic regex/slot logic. It can fail on paraphrases outside the authored golden set and has no fallback language model in the default path.
- Sessions, handoff tickets, and funnel events are in-memory and reset on restart. There is no auth, persistence, consent flow, or privacy/retention design for live customer data.
- The 42-case golden set is small and self-authored. It covers search, price, stock, shipping, checkout, multi-turn context, handoff, and prompt injection, but not open-world language coverage.
- No A/B test or paid-order attribution has been run. No conversion, revenue, refund, or live latency result exists.
- `GET /api/metrics` computes rates per question event (`checkout_links/questions`, `handoffs/questions`). Session-level conversion is defined in [docs/measurement.md](docs/measurement.md) and is not yet implemented.
- Checkout links use the demo cart permalink format and do not create a real order or support paid-order attribution.
- The bundled CSV has no zero-stock variant; the stock gate is still exercised for quantities above stock and invalid quantities (for example qty 9 returns `invalid_quantity`).

## Docs

- [docs/design-contract.md](docs/design-contract.md) — current catalog/API contract, tool and API rules, acceptance bar.
- [docs/measurement.md](docs/measurement.md) — proposed funnel definitions, guardrails, session-level A/B design, Shopify attribution, offline gate.
- [docs/case-study.md](docs/case-study.md) — business problem, build decisions, evidence, and a mini-case answer.
- [eval/report.md](eval/report.md) — measured offline evaluation report.
