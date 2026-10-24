# RIG-4b visual evidence

These captures use the shipped UMD, the real Rig API, the `custom-nation` theme,
and the neutral sample catalogue. Barlow Condensed and Inter are served locally.
All five screens are captured at 390px and 1440px. The sample catalogue produces
three results and three distinct approved setup tiers; the middle tier has the
“Most chosen” badge. Results capture the selected state.

**Source comparison is blocked:** the cloud network returns CONNECT 403 for
Figma. No Figma frame exports or Figma credentials are available in this
workspace. The source column links to the design file, but does not substitute
implementation screenshots for original frames. Independent source-frame comparison remains unavailable. In the
[latest re-review](https://github.com/Tervory-AI/tervory-rig/pull/6#issuecomment-6352941643),
Claude confirmed items 1–8 and the frame 03/04/05 match. That is the reviewer's
comparison; the images here are captures of our implementation.

| Figma source frame | Implementation at 390px | Implementation at 1440px |
| --- | --- | --- |
| [01 · Search](https://www.figma.com/design/uRpPy3Hns0WxWZYTPwZ2ni/) — original export unavailable | ![01 at 390](screenshots/rig4b-01-search-390.png) | ![01 at 1440](screenshots/rig4b-01-search-1440.png) |
| [02 · Results](https://www.figma.com/design/uRpPy3Hns0WxWZYTPwZ2ni/) — original export unavailable | ![02 at 390](screenshots/rig4b-02-results-390.png) | ![02 at 1440](screenshots/rig4b-02-results-1440.png) |
| [03 · Setup](https://www.figma.com/design/uRpPy3Hns0WxWZYTPwZ2ni/) — original export unavailable | ![03 at 390](screenshots/rig4b-03-setup-390.png) | ![03 at 1440](screenshots/rig4b-03-setup-1440.png) |
| [04 · Can’t find it](https://www.figma.com/design/uRpPy3Hns0WxWZYTPwZ2ni/) — original export unavailable | ![04 at 390](screenshots/rig4b-04-missing-390.png) | ![04 at 1440](screenshots/rig4b-04-missing-1440.png) |
| [05 · Explore](https://www.figma.com/design/uRpPy3Hns0WxWZYTPwZ2ni/) — original export unavailable | ![05 at 390](screenshots/rig4b-05-explore-390.png) | ![05 at 1440](screenshots/rig4b-05-explore-1440.png) |

Additional proof: [swapped setup at 390](screenshots/rig4b-03-swap-390.png),
[1440](screenshots/rig4b-03-swap-1440.png), [quote receipt at 390](screenshots/rig4b-quote-390.png),
[1440](screenshots/rig4b-quote-1440.png).

The API browser tests assert font loading, one sample badge per screen, three
results, selected state, three tiers, Most chosen, the matched-parts note,
selected connector paths, “2 PARTS”, expansion of “+ 1 more fitted adapters”,
keyboard focus after expansion, approved swaps, quotes,
settled typeahead counting and no horizontal overflow at either width. Keyboard
and mock-catalogue regression tests run in the widget repository.

## Review follow-up (items 1–8)

The captures above were refreshed from the packaged UMD after the review fixes.
Graph branches initially show up to four API-returned parts, with themed fitted
category copy, expansion buttons when more returned parts are available, red selected connectors and prices
kept together. On mobile the connector trunk starts below the product details.
The Ask field wraps its full placeholder without a resize grip. The heading button returns
to setups; Escape and browser Back/Forward navigate between views without
an extra Back control.
Setup headings have no default h3 margin, the chosen placeholder reads PHOTO,
fit lines have one checkmark and Explore remains a quiet text link.

Element-level browser tests also cover missing randomUUID, failed crypto,
settled-query deduplication, cancelled debounce and in-flight searches, keyboard
expansion/collapse, category bounds and full Ask placeholder visibility at both
widths. These simulate older browser crypto capabilities in Chromium; they are
not a claim of testing historical Safari itself.

The founder approved item 8: the missing-product screen has exactly Link, Name,
Email and Phone, using Frame 04's existing field and primary-button tokens.
Missing or malformed email/phone errors appear immediately below their fields,
with accessible descriptions and focus on the first invalid field. Correction
clears the error; no quote request is sent until all four fields pass validation.
The phone travels in `contact.phone`, while the API's existing `note` is empty.

| Frame 04 validation | 390px | 1440px |
| --- | --- | --- |
| Missing email/phone | ![Missing contact fields at 390](screenshots/rig4b-04-missing-errors-390.png) | ![Missing contact fields at 1440](screenshots/rig4b-04-missing-errors-1440.png) |
| Invalid email/phone | ![Invalid contact fields at 390](screenshots/rig4b-04-missing-invalid-390.png) | ![Invalid contact fields at 1440](screenshots/rig4b-04-missing-invalid-1440.png) |

The browser checks run both themes at both widths and prove invalid forms make
no submission, corrected forms preserve all contact fields, and error text stays
next to its field without overflow. No source-frame export was supplied, so this
evidence still does not claim an independent pixel-perfect Figma match.

## Re-review: navigation and controls

The heading button, Escape and browser Back restore setups (including swaps) and
keyboard focus. Forward restores Explore, tiers, expanded branches and answers.
The browser stores only an opaque entry number; view/contact data stays in
widget memory. Existing retailer router fields and the page URL are preserved.
If history is unavailable or the retailer uses primitive router state, the
heading button and Escape still work inside the widget.

Enter sends Ask; Shift+Enter inserts a line break and IME composition is left
alone. Holding Enter or pressing again while the answer is pending cannot send
a duplicate. More is a button only when it reveals additional returned parts;
otherwise the remaining count is plain text. Its accessible name is its visible
text, with expansion communicated through `aria-expanded`.

After a link request is received, its Request button remains disabled and looks
disabled. Repeated submission of a sent request remains blocked.

| Sent request | 390px | 1440px |
| --- | --- | --- |
| Disabled Request button | ![Sent request at 390](screenshots/rig4b-04-missing-sent-390.png) | ![Sent request at 1440](screenshots/rig4b-04-missing-sent-1440.png) |

Local cloud checks: build/typecheck and lint, **21 unit + 25 Playwright tests**,
and **44 Tank quote/limiter/Postgres/browser/hosting tests** passed. The real API browser
journeys use the packaged UMD and capture every frame at both widths. GitHub
Actions remains paused for organization billing; both PRs stay draft and no CI
retry or workflow dispatch is requested.

Only entering setup or Explore pushes a browser history entry. Home, results
and not-found replace the current entry, so typeahead cannot trap a shopper in
search history. The heading control is a native button with a visually hidden,
themed “Back to setups” label. Its visible heading and layout are unchanged.
The regression test alternates five result/not-found searches with zero added
entries, then checks setup/Explore, clearing search, and Back/Forward.
