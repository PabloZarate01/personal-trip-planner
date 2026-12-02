# personal-trip-planner

Claude skills and tools for planning personal trips: domestic, local, and international.

## Structure

```
skills/
└── travel-planner-pro/SKILL.md   # Main planning skill
scripts/trip_offers/              # `trip-offers` CLI: offer sources and shared library
├── lib/                          # HTTP client, robots.txt, rate limiter, on-disk cache
└── sources/                      # One module per source
scripts/trip_calendar/            # `trip-calendar` CLI: days off and trip windows
scripts/trip_app/                 # `trip-planner web`: local web app (FastAPI, Jinja2, HTMX)
tests/
├── fixtures/<source>/            # Saved, trimmed pages and API responses used by tests
└── ...
```

## Installing the skill

Copy `skills/travel-planner-pro` into your Claude skills directory (for example `~/.claude/skills/`), or upload it through Claude's skill settings.

## Web app

`trip-planner web` runs a small web app on your computer to browse what the tools find. It needs Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run trip-planner web              # opens http://127.0.0.1:8765
uv run trip-planner web --port 9000 --no-browser
uv run trip-planner paths            # where your config, saved offers and page cache live
```

- **Calendar**: your days off for the year, the trip windows around them, and for each window the exact vacation days to request. "Plan it with Claude" gives you a request to paste into Claude with the skill installed.
- It reads the same config as `trip-calendar` (see below). If there is none yet, it offers to create one.
- Your trips appear on the calendar too: a bar under each trip's days, and a ring on the vacation days its summary lists in `vacation_days`. The side panel shows how many vacation days your trips plan to use and points out listed days that are already off, and work days inside a trip that aren't listed.
- **Trips**: the plans the skill saved to your notes, grouped into happening now, upcoming, ideas, and past. A list shows the reservations to act on, by deadline, across all trips. Each trip opens on **What's missing** (below), next to a **Timeline** tab and a tab for each of its notes (summary, itinerary, reservations, budget, logistics), rendered from Markdown, with a link to open them in Obsidian. The page reloads by itself when a note changes, and has a Refresh button. The first time, the app asks where your trips folder is (usually `trips/` in your vault). It only reads that folder.
- **What's missing**: one list of everything a trip still needs, from all of its notes, earliest deadline first. Each item links to its file and line. It reads:
  - unchecked boxes and plain items under `## Pendientes` (or `## To do`); items that ask to decide or confirm something are marked as decisions;
  - lines that say to verify a time, or that sources differ, under `## Horarios verificados` and `## Itinerario`;
  - rows and lines of the itinerary's day headings that say to verify, or whose time is still open ("Por definir");
  - unchecked boxes, and dated lines due in the next 60 days, under `## Flujo` or `## Recordatorios`;
  - reservations that aren't booked, and booked ones whose notes ask to confirm something.

  Headings are matched by their first words, without case or accents. Dates can be `2027-01-15`, `15 ene`, `1 de marzo de 2027` or `Apr 21`; a date without a year takes the year closest to the trip. A section the app recognizes but can't read (a `## Pendientes` with no list, say) is listed under "Couldn't read" instead of being dropped.
- **Timeline**: the trip day by day, as a card per day with its times, what happens and the details, an icon for flights, trains, border crossings and check-ins, and where you spend the night. Exact times stand out; approximate ones (`~07:30`) and parts of the day ("Tarde") are softer. Days are grouped into stages by where the nights are spent ("Tokio · 3 nights"), and a stage shows the stay booked there: a reservation whose item names a kind of lodging (hotel, hostal, hospedaje, Airbnb, ryokan…) and the place, such as `Hotel Tokio, 3 noches`, with its status. A strip of dates at the top jumps to each day. Days with a plan B show "Alt." and keep it folded under "Plan B"; days with a time to verify or still open show "Verify". Today's day is marked during the trip. It reads:
  - a `##` heading per day, such as `## Sábado 17 · Lisboa → Oporto` or `## Day 1 · Thu Apr 22`, placed within the trip's dates. Parts between ` · ` are shown as tags (`## Jueves 22 · Festivo · Llegada`). Under it, a `Hora | Qué | Detalle` table, a list, or text. `**Anchor:**` and `**Alternative:**` (or `Alt.:`, `Plan B:`) mark the plan and its fallback, also inside a detail cell;
  - an overview table with a day column and a "where you sleep" column (`Día | Dónde duermes`) for each night;
  - when no note has day headings, `**Día N:**` lines under `## Itinerario`, with `Alt.:` lines under each day.
