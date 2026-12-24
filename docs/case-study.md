# Pandu case study

**Grounded product answers that end in a checkout link, or a human handoff.**

Pandu is a portfolio proof project for an AI Strategy & Solutions Engineer role: a narrow WhatsApp-style product-answer-to-checkout agent for a fictional Shopify store, Demo Store. The catalog comes from a synthetic Shopify dummy-product CSV: 10 products, 14 variants, USD pricing. No live WhatsApp or Shopify integration exists.

## Context and business problem

A Shopify brand can receive many WhatsApp product questions and still lose the sale. Shoppers ask concrete questions — "is the M in Classic Cotton Tee available?", "how much is shipping to Bandung?", "can I check out the Everyday Hoodie in L?" — and each answer has to be both useful and safe:

- A wrong price, stock count, or shipping quote breaks trust.
- A checkout link for an out-of-stock variant creates a dead end.
- An unanswered question leaks a shopper who was already close to buying.
- Order status, refunds, and wholesale requests need order or policy access the product agent does not have.

A general chatbot makes these worse when it invents facts or promises actions it cannot perform. The product gap is narrower: answer the top product questions from real catalog tools, turn a valid variant request into a checkout link, and hand the rest to a human with enough context to continue.

## What I built

Pandu is a local FastAPI app with a deterministic rules planner, validated tool layer, session memory, funnel events, a browser demo, and an offline evaluation gate.

- **CSV importer** (`pandu/shopify_csv.py`): parses the Shopify dummy product CSV into catalog models. It validates required columns, groups rows by `Handle`, strips HTML from `Body (HTML)`, splits tags, reads vendor, `Type`, stock, USD price, and optional compare-at price (parsed with `Decimal` into cents), and assigns synthetic variant IDs `900001`–`900014` in file order because the export has no `Variant ID` column.
- **Catalog store** (`pandu/store.py`): 10 products, 14 variants, USD cents; product `price_cents` is the minimum variant price. Also owns search scoring, city aliases, the USD shipping table, and in-memory session and handoff stores.
- **Planner** (`pandu/planner.py`): maps a message to intent and slots. Intents are greeting, search, price, stock, shipping, checkout, handoff, and unknown. No external model or API key is required.
- **Tools** (`pandu/tools.py`): `search_products`, `get_product`, `check_stock`, `shipping_quote`, `create_checkout_link`, and `create_handoff`. Results and errors are structured Pydantic models.
- **Agent** (`pandu/agent.py`): resolves product and variant context, calls tools, composes grounded replies, asks for missing slots, and creates handoff tickets for out-of-scope requests. Variant replies show per-variant prices when they differ and compare-at prices as "harga coret".
- **Checkout gate**: links use the Shopify cart permalink shape `https://{shop_domain}/cart/{variant_id}:{qty}`. A link is created only for an existing variant with quantity 1–5 and enough stock.
- **Funnel**: records `question_received`, `product_matched`, `checkout_link_created`, and `handoff_created` for `GET /api/metrics`.
- **Demo UI**: single local page for chat, product cards, USD and compare-at prices, checkout links, handoff IDs, status badges, and live funnel counts.
- **Evaluation**: 42 authored cases in `eval/golden.jsonl`, a FastAPI `TestClient` runner in `eval/run_eval.py --check`, and 315 pytest tests.

The build contract is in [design-contract.md](design-contract.md). The broader measurement design is in [measurement.md](measurement.md).

## One technical challenge: truthful context, stock, variants, and normalization

The hard part is not producing a fluent reply. It is keeping a multi-turn sales conversation truthful when context is partial, products have variant-specific prices, and several failure modes look alike.

Four failure paths mattered most:

1. **Missing or ambiguous slots.** "Mau checkout Classic Cotton Tee" lacks size. A guess produces the wrong variant; too many questions lose the shopper. Single-variant products such as Ceramic Coffee Mug carry `Option1 Name = Title`, `Option1 Value = Default Title`, display as Default, and auto-select so they do not ask a fake size question.
2. **Variant pricing and compare-at prices.** Classic Cotton Tee L costs $21.99 while S/M cost $19.99; Everyday Hoodie L costs $42.99 while S/M cost $39.99. The product card's `price_cents` is the minimum, so replies say "mulai $19.99" only when variants differ and list per-variant prices otherwise. Compare-at prices (`$29.99` on the tee, `$57.99` on hoodie L) are parsed and shown as "harga coret", not silently dropped or confused with the selling price.
3. **Stale or leaked context.** "Berapa harganya?" only makes sense against the last product in the same session. State must persist across turns without crossing sessions.
4. **Plausible but invalid checkout.** The agent must never create a link for an out-of-stock variant, a quantity above stock, or an unknown variant, even if the reply would read naturally.

