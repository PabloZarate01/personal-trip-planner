# Offer sources

Which sites and APIs were reviewed for `trip-offers`, what their robots.txt and terms say about automated access, and the decision. A source is added only when robots.txt allows the pages it needs, its terms don't forbid automated access, and it answers our client without a bot check. Prefer an official API when there is one.

Re-check before relying on an entry: sites change their rules.

## In use

| Source | Coverage | Checked | Notes |
|---|---|---|---|
| `theflightdeal` | Airfare deals, mostly from US cities, in USD | 2026-11-16 | robots.txt allows everything but `/wp-admin/`. No terms of use are published. Listing pages are plain HTML. Listings carry no travel dates. |
| `manual` | Offers you checked yourself, any route | – | A local TOML file, no network. This is the way to track routes the reviewed sources can't cover, such as GDL → Tokyo. |

## Reviewed for departures from Mexico (2026-11-16)

The goal was deals leaving Mexico (for example GDL → Tokyo). None qualifies today, so the `manual` source covers these routes.

| Source | What it is | robots.txt | Terms and access | Decision |
|---|---|---|---|---|
| Secret Flying (secretflying.com) | Deal blog with pages per departure city, including Mexico City | Allows deal pages; `Crawl-delay: 1` | The feed, category and departure-city pages answer automated clients with a Cloudflare challenge (HTTP 403, "Just a moment"). The terms pages return 403 too, so they couldn't be read. | **Not used.** The tool stops at bot checks and never works around them. |
| Promodescuentos (promodescuentos.com) | Mexican community deals site, all categories | Allows `*`, but disallows AI crawlers by name (ClaudeBot, GPTBot, anthropic-ai and others) | The only RSS feed covers all categories; there is no flights feed. No terms page found. | **Not used.** The site opts out of AI agents, and this tool mostly runs on behalf of Claude. |
| Volaris (volaris.com) | Airline | Allows the promo pages | The site renders with JavaScript (a browser would be needed), and the terms page didn't render outside a browser. Doesn't fly to Japan. | **Not used.** |
| Viva Aerobus (vivaaerobus.com) | Airline | Disallows search and booking paths | Terms exist at `/es-mx/legal/terminos-y-condiciones` but render with JavaScript only. Promotions are HTML pages with no feed. Doesn't fly to Japan. | **Not used.** |
| Aeroméxico (aeromexico.com) | Airline | `/robots.txt` returned a maintenance page | Not evaluated further. | **Not used.** |
| KAYAK (kayak.com.mx) | Flight search | Mixed rules | The terms (section 9, updated 2024-12-20) forbid using automated systems or software to extract data, and forbid getting around robots exclusions. No public API. | **Not used.** |
| Skyscanner (skyscanner.com.mx) | Flight search | Many crawler-specific rules | The Travel API is partner-only: established businesses apply and are reviewed. The terms page didn't render outside a browser. | **Not used.** |
| Despegar (despegar.com.mx) | Online travel agency | Long disallow list | Automated requests got HTTP 403 or no answer. | **Not used.** |
| Amadeus Self-Service APIs | Official flight search API | – | The self-service portal was decommissioned on 2026-07-17 (reported by PhocusWire and migration guides). Flight search now needs an Enterprise contract. | **Not available.** |
| Kiwi.com Tequila API | Official flight search API | – | Its page didn't render outside a browser, so access for individual developers couldn't be confirmed. | **Not verified.** |
| Travelpayouts / Aviasales Data API | Official API with cached prices for any route and specific dates, including GDL → TYO | – (API) | The token is free after registering as an affiliate partner. Under the network's terms (2025-11-28), the API is a promotional tool. Partners use it on web resources they run, to send visitors to travel offers, and may not use it in ways that don't serve the network's goals (sections 3.6 and 5.1). Responses have no booking links; the docs say the data is cached and meant for static pages. | **Not added by default.** A private tool that shows prices only to its owner fits these terms poorly. It could be added as an opt-in adapter that needs your own token, if you accept that. |

## How to propose a source

1. Read its robots.txt and terms of use, and check for an official API or feed.
2. Request a listing page with the tool's User-Agent and confirm there is no bot challenge.
3. Add a row here with the date, then follow "Adding a source" in the README.
