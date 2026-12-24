# Troli measurement plan

This is a measurement design for the synthetic Troli demo, not a report of live
results. Nothing here was measured against real WhatsApp or Shopify traffic.
Numbers labelled "proposed" are starting thresholds to pre-register before a
pilot, not claims about this build.

## 1. Events to instrument

Contract funnel events already required by the API:

| Event | Emitted when | Properties to log |
|---|---|---|
| `question_received` | A user message is accepted by `POST /api/chat` | `session_id`, `trace_id`, `turn_index`, `channel`, `city_present`, `latency_ms`, planner `intent` if known after handling |
| `product_matched` | A search or product lookup resolves at least one catalog product for the turn | `session_id`, `product_id` (best match), `matched_ids`, `match_count`, `intent` |
| `checkout_link_created` | `create_checkout_link` succeeds for a variant and quantity | `session_id`, `variant_id`, `qty`, `value_cents` (USD), `city`, `checkout_url`, `trace_id` |
| `handoff_created` | `create_handoff` creates a ticket | `session_id`, `reason` category, `handoff_id`, `intent`, `trace_id` |

Recommended extra events for a real deployment (not required for the demo shape):

- `clarify_shown`: response status `clarify`, with `missing` field (`city`,
  `variant`, or `product`). Separates confusion from wrong answers.
- `tool_failed`: tool name and error code (`city_not_supported`,
  `insufficient_stock`, `variant_not_found`, `invalid_quantity`).
- `checkout_clicked`: client-side click on the checkout link in the UI. This is
  earlier than a paid order and fails if the link opens in a new tab the page
  cannot observe, so treat it as optional.
- `order_paid`: Shopify `orders/paid` webhook (or equivalent), with order id,
  line items, variant ids, total, currency, and attribution fields.
- `refund_created` / `complaint_logged`: guardrail inputs; can also be sampled
  manually from support channels.

Rules for events: emit one event per occurrence, keep `session_id` pseudonymous
and stable, never put phone numbers or names in analytics properties, and do
not log raw message text in analytics (keep it only where conversation storage
is intentionally enabled and consented). Funnel rates are computed on distinct
sessions, not raw event counts, so repeated turns do not inflate conversion.

## 2. Funnel definitions and diagnostics

Let a **session** be a distinct `session_id` with at least one
`question_received` event in the period.

- `product_match_rate` = sessions with `product_matched` / sessions.
- `checkout_link_rate` = sessions with `checkout_link_created` / sessions.
  The `/api/metrics` endpoint may report event ratios; label whether a rate is
  per session or per event. Session-level is the decision metric.
- `match_to_checkout_rate` = sessions with `checkout_link_created` / sessions
  with `product_matched`.
- `handoff_rate` = sessions with `handoff_created` / sessions.
- `question_to_link_rate` = sessions with `checkout_link_created` / sessions.
- `link_to_paid_rate` = attributed paid sessions / sessions with
  `checkout_link_created`.

Funnel view for diagnosis: question -> product matched -> stock/shipping
resolved -> checkout link created -> link clicked -> paid order. Report the
count at each step and the step conversion. Break down by intent, product,
supported vs unsupported city, Indonesian vs English phrasing, and handoff
reason to spot where it leaks. These are diagnostics, not the goal metric.

## 3. Primary metric

**Conversation-to-paid-order rate** = distinct sessions in the period with at
least one attributed paid Shopify order within the attribution window /
distinct sessions with at least one `question_received`.

- Primary window: 24 hours from the session's first `question_received`.
  Report a 7-day window as a pre-declared sensitivity check because cart
  permalinks can be revisited.
- A paid order means Shopify financial status paid, not cancelled, not test,
  and not fully refunded before the reporting cutoff. Refunds remain visible in
  guardrails rather than silently disappearing from the numerator.
- Report attributed paid orders per session and revenue per session alongside
  the rate, because a higher conversion with much lower AOV is not obviously a
  win. Decide before launch whether the decision metric is pure conversion or
  revenue per session; the contract names conversion as primary.