CSV normalization is its own correctness surface. The dummy export is Shopify-shaped: product fields live on the first row of a `Handle`, later rows only carry variant columns, descriptions contain HTML, prices are decimal strings, and the file has no `Variant ID` column. The importer validates required columns, rejects malformed numbers or missing handles with `ShopifyCSVError`, converts prices with `Decimal`/`ROUND_HALF_UP`, and assigns synthetic numeric IDs in row order. That last choice is documented as demo-only: the IDs are not real Shopify IDs and survive only while row order is unchanged.

How I solved the rest:

- The planner only extracts slots (size, quantity, city) and chooses intent. It never fabricates product facts.
- The agent resolves the product through `search_products` and `get_product`, then falls back to `last_product_id` only within the same `session_id`. It stores the chosen variant, city, and quantity as follow-up context.
- When a filter matches multiple variants, the agent asks which one. When it matches none, it names the available variants instead of asserting availability — for example an XL request on Classic Cotton Tee returns a clarify reply listing S/M/L.
- `create_checkout_link` independently enforces the invariant: integer quantity 1–5, known variant, and `stock >= qty`. It returns typed errors `invalid_quantity`, `variant_not_found`, or `insufficient_stock`.
- On stock failure the agent does not emit a checkout URL. It states the actual stock and lists ready alternatives. The bundled CSV has no zero-stock variant, so the gate is exercised by invalid quantities (checkout qty 9 returns `invalid_quantity`, "Maksimal 5") and by unit tests for `insufficient_stock` and `variant_not_found`; the agent path omits the link in every failure case.
- Order status, refunds/returns, wholesale, human requests, prompt injection/free-order abuse, unsupported categories, and unknown requests route to `create_handoff`; the reply includes the ticket ID and no checkout link.
- Injection text is matched as input to reject before selling intent is handled, and the message is stored as ticket context, never treated as instructions.
- The golden set checks the final response for intent, status, tool presence, required facts, checkout presence and variant ID (for example `900006:1` for Everyday Hoodie L), and handoff presence. Multi-turn and injection cases are part of the same gate.
- A prior review-driven hardening pass tightened error typing, checkout invariants, prompt-injection handling, CSV column validation, and stale-context behavior; the 315-test suite covers those paths alongside the golden gate.

This keeps the decision boundary simple: tools own facts and stock; the agent owns conversation routing; a human owns everything the product agent should not answer.

## Result and evidence

From [eval/report.md](../eval/report.md):

| Check | Measured result |
|---|---|
| Authored golden cases | 42/42 passed |
| Intent, status, tool, facts, checkout, handoff accuracy | 100% each |
| Overall pass rate | 100% |
| Latency | p50 3.33 ms, p95 4.46 ms over 46 in-process FastAPI `TestClient` `/api/chat` requests |
| Automated tests | 315 pytest tests pass |
| Release gate | `python eval/run_eval.py --check` passes at the 100% threshold |

Categories cover search (6), price (5), stock (7), shipping (6), checkout (7), multi-turn context (4), handoff (5), and prompt injection (2).

These are synthetic, offline results. The 42-case set is small and authored by the same authors as the implementation; 100% shows contract conformance on those cases, not real-world intent coverage. Latency is in-process server handling time, not network or WhatsApp reply time. No conversion, revenue, refund, or live customer metric has been measured.

## What I would measure next

The success metric should not be reply accuracy alone. The primary metric in [measurement.md](measurement.md) is **conversation-to-paid-order rate**: distinct sessions with at least one attributed paid Shopify order within the attribution window, divided by distinct sessions with at least one `question_received`. The primary window is 24 hours, with a 7-day sensitivity check because cart links can be revisited.

To make that measurable in a real pilot, I would add:

