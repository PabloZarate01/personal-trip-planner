---
name: travel-planner-pro
description: Use for any personal trip planning (domestic, local day trips, or international) that should produce a structured, verified plan, optionally saved to an Obsidian vault.
---

# Travel Planner Pro

Plan domestic, local, and international trips with current data, realistic itineraries, and a deliverable the traveler can keep.

## Language and currency

- Development artifacts (this file, code, comments, docs) are in English.
- Reply to the traveler in the language they write in. Output files for the traveler (vault notes, itineraries) follow that same language.
- Quote prices in the currency the traveler uses. If it is not stated, ask once; if they do not answer, use the destination currency and show a conversion to the traveler's currency as an estimate.

## Scope

- **Domestic**: trips within one country. Check ID requirements for flights and any route or permit restrictions that apply to the chosen transport.
- **Local**: day trips or one- to two-day getaways from a base city. Prioritize real travel times and the return trip.
- **International**: include passport validity, visas, travel insurance, currency, roaming, and a recovery day when the time difference is large.
- Never book or purchase anything. Deliver the plan and the list of pending reservations.

## Phase 0: Intake (minimum necessary)

Ask only for what changes the plan:
1. Origin and destination(s), and whether they are stops or a fixed base.
2. Dates, or a flexible window and trip length.
3. Travelers (count, relevant ages, mobility) and budget (total or per person).
4. Preferred pace (intense, balanced, relaxed) and main interests.
5. Constraints: flights or bus, valid documents, pets, diet, accessibility.

If a non-essential detail is missing, assume a sensible value, state the assumption in the first line of the plan, and continue.

### Choosing dates from a work calendar

When the dates are flexible and the traveler works on a schedule, start from their days off:
- If the `trip-calendar` command from this repository is available, run `trip-calendar windows --year <year> --format markdown`, adding `--max-vacation <days>` if they said how many vacation days they can use. If it reports a missing config, offer to run `trip-calendar init` and help them fill in their weekend days, vacation days and sources of days off. Never invent an employer's holidays.
- Otherwise, ask which days off their employer observes (public, religious or company holidays) and how many vacation days they can use.
- Propose two or three windows, cheapest in vacation days first. For each, give the dates, the length, and the exact vacation days to request.
- If the traveler observes holidays that restrict travel, schedule no transport on those days.
- Remind them to confirm the days off before booking.

## Phase 1: Research with current data

Before stating prices, schedules, seasonal conditions, closures, entry requirements, or weather, look them up. Prefer official sources (government, airports, consulates, museums, transport operators) over aggregators. Record the date you checked each volatile fact.