- **Easier-to-read notes**: note tabs keep the note as written and only change how it shows:
  - a table cell, list item or paragraph that starts with `Recommended:` or `Recomendado:` (with or without `⭐` and bold) gets a "Recommended" badge, and its row or item is highlighted;
  - in a table whose first header is `#`, the numbers in that column show as rank chips (1, 2, 3);
  - a long table cell, or a long paragraph or list item on one line, shows its first part (up to the first `:`, `.` or `;`) and folds the rest under "More details". Paragraphs of several lines stay whole, so What's missing can link to each line.
- **Offers and trips together**: link any saved offer to an upcoming trip, and the trip page lists it under Flights. Both pages have links that open the same search on KAYAK, Skyscanner and Despegar, so you can check prices there by hand (those sites can't be read automatically; see [docs/sources.md](docs/sources.md)).
- **Offers**: fetch deals from any source in the background, then filter them by origin, destination and price. Each fetch is saved, so later fetches show when a fare went up or down. Fetches run one at a time and follow the same rules as `trip-offers` (robots.txt, rate limit, cache, no bypassing bot checks). Filters cover departure and return dates and trip length; offers whose source publishes no dates are listed apart, under "Dates not confirmed". Prices can also be shown in your currency at a rate you set, with the date you checked it (for MXN the rate starts at USD=18.6).

It is local only:
- It listens on `127.0.0.1` and answers only requests addressed to a loopback host, so other machines and DNS-rebinding tricks can't reach it.
- It refuses requests that change something unless they come from its own pages.
- It shows your notes as Markdown with raw HTML escaped, so a pasted `<script>` can't run.
- It has no login, so don't expose it with a public tunnel or reverse proxy. The one supported way in from another device is your own tailnet, below.

### Open it from your phone (Tailscale)

[`tailscale serve`](https://tailscale.com/kb/1312/serve) can forward HTTPS from your tailnet to the app, so your phone and other devices signed in to your Tailscale account can open it. The app still listens only on `127.0.0.1`. Don't use `tailscale funnel`: that publishes it on the internet.

1. Find this machine's name: `tailscale status --json`, field `Self.DNSName` (for example `my-mac.example-tailnet.ts.net`). HTTPS certificates must be enabled for the tailnet in the Tailscale admin console.
2. Add it to the app's settings file (`trip-planner paths` prints where it is), then restart the app:

   ```toml
   [web]
   tailnet_hosts = ["my-mac.example-tailnet.ts.net"]
   ```

   Only names ending in `.ts.net` are accepted; the app keeps refusing every other host name.
3. Run `tailscale serve --bg 8765` and open `https://my-mac.example-tailnet.ts.net/trips` on the other device. `tailscale serve reset` turns it off.

Anyone on your tailnet can then read your trips and start fetches, so don't share the machine with other people's devices.
- It keeps no data in the repository. App settings (the trips folder, the currency) go in `~/.config/trip-planner/app.toml`. Saved offers go in a SQLite database in your data folder (`~/.local/share/trip-planner/app.db`, or `$XDG_DATA_HOME/trip-planner`, or `$TRIP_PLANNER_DATA_DIR`). The Offers page has a button to delete them. When a new version of the app changes the database layout, it first saves a copy next to it (`app.db.v1-<date>.bak`).

### Everyday copy

To keep a stable copy running while you work on the repository, install it with one command:

```bash
scripts/deploy-local.sh           # on main: pull, run the tests, install, restart
scripts/deploy-local.sh --here    # install the current checkout as is (any branch)
```

What the script does:
- **CLIs:** installs `trip-planner`, `trip-calendar` and `trip-offers` as a [uv tool](https://docs.astral.sh/uv/concepts/tools/). It's a copy, so editing the repository or switching branches doesn't change it.
- **Skill:** copies `skills/travel-planner-pro` to Claude Code (`~/.claude/skills`, or `$CLAUDE_SKILLS_DIR`). It also builds `dist/travel-planner-pro.zip` to upload to claude.ai, and tells you when the skill changed.
- **Web app (macOS):** keeps `trip-planner web` running with a launchd agent (`local.trip-planner.web`). The app starts at login and restarts if it stops; logs go to `~/Library/Logs/trip-planner/`. Set `TRIP_PLANNER_PORT` to change the port from 8765. On other systems, run `trip-planner web` yourself.

It never touches your config or data. Run it again after every merge to update.

Pages are rendered by the server and enhanced with [HTMX](https://htmx.org) 2.0.11, which is included in `scripts/trip_app/static/vendor/` (0BSD license). There is no JavaScript build step.

### On an always-on server

To keep the app up while your laptop is off (on a trip, say), run it on a Linux server you reach over SSH and over Tailscale. The server needs Docker and Python 3.11+, and a copy of your notes that stays in sync, for example a git clone of the vault that your devices push to.

1. On the server, create `~/.config/trip-planner/app.toml` with `trips_dir` pointing at the server's copy of your trips folder. Copy `calendar.toml` there too if you use the Calendar, and your `~/.local/share/trip-planner/app.db` if you want your saved offers. For a consistent copy of the database while the app runs, use `sqlite3 app.db ".backup copy.db"`.
2. From this repository, run:

   ```bash
   scripts/deploy-server.sh my-server --tailnet-port 8765
   ```

   It builds a wheel, builds a Docker image on the server and runs it as the container `trip-planner`, which restarts with the server. Run it again to update.
   - The app listens on the server's `127.0.0.1:8765` only (`--port` changes it), not on the LAN or the internet.
   - Your notes are mounted read-only, so the app can't change them.
   - `--tailnet-port` publishes it with `tailscale serve` on its own HTTPS port, inside your tailnet only, so it doesn't clash with other apps on the server. If Tailscale asks for root, the script prints the one `sudo tailscale serve …` command to run.
3. Add the server's Tailscale name to `tailnet_hosts` in its `app.toml`, as in "Open it from your phone" above, and run the script again. Then open `https://my-server.example-tailnet.ts.net:8765/trips`.

## Work calendar

`trip-calendar` reads the days off at your job and finds trip windows around them: long weekends that cost no vacation, and longer trips bridged by a few vacation days. The skill uses it to suggest dates.

```bash
uv sync
uv run trip-calendar init              # writes ~/.config/trip-planner/calendar.toml
uv run trip-calendar days-off --year 2027
uv run trip-calendar windows --year 2027 --max-vacation 3
uv run trip-calendar windows --from 2027-12-01 --to 2028-01-15 --format markdown
```

Your config describes where you work, so it stays outside the repository. `trip-calendar path` prints where it is read from; set `TRIP_CALENDAR_CONFIG` or pass `--config` to use another file. The file sets your weekend days, how many vacation days you have left, and where your days off come from:

| Source | What it adds | Access |
|---|---|---|
| `holidays` | Your country's public holidays (`country = "US"`, `"MX"`, …), optionally for one state, minus any you `exclude` | Built in, from the [holidays](https://github.com/vacanza/holidays) package; no network |
| `ics` | All-day events from an `.ics` file: your company's holiday calendar, or your country's public holidays exported from your calendar app | Local file, no network |
| `[[days_off]]` | Dates you type in yourself, such as a year-end closure | No network |

How windows are chosen:
- A window is a run of days off, possibly joined to nearby runs by vacation days. It must include at least one day off that falls on a work day, so plain weekends are not listed.
- For each day off, only the best trade-offs are kept. A window is dropped when another one around the same day off is at least as long and costs no more vacation.
- Windows are cut at the edges of the range. Use `--from`/`--to` to plan across New Year.
- Public holidays include the observed day when one moves off a weekend (for example a US holiday on a Saturday observed on Friday). Always confirm days off with your employer before booking.

## Offer scripts

`trip-offers` fetches published travel deals so the skill can cite current prices. It needs Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run trip-offers sources
uv run trip-offers fetch theflightdeal --pages 2 --to japan --max-price 900
uv run trip-offers fetch theflightdeal --format markdown   # or json
```

| Source | What it covers | Access |
|---|---|---|
| `theflightdeal` | Airfare deals, mostly from US cities, in USD | Public listing pages; robots.txt allows crawling |
| `manual` | Offers you checked yourself, for routes no source covers (for example GDL → Tokyo) | A local TOML file outside the repo: `trip-offers manual init` writes it, `trip-offers manual path` shows where |

Why only these: [docs/sources.md](docs/sources.md) lists every site and API reviewed, including ones with departures from Mexico, and why each was or wasn't added.

Filters:
- **Places:** `--from` and `--to` understand airport codes, city names in English or Spanish, regions and countries. `GDL`, `Guadalajara` and `Jalisco` find the same offers; `Japón` finds an offer to Tokyo; `NRT` finds one that only says "Tokyo". Text that isn't a known place is matched as plain text. The place table is in `scripts/trip_offers/places.py`.
- **Dates:** `--depart-between 2027-04-22..2027-04-28`, `--return-between …`, `--min-days` and `--max-days`, where the trip length counts both the departure and return days. Many sources publish no travel dates. Those offers are held back with a note on stderr; `--include-undated` shows them.

Prices are whatever the source published at fetch time. Always verify them on the airline or agency site before booking.

### How the scripts behave

- **robots.txt first.** Each request is checked against the site's robots.txt. A disallowed URL exits with code 3 and no request is sent.
- **No bypassing.** If a site answers with a bot challenge (for example a Cloudflare "Just a moment" page), the command stops with exit code 3. It does not retry or use a browser to get around it.
- **Rate limit.** There are at least 2 seconds between requests to the same host (`--min-interval`); a larger robots.txt `Crawl-delay` wins.
- **Cache.** Pages are cached on disk for an hour, in `~/.cache/trip-offers` (or `$XDG_CACHE_HOME/trip-offers`, or `$TRIP_OFFERS_CACHE_DIR`), never in the repo. Use `--refresh` to fetch again, `--no-cache` to skip the cache, and `trip-offers cache clear` to empty it.
- **User-Agent.** Requests identify as `personal-trip-planner/<version>`. Set `TRIP_OFFERS_CONTACT` to a URL or email to append it, so site operators can reach you.

### Development

```bash
uv run ruff check . && uv run ruff format --check .
uv run pytest                # offline, uses tests/fixtures (includes the web app)
uv run pytest -m network     # also checks the live sites still match the parsers
```

Adding a source: create `scripts/trip_offers/sources/<name>.py` with a pure `parse_*` function and a class with `fetch(client, options)`, register it in `sources/__init__.py`, and save trimmed pages under `tests/fixtures/<name>/`. Check the site's robots.txt and terms first, prefer an official API when one is offered, and document what you checked in the module docstring.

## Personal data

This repository contains code, instructions, and templates only. Real trip data belongs in your own notes or vault, not in this repo. The same goes for your work calendar and the offers you fetch: the tools keep them in your config and data folders (`trip-planner paths` lists them), and `.gitignore` blocks `calendar.toml` and `*.db` in case you copy them here.

## Contributing

Issues and pull requests are welcome. Keep code, comments, and documentation in English.

## License

MIT. See [LICENSE](LICENSE).
