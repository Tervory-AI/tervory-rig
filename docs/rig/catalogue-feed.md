# Feeding Rig a brand's catalogue

Two sheets per brand. CSV or Excel, one row per item, the first row exactly as the templates in `templates/`.

## 1. `products`: what the brand sells
| Column | Required | Meaning |
| --- | --- | --- |
| `sku` | yes | The brand's own product code. Unique per brand. Re-importing the same sku updates it. |
| `gtin` | no | Barcode (EAN/UPC) if known. |
| `name`, `brand`, `category` | yes | Category is free text but keep it consistent (e.g. `rifle`, `optic`, `mount`). |
| `price`, `currency` | yes | The shopper-facing indicative price. Never cost or margin. |
| `image_url`, `product_url` | image yes | Public links. |
| `family` | no | Groups models that take the same parts (e.g. a platform). Parts can then fit the whole family at once. |
| `active` | yes | `yes`/`no`. `no` hides it without deleting. |
| `attributes` | no | Measurable facts that decide fit, as JSON: thread, rail, tube size, length, calibre, bolt pattern… |

## 2. `fits`: what goes with what (the valuable part)
One row per "this part fits that". Fill **either** `fits_sku` (one product) **or** `fits_family` (a whole family), and optionally a `rule` the two must share (e.g. `{"rail": "picatinny"}`).
- Rows we import from the brand are trusted.
- Rows Rig suggests itself are held back until a person approves them. A shopper only ever sees approved fits.

## How it gets in
- **Now:** send Claude the two sheets (attach them in chat or drop them in Drive). Claude checks them and adds them to Rig by pull request; you merge; Rig loads them on its next start. Rejected rows come back with the row number and the reason.
- **Later, per brand:** a feed URL (Shopify, WooCommerce or a Google Merchant feed) pulled every night, so prices and stock stay current without anyone re-sending sheets.
- **From R5 (3D):** one `.glb` (or the CAD/STEP file) per part, named by `sku`, plus permission to render it.

## Supplier feeds and prices (Custom Nation and any store that sells supplier stock)
Rig never asks anyone to type a dollar cost. Each supplier is connected once, in the store's Rig settings, with the supplier's own read-only API key. Tank keeps the key sealed and pulls the feed every night at 03:00 UTC.

What is filled in per supplier (Gate 4):
| Setting | Example | Why |
| --- | --- | --- |
| Feed address | `https://api.supplier.com/catalogue.json` | Same site as the supplier, HTTPS, no query string. |
| Sign-in | API key (bearer), user and password (basic), or a Shopify access token | The supplier's read-only key. Never pasted in chat or a file. |
| Format | CSV, TSV, JSON, XML or Excel | Shopify and WooCommerce are JSON; Google Merchant is XML. |
| Currency | `USD`, `CAD` or `EUR` | The currency of the supplier's cost price. |
| Country | `US`, `CA`, `DE`… | Picks the price rule: US and Canada, or EU (no import duty). |
| Price basis | `cost` | The feed's price is the supplier's cost to us; Rig applies the formula. |
| Column mapping | sku, name, price, stock… | Confirmed once in the settings screen before the first pull. |

The exchange rate is not a setting. Every six hours Rig reads the European Central Bank's euro reference rates (published each working day, no key needed), works out each supplier currency to Rand, saves it with the date, and reprices the whole catalogue with the store's formula. If the source has not published for more than a week, Rig keeps the last rates and prices. The founder can still fix a rate by hand for a store; that store then stays on the fixed rate until it is switched back to live.
