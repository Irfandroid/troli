# Pandu

**Grounded product answers that end in a checkout link, or a human handoff.**

Pandu is a narrow WhatsApp-style product-answer-to-checkout agent for a synthetic Shopify apparel store, Aksen. Shoppers ask about price, stock, sizes, shipping, or checkout. Pandu answers from catalog tools, creates a Shopify cart permalink only for an in-stock variant, and hands order status, refunds, wholesale, abuse, and out-of-scope questions to a human.

This is a portfolio proof project, not a production Shopify or WhatsApp integration. The catalog, store, and traffic are synthetic fixtures.

## Why

A Shopify brand can answer a WhatsApp product question quickly and still lose the sale. The shopper then has to find the right variant, confirm stock and shipping, and reach a checkout link. A general chatbot makes that worse when it invents a price, claims an out-of-stock size is available, or sends a checkout link that fails.

Pandu takes the narrow path: every number and URL comes from a tool, checkout links are gated by stock and quantity, and anything outside catalog selling goes to a person with a ticket.

## What it does

- Intent and slots come from a deterministic rules planner: greeting, search, price, stock, shipping, checkout, handoff, unknown.
- Tools return structured results: `search_products`, `get_product`, `check_stock`, `shipping_quote`, `create_checkout_link`, `create_handoff`.
- Replies state prices, stock, shipping costs, and links from tool data, never from a free-running model.
- Multi-turn memory tracks the last product, variant, city, and quantity per session.
- Checkout requires an in-stock variant and quantity 1–5. Out-of-stock or insufficient stock returns no link and names ready alternatives.
- Handoff covers order status/tracking, refund/return/complaint, wholesale/reseller, human requests, prompt injection/free-order abuse, unsupported categories, and unknown requests.
- Funnel events record `question_received`, `product_matched`, `checkout_link_created`, and `handoff_created`.
- An offline golden-set gate runs 42 authored cases against a fresh app before release.
- A local single-page UI exercises chat, product cards, checkout links, handoff badges, and live funnel counts.

## Architecture

```text
WhatsApp-style message
POST /api/chat { session_id?, message, city? }
        |
        v
Rules planner (pandu/planner.py)
  deterministic intent + slots: size, color, qty, city, handoff category
        |
        v
PanduAgent (pandu/agent.py)
  per-session memory: product, variant, city, qty
        |
        v
ToolBox (pandu/tools.py)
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
cd 02-ai/pandu
pip install -r requirements.txt
python -m pytest -q
python eval/run_eval.py --check
python -m uvicorn pandu.api:app --port 8020
```

Open <http://127.0.0.1:8020>. No external API key is needed; the default planner is deterministic rules.

## Demo prompts

These are the prompts wired into the local UI. On a fresh app:

| Prompt | Result |
|---|---|
| `Ada kaos basic ukuran M?` | Answers stock for M Putih (2) and M Hitam (4); calls `search_products`, `get_product`, `check_stock`. |
| `Ongkir Kaos Basic ke Bandung berapa?` | Quotes JNE REG to Bandung at Rp22.000, 3-day estimate; calls `shipping_quote`. |
| `Mau checkout kaos basic hitam M` | Creates `https://aksen-demo.myshopify.com/cart/100104:1`; calls `create_checkout_link`. |
| `Pesanan saya belum sampai` | Creates a handoff ticket (for example `PND-0001` in a fresh process); `status=handoff`, `intent=handoff`. |

The checkout domain is the synthetic store `aksen-demo.myshopify.com`; the link is a demo cart permalink, not a live checkout.

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/` | Serves the local demo UI. |
| `GET` | `/api/health` | Returns `{status, planner, shop_domain}`. |
| `POST` | `/api/chat` | Body `{session_id?, message, city?}`. Returns `{session_id, reply, status, intent, products, checkout_url, handoff_id, trace_id, meta:{tool_calls, latency_ms}}`. |
| `GET` | `/api/metrics` | Returns in-memory funnel counts and per-question event ratios: `sessions`, `questions`, `product_matches`, `checkout_links`, `handoffs`, `checkout_link_rate`, `handoff_rate`. |
| `GET` | `/api/handoffs` | Returns handoff tickets with `id`, `session_id`, `category`, `reason`, `message`, `created_at`, `status`. |

`status` is one of `answered`, `clarify`, or `handoff`. For `POST /api/chat`, `session_id` is optional; an empty value gets a new session ID.

## Results

Measured in [eval/report.md](eval/report.md) on the authored 42-case golden set:

- 42/42 cases passed; all required metrics at 100%: intent, status, tool, facts, checkout, handoff, and overall pass rate.
- Latency: p50 2.85 ms, p95 4.22 ms over 46 in-process FastAPI `TestClient` `/api/chat` requests.
- Test suite: 194 pytest tests pass.
- Offline gate: `python eval/run_eval.py --check` passes at the default 100% threshold.

The eval set is small and authored by the same authors as the implementation. A 100% score proves contract conformance on those cases only, not real-world intent coverage or conversion. Latency is in-process server handling time, not network, Shopify, or WhatsApp latency.

## Layout

```text
02-ai/pandu/
  README.md
  PRODUCT.md
  requirements.txt
  pytest.ini
  ruff.toml
  .gitignore
  LICENSE
  data/
    catalog.json              synthetic Aksen catalog
  pandu/
    __init__.py
    models.py                 Pydantic request/response and tool contracts
    store.py                  catalog lookup, session, handoff stores
    tools.py                  grounded tools and checkout-link rules
    planner.py                deterministic rules planner
    agent.py                  intent dispatch, replies, funnel hooks
    funnel.py                 in-memory funnel events and metrics
    api.py                    FastAPI app factory and endpoints
    static/                   local demo UI
  eval/
    golden.jsonl              42 authored cases
    run_eval.py               offline runner and gate
    report.md                 measured report
    report.json               structured report
  tests/
    test_api.py
    test_agent.py
    test_store.py
    test_tools.py
  docs/
    design-contract.md        build contract and acceptance rules
    measurement.md            proposed funnel, attribution, A/B, guardrails
    case-study.md             problem, build, evidence, mini-case answer
```

## Limitations

- No live Shopify or WhatsApp integration. Catalog, inventory, shipping, traffic, and checkout domain are synthetic fixtures.
- The default planner is deterministic regex/slot logic. It can fail on paraphrases outside the authored golden set and has no fallback language model in the default path.
- Sessions, handoff tickets, and funnel events are in-memory and reset on restart. There is no auth, persistence, consent flow, or privacy/retention design for live customer data.
- The 42-case golden set is small and self-authored. It covers search, price, stock, shipping, checkout, multi-turn context, handoff, and prompt injection, but not open-world language coverage.
- No A/B test or paid-order attribution has been run. No conversion, revenue, refund, or live latency result exists.
- `GET /api/metrics` computes rates per question event (`checkout_links/questions`, `handoffs/questions`). Session-level conversion is defined in [docs/measurement.md](docs/measurement.md) and is not yet implemented.
- Checkout links use the demo cart permalink format and do not create a real order or support paid-order attribution.

## Docs

- [docs/design-contract.md](docs/design-contract.md) — build contract, tool and API rules, acceptance bar.
- [docs/measurement.md](docs/measurement.md) — proposed funnel definitions, guardrails, session-level A/B design, Shopify attribution, offline gate.
- [docs/case-study.md](docs/case-study.md) — business problem, build decisions, evidence, and a mini-case answer.
- [eval/report.md](eval/report.md) — measured offline evaluation report.