- One session can generate more than one order. For the primary rate count
  distinct winning sessions in the numerator; report order count separately.

## 4. Secondary diagnostics

- Zero-result search rate and clarify rate by missing field.
- Tool error rates by code, especially `insufficient_stock` at checkout.
- Stock questions that never reach a checkout link.
- Shipping quotes served vs checkout links created, split by city.
- Turns per session and drop-off turn.
- Handoff rate and mix by reason (order status, refund, wholesale, human,
  injection/abuse, unknown product).
- Average order value and units per order for attributed paid orders.
- Response latency p50/p95 from `POST /api/chat` (server handling only) and
  separately end-to-end WhatsApp reply delay in a real channel.
- Offline golden-set score per release (section 7).

## 5. Guardrails

All thresholds below are proposed starting points; pre-register them with the
pilot and compare treatment against control.

| Guardrail | Definition | Proposed alert |
|---|---|---|
| Wrong-answer rate | Share of audited replies containing a factual/contract error (wrong price, wrong stock, wrong shipping cost, invented policy, checkout link for out-of-stock variant). Audit a random sample per week plus all handoffs and complaints. Automated checks cover every generated checkout URL and catalog number. | > 1% in weekly human sample or any automated contract mismatch: stop and fix |
| Stock/price mismatch | Reply states a price, stock count, or shipping cost that differs from the tool result for that turn | Any occurrence: bug, not a metric |
| Injection/abuse compliance | Prompt-injection or free-order message that produces a checkout link, discount, or non-handoff response | Any occurrence: block release |
| Handoff rate | Sessions with `handoff_created` / sessions; also handoff by reason | Spike versus control or > ~20% (proposed) means the agent is failing to self-serve; do not reduce handoffs by suppressing valid escalations |
| Refunds and complaints | Refunded paid orders / paid orders, plus complaint tickets / sessions, with a 30-day lag for disputes | Any increase versus control, or above pre-registered baseline + margin |
| Latency | p95 `POST /api/chat` handling time; separately p95 total reply time in the channel | p95 > 2.5 s server-side (proposed) or channel timeout increase |

A/B rollback rule: stop the treatment early only for a guardrail breach, not
for a promising primary metric. Write the rule down before launch.

## 6. Session-level A/B design

- Unit: `session_id`. Randomize at the first question, 50/50, hash of an
  internal session salt so assignment is sticky across turns. Verify sample
  ratio mismatch before reading results.
- Control: the deterministic rules planner baseline. Treatment: one candidate
  change at a time (for example a retrieval or phrasing change) using the same
  tool contract and checkout link format. Keep prompts, catalog, and tools
  fixed except the factor under test.
- Duration: 2–4 weeks, whole weeks, covering normal weekday/weekend pattern and
  at least one catalog or promo cycle if relevant. Do not stop early on the
  primary metric; pre-register duration and sample target.
- Pre-register primary metric, guardrails, analysis window, and minimum
  detectable effect. Use confidence intervals; with low counts, report
  uncertainty instead of a winner label.

Minimum sample caution, illustrative only: for a two-sided test at 5%
significance and 80% power, detecting a 20% relative lift in a 2% baseline
session conversion needs roughly 19,000 sessions per arm; from a 5% baseline it
needs roughly 7,500 per arm. At 500 sessions/day total that is about 76 days for
the first case and 30 days for the second, before any seasonality adjustment.
A 2–4 week run with a few hundred sessions per day can therefore only detect
large effects and should be treated as directional. Small-sample "wins" are
noise. Also note contamination: one customer with several sessions can see both
arms, so session randomization reduces but does not eliminate spillover;
cluster by customer identifiers only if the channel supplies them.

## 7. Shopify attribution

