# RIG-4b visual evidence

These captures use the shipped UMD, the real Rig API, the `custom-nation` theme,
and the neutral sample catalogue. Barlow Condensed and Inter are served locally.
All five screens are captured at 390px and 1440px. The sample catalogue produces
three results and three distinct approved setup tiers; the middle tier has the
“Most chosen” badge. Results capture the selected state.

**Source comparison is blocked:** the cloud network returns CONNECT 403 for
Figma. No Figma frame exports or Figma credentials are available in this
workspace. The source column links to the design file, but does not substitute
implementation screenshots for original frames. Exact visual parity and the
requested side-by-side source-frame images remain unverified. Claude’s explicit
frame-by-frame discrepancy list has been applied and tested.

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
connector paths, “2 PARTS”, expansion of “+2 more”, approved swaps, quotes,
settled typeahead counting and no horizontal overflow at either width. Keyboard
and mock-catalogue regression tests run in the widget repository.
