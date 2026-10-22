# Rig public API (contract the widget builds against)

Base URL from the embed (`api-base` attribute). Every request carries the retailer's publishable key in `X-Rig-Key`. JSON only. Prices are `{ "amount": 12345.00, "currency": "ZAR", "indicative": true }` — never a breakdown.

| Call | Returns |
| --- | --- |
| `GET /v1/rig/search?q=&limit=` | `{ results: [{ id, name, brand, category, image, price, attributes }] }` |
| `POST /v1/rig/search-events { event_id, no_results }` | `{ counted }` — one-off UUID for a settled search, deduplicated for 24h per tenant. No query or visitor identity. |
| `GET /v1/rig/products/{id}` | one product with `attributes` and `categories_that_fit: [{ category, count }]` |
| `POST /v1/rig/setups { product_id }` | `{ setups: [{ tier, label, parts: [{ role, product }], total, why, badge? }] }` — tiers and labels come from the engine. `why` is an array of lines. `badge` is optional display text. |
| `POST /v1/rig/swap { setup, role, commit? }` | `{ options: [product], setup }` — alternatives for one part that still fit, plus the setup that was sent with `total` priced by the server. `commit: true` counts a chosen swap; opening the picker does not. |
| `GET /v1/rig/graph/{product_id}` | `{ centre: product, branches: [{ category, count, products: [product] }] }` |
| `POST /v1/rig/ask { product_id, setup?, question }` | `{ answer, cites: [product_id] }` — answers only from catalogue and fitment data |
| `POST /v1/rig/link-quote { url, note, contact? }` | "Can't find it": the same acknowledgement as a quote. The widget collects name and email so the retailer can reply and create an Odoo draft. |
| `POST /v1/rig/quote { setup or product_id, contact }` | `{ request_id }` — the retailer's handoff happens server-side |

Errors: `{ error: { code, message } }` with HTTP 4xx/5xx. The mock in `widget/src/mock/` must implement every call with the same shapes.

## Fields the widget reads

Product `attributes` may include:

- `sample` (boolean) — when true, the widget labels the item SAMPLE DATA
- `summary` (string) — short line under the name
- `detail` (string) — secondary line on the chosen strip
- `match_note` (string) — sentence on the chosen strip

A setup may include `badge` (string), for example "Most chosen". `why` is an array of lines: the fit checks, a short explanation, then a longer reason.

`POST /v1/rig/swap` returns the re-priced `setup`, including `total`. The widget shows that total. It does not add part prices itself.

## Quote acknowledgement

`request_id` means Rig stored the request. Optional `delivery` is `pending`,
`sending`, `sent` or `needs_person`. Shopper receipt copy confirms storage and
says the store will be in touch; it does not claim the handoff succeeded. The
widget never renders `portal_url` or internal delivery errors. Delivery status
and retailer attention remain available to the authenticated retailer flow.

The widget reports a search once it settles: 750ms after a successful response
with no further edit, or immediately on explicit submission/product selection.
The 250ms typeahead GET requests themselves do not count. Repeated submission
of the same settled result, including an edit back to the last counted query,
does not count again. Leaving search cancels pending requests and timers.
Receipt IDs use `getRandomValues` when `randomUUID` is unavailable; analytics
failures cannot prevent search. A fresh settled query gets a fresh
one-off UUID; it is neither a visitor ID nor persisted in browser storage.

The server counts settled searches, setup requests, committed swaps, stored
quotes and empty settled results per tenant/day. It stores no visitor identifier,
IP, cookie or contact in analytics. Search receipts expire after 24 hours;
aggregates remain. Existing server search recall is a separate system. There is
no analytics SDK. Receipt copy comes from the retailer theme's `quoteSent`,
`quotePending` and `quoteNeedsPerson` fields.

Public rate limits are separate from analytics: 60 requests/minute per
client/route (10 for Ask), a combined 5/minute quote/link-quote budget, and tenant
browsing ceiling of 6000/minute. Above 600 eligible quotes/minute per tenant,
quotes are saved for retailer attention (`needs_person`), with delivery held
until an admin resumes it. Counters survive
restarts/replicas in Postgres. HTTP 429 carries a CORS-exposed `Retry-After`.
Clients sharing an address share that allowance; browse throttling does not use
the quote budget. The server trusts forwarded addresses only from configured
proxy peers and retains only short-lived, tenant/minute-salted HMAC counters.

## Missing-product form

The approved shopper form has Link, Name, Email and Phone. All four are required
in this form. Missing or malformed email/phone shows a themed inline error,
`aria-invalid` and `aria-describedby`; submitting focuses the first invalid
field and sends no request. Correcting the field clears its error.

Email uses the browser email syntax check plus a dotted domain. Phone permits
7–15 digits, an optional leading +, spaces, dots, hyphens and balanced area-code
parentheses; it does not assume a country or verify that a number is assigned.
The widget sends the trimmed number as `contact.phone` and an empty `note`.
This changes the missing-product UI only; the existing API contact contract and
product/setup quote dialogs remain compatible.


## Widget navigation and keyboard

Explore's heading button returns to setups. Escape closes an open quote/swap first,
then returns from Explore. Browser Back and Forward restore views, setup choices
and focus. History state contains an opaque per-widget entry number, not queries,
contacts or catalogue data; view snapshots live only in element memory. The
widget preserves the host URL and existing object-valued router state. If the
History API cannot be used, heading/Escape navigation still works.

In Ask, Enter sends and Shift+Enter adds a line break. IME composition does not
send a question. The textarea cannot be resized. A More button reveals only
additional API-returned parts; when all returned parts are already visible, any
remaining catalogue count is plain text. After a link quote is sent, Request is
visibly disabled. Searching replaces the previous search/form state.

Only entering setup or Explore pushes a browser history entry. Home, results
and not-found replace the current entry, so typeahead cannot trap a shopper in
search history. The heading control is a native button with a visually hidden,
themed “Back to setups” label. Its visible heading and layout are unchanged.
The regression test alternates five result/not-found searches with zero added
entries, then checks setup/Explore, clearing search, and Back/Forward.