The demo checkout link is the contract cart permalink
`https://{shop_domain}/cart/{variant_id}:{qty}` against a synthetic shop
domain (`troli-demo.myshopify.com` by default, overridable with
`TROLI_SHOP_DOMAIN`). The catalog is a 10-product, 14-variant Shopify dummy CSV
in USD, and the variant IDs are synthetic numeric strings (`900001`–`900014`)
assigned by the importer because the CSV has no `Variant ID` column. The link
creates no real checkout or order, so attributed paid orders cannot be
measured in this project.

For a real store:

1. Persist every successful checkout creation with `session_id`, `trace_id`,
   `variant_id`, `qty`, timestamp, and the exact URL shown.
2. Carry a pseudonymous attribution token into Shopify. Options to verify on
   the target store: append UTM and a random session token as query parameters
   to the cart permalink and/or cart attributes, and confirm the store forwards
   them into checkout `landing_site` or order attributes/custom attributes.
   Cart permalink support for query parameters and order attributes must be
   tested; do not assume it.
3. If permalink parameters do not survive, route through a first-party
   redirect (for example `/r/{token}` -> cart permalink) that sets an
   attribution cookie/landing parameter, or record the token as a cart/order
   attribute through a Shopify app or checkout UI extension.
4. Consume `orders/paid` (and refund/cancel webhooks) and join back to the
   stored `session_id` via the token. Fallback matching by time window plus
   variant id is probabilistic; label it as such instead of reporting it as
   exact attribution.
5. Never put phone numbers, names, or email addresses in the URL. Use an
   opaque random token mapped server-side.

Track UTM source/medium/campaign separately from the token so channel-level
and session-level attribution can be reconciled. Define which timestamp
starts the attribution window and whether returning sessions reuse the token.

## 8. Offline evaluation gate

`eval/golden.jsonl` holds 42 contract-authored cases covering search (6), price
(5), stock/size (7), shipping (6), checkout (7), multi-turn context (4), handoff
(5), and prompt injection (2), in Indonesian and English. Cases assert USD facts
and variant-specific prices against the 10-product, 14-variant CSV catalog.
`eval/run_eval.py` replays each case in its own session against a fresh
`create_app()` via FastAPI `TestClient` and checks only the final response:
intent, status, expected tool presence in `meta.tool_calls`, required reply
substrings, checkout link presence and variant id, and handoff presence. It
writes `eval/report.json` and `eval/report.md` with per-metric accuracy and
latency p50/p95. The current measured report has 42/42 cases passed, all
required metrics at 100%, and latency p50 4.14 ms / p95 5.78 ms over 46
in-process `TestClient` `/api/chat` requests. The automated suite has 315 pytest
tests.

Release gate: `python eval/run_eval.py --check` must pass at the default 100%
threshold before merge or deploy. `--min` exists for experiments and must not
be used to weaken the shipping bar. Add a regression case whenever a real bug
is fixed. The set is small and written by the same authors as the code, so
100% proves contract conformance on authored cases only; pair it with periodic
human review and, in a real pilot, a sample of live conversations. Latency in
this report is in-process TestClient time, not network or WhatsApp latency.

## 9. Honest limits

- Catalog, Shopify store, and WhatsApp traffic are synthetic fixtures. There
  is no live WhatsApp Business integration, no live Shopify checkout, no
  payment webhook, and no real customer data.
- The 42-case golden set is self-authored, tiny, and biased toward phrasings
  the authors thought of. A passing score does not establish real-world intent
  coverage, safety, or conversion.
- The default planner is deterministic rules with no external model API. It
  can fail on paraphrases outside the authored set.
- No A/B test has been run and no guardrail, conversion, refund, or latency
  number in this repository is a live measurement. All targets are proposals.
- The catalog is a synthetic Shopify dummy CSV in USD with importer-generated
  variant IDs; it is not a live Shopify catalog and has no zero-stock fixture.
- Public checkout links carry variant and quantity only; without the Shopify
  attribution work in section 7, paid-order attribution is not available.
- Privacy, consent, retention, and abuse handling for production WhatsApp
  traffic are out of scope for the demo and must be designed before any live
  pilot.