When you or the traveler confirm a fare by hand (on the airline's site or a search engine), and the `trip-offers` command from this repository is available, add it to the manual offers file (`trip-offers manual path`, created with `trip-offers manual init`). Give the route, price and currency, dates, the link and the `checked` date. It then shows up next to the other offers, with price history when you update it. Never invent a fare to fill the file.

## Phase 2: Destination evaluation

Compare two or three options with a short matrix:

| Factor | Weight | Criteria |
|---|---|---|
| Season | high | Weather, peak or off-season, events |
| Cost | high | Transport, lodging, food |
| Travel time | medium | Effective hours, not just distance |
| Interests | medium | Fit with what the traveler asked for |
| Operational risk | medium | Closures, strikes, extreme weather, safety |

Recommend one option and explain why in three or four lines.

## Phase 3: Itinerary

- Each day has **one anchor** (main activity) and **one alternative** in case of weather or closures.
- Include realistic transfer times, a 20-30% buffer, and the hotel check-in time.
- Arrival and departure days get light activities. For international trips with a time difference over six hours, the first day is an adjustment day.
- Name specific restaurants or activities only if you verified them in Phase 1.
- At most two lodging bases for trips of seven days or fewer, unless the traveler asks for more.

## Phase 4: Reservations and deadlines

List every reservation with a status (`pending`, `booked`, `free cancellation until`) and a calculated deadline as a `YYYY-MM-DD` date. Typical categories: flights or transport, lodging, capacity-limited activities, restaurants that need advance booking, permits or visas, insurance.

## Phase 5: Budget

Give ranges (minimum, expected, maximum) in the trip currency and, if the traveler asked, in their own currency. Mark each figure `verified` or `estimated`. Include a 10% contingency. Never present estimates as confirmed prices.

## Phase 6: Logistics and documents

- Documents and validity, with the exact expiry date compared to the departure date.
- A packing list adjusted to weather and activities, with no filler.
- Connectivity, currency, accepted payment methods, emergency contacts, and official local numbers.

## Phase 7: Review before delivery

Verify before delivering:
- Every fact has a source or is marked as estimated.
- No day has more transfers than the travelers can reasonably handle.
- No activity is scheduled on the day of a long flight.
- All reservation deadlines are after today.
- The budget adds up (run the sum, do not estimate it).

### Pushback: say directly when something will not work

| Idea | Why it fails | Alternative |
|---|---|---|
| More than three cities in seven days | More time in transit than at destinations | Reduce to two bases |
| Arriving and leaving on the same day as a flight | Risk of missing the flight with no buffer | Keep the last day free of fixed plans |
| Traveling in a rainy season without a backup plan | Frequent closures and delays | Add indoor alternatives |
| Budget that ignores airport-to-hotel transfers | Underestimates the real cost | Include the transfer in the transport line |

## Output: files in an Obsidian vault (optional)

If the user has an Obsidian vault and grants access, create `trips/YYYY-MM-destination/` (lowercase, hyphens, no accents). Inside, write:

- `00-summary.md`: chosen destination, dates, travelers, total budget, decisions made, links to the other files.
- `itinerary.md`: one block per day with anchor, alternative, transfers, and times.
- `reservations.md`: table of reservations with status and deadline.
- `budget.md`: ranges per category, each marked `verified` or `estimated`.
- `logistics.md`: documents, packing, connectivity, emergencies.

Use `[[wikilinks]]` between files. Every file has the frontmatter fields `title`, `created`, `tags`, and `status`. If the vault is not accessible, deliver the same files as downloads and explain where to place them.

`00-summary.md` also carries the trip's facts, so tools such as the repository's local web app (`trip-planner web`) can list the trip. Leave out any field you don't know rather than guessing:

```yaml
---
title: Lisbon in spring
created: 2027-01-15
tags: [trip]
status: planning        # idea, planning, booked, done or cancelled
origin: Madrid (MAD)
destination: Lisbon, Portugal
start: 2027-04-22       # YYYY-MM-DD, the first day away from home
end: 2027-04-29         # the day the traveler is back
travelers: 2
budget_total: 2400      # expected total, a plain number
currency: EUR           # ISO 4217 code
vacation_days: [2027-04-26, 2027-04-27]  # work days the traveler takes off for this trip
---
```

List in `vacation_days` only the work days the traveler requests off, not weekends or days already off. If the dates change after booking (a connection through another city, an earlier departure), update `start`, `end` and `vacation_days` together, and leave `vacation_days` out when the traveler doesn't track vacation.

In `reservations.md`, the table has the columns `Item | Status | Deadline | Notes`. Status is `pending`, `booked`, or `free cancellation until`. Deadline is a single `YYYY-MM-DD` date, or empty if there is none. Update `status` and the table as the traveler books things.

### Vault rules

- Never store ID numbers, bank accounts, card numbers, passwords, or keys.
- Never store health data or emotional state unless the user explicitly asks for it in that note.
- Write only inside `trips/` and the trip's own folder.
- Do not touch `.obsidian/` or `.git/`. Do not commit, push, or pull; the user's sync plugin handles that.
- If the trip includes third-party data (companions), note why it is in the file.

## Closing

Reply with: the recommended destination in one line, anything the traveler must act on (reservations with deadlines, documents about to expire), the path of the folder created (if any), and the main sources consulted.