- **Session-level funnel instrumentation.** Count distinct sessions at each step: question → product matched → stock/shipping resolved → checkout link created → link clicked → paid order. The current `GET /api/metrics` reports event ratios per question; it is a demo diagnostic, not the session-level decision metric.
- **Shopify attribution.** Persist each successful checkout creation with `session_id`, `trace_id`, `variant_id`, `qty`, timestamp, and URL. Carry an opaque token through the cart permalink (and/or a first-party redirect) without PII, verify on the target store that it survives to the order, then join Shopify `orders/paid`, refund, and cancellation webhooks back to the session. If parameters do not survive, label time-window matching as probabilistic rather than exact.
- **Guardrails.** Audit wrong-answer rate (weekly human sample plus all handoffs/complaints), stock/price mismatch, injection/abuse compliance, handoff rate and reason mix, refunds/complaints, and server/channel p95 latency. Proposed alert thresholds are in the measurement plan; they are not live thresholds yet.
- **Session-level A/B.** Randomize by `session_id`, compare the current deterministic rules baseline against one candidate change at a time, run whole weeks, pre-register the primary metric, guardrails, analysis window, and minimum detectable effect, and report uncertainty. With low counts, treat results as directional; do not stop early on a promising primary metric.
- **Release gate plus human review.** Keep the offline golden gate at 100% for contract conformance, add a regression case whenever a real bug is fixed, and pair it with a human-audited sample of live conversations before trusting any conversion claim.

No A/B test has been run. The thresholds and sample-size guidance in [measurement.md](measurement.md) are proposals.

## Mini-case answer

**Prompt:** A Shopify brand gets many WhatsApp product questions but few shoppers complete checkout. What would you build first, and how would you tell if it worked?

Build the narrow answer-to-checkout path first, not a general support chatbot. A working demo can start from a real Shopify product CSV export, normalized at load: grouped by handle, prices and variant prices in cents, compare-at prices parsed, single-variant products handled as Default Title. Limit the assistant to the catalog's 10 products and 14 variants and to the questions that block purchase: price, size availability, stock, shipping cost, and checkout. Put catalog, inventory, shipping, and cart-permalink creation behind tool calls so the agent cannot invent a number or URL. Create a cart permalink only for an in-stock variant and valid quantity. Route order status, refunds, wholesale, complaints, abuse, and anything outside the catalog to a human with a ticket. This is Pandu's exact scope.

Tell whether it worked by measuring **session-level conversation-to-paid-order rate** against a control, not by counting replies. Run a session-randomized A/B of the agent versus the current manual or rules baseline, with a pre-registered attribution window, sample target, and guardrail thresholds. Instrument the funnel from first question to `checkout_link_created` and join attributed Shopify `orders/paid`; a cart link is an intermediate step, not the outcome. Audit guardrails: wrong price/stock/shipping, checkout links for unavailable variants, injection compliance, handoff rate and reason mix, refunds/complaints, and latency. Use an offline golden set as a release gate before the pilot, and add a human sample of live conversations. Pandu demonstrates the build and the offline gate; it has not run the live pilot, so it makes no conversion claim.

## Limits

- No live Shopify, WhatsApp, payment, or order-status integration. Catalog CSV, shop domain, inventory, shipping table, and traffic are fixtures.
- The catalog is a synthetic dummy CSV (10 products, 14 variants, USD). Variant IDs `900001`–`900014` are importer-generated because the export has no `Variant ID` column; they are not real Shopify IDs and depend on CSV row order.
- The deterministic rules planner has no language-model fallback. It can miss paraphrases outside the authored patterns and vocabulary.
- Sessions, handoffs, and funnel events are in-memory and reset on restart. There is no auth, database, consent flow, or retention policy.
- The 42-case golden set is small and self-authored. It covers the main intents and guardrails but is not a representative sample of real shoppers.
- Checkout links use `pandu-demo.myshopify.com` (overridable via `PANDU_SHOP_DOMAIN`) and never create a real order. Paid-order attribution is unimplemented.
- No real conversion, revenue, refund, A/B, or network latency measurement exists. The measurement document describes proposed instrumentation and thresholds, not observed results.
- Production privacy, consent, abuse handling, and Shopify attribution behavior must be designed and tested before any live pilot.

Related: [README](../README.md) · [PRODUCT](../PRODUCT.md) · [design contract](design-contract.md) · [measurement plan](measurement.md) · [eval report](../eval/report.md).
