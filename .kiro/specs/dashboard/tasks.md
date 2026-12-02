# Implementation Plan: Haunted Signal Lab Dashboard

## Overview

Build a no-build-step static site (`dashboard/index.html`, `dashboard/style.css`, `dashboard/app.js`, and a repo-root `vercel.json`) that loads two JSON data files, ranks tested household objects by WiFi signal gain, animates a ghost-meter SVG arc, probes a live API endpoint on startup with silent replay fallback, and enforces privacy sanitisation — all in vanilla HTML/CSS/ES2020.

## Tasks

- [ ] 1. Create project skeleton — `index.html`, `style.css`, `app.js`, and `vercel.json`
  - Create `dashboard/index.html` with HTML5 boilerplate, `<meta charset>`, viewport meta, CSP meta tag (`script-src 'self'`; `style-src 'self' fonts.googleapis.com`; `font-src fonts.gstatic.com`), Google Fonts `<link>` for Creepster with `display=swap`, and `<link>`/`<script>` tags wiring `style.css` and `app.js`
  - Create `dashboard/style.css` with all CSS custom properties (`--bg: #0d0d1a`, `--surface: #1a1a2e`, `--border: #2d2d4e`, `--accent-orange: #ff6b35`, `--accent-purple: #7b2d8b`, `--accent-green: #39d353`, `--text-primary: #e8e8f0`, `--text-muted: #8888aa`, `--font-heading: 'Creepster', cursive`, `--font-body: system-ui, sans-serif`) and a bare-bones layout reset
  - Create `dashboard/app.js` as an empty ES module with a `DOMContentLoaded` listener that calls `initPage()`
  - Create `vercel.json` at repo root with a `headers` rule that sets `Content-Type: application/json` on `/api/*` paths (Vercel returns 404 for unmatched paths, which triggers replay fallback)
  - _Requirements: 9.1, 9.2, 10.1, 10.2_

- [ ] 2. Implement `sanitise()` and `loadAll()`
  - [ ] 2.1 Implement `sanitise(obj)` in `app.js`
    - Accept a plain object; return a shallow copy with any key whose lowercase value is an exact match for `ssid`, `bssid`, `mac`, or `physical_address` removed; if a property value is itself a plain object, recursively sanitise it; never mutate the input
    - _Requirements: 6.1, 6.2_

  - [ ]* 2.2 Write property test for `sanitise()` — Property 1: Privacy invariant
    - **Property 1: Privacy invariant** — for any object, after `sanitise`, no key matches the privacy pattern
    - **Validates: Requirements 6.1**
    - Add assertions to `dashboard/test.html` (plain `console.assert`-based file, no test runner)

  - [ ]* 2.3 Write property test for `sanitise()` — Property 2: Sanitiser immutability
    - **Property 2: Sanitiser immutability** — the original object's keys and values are unchanged after `sanitise` returns
    - **Validates: Requirements 6.2**

  - [ ] 2.4 Implement `loadAll()` in `app.js`
    - Fetch `data/results.json` and `data/readings.json` in parallel with `Promise.all`; on any network error, non-200 status, or non-array JSON body, throw an `Error` with a human-readable message identifying the failing file; on success, run each array element through `sanitise()` before returning `{ results, readings }`
    - _Requirements: 7.1, 7.2, 7.3_

  - [ ]* 2.5 Write unit tests for `loadAll()` error branches
    - Use `fetch` stubs in `test.html` to verify the error message identifies the file name and that success paths return sanitised arrays
    - _Requirements: 7.1, 7.2_

- [ ] 3. Implement `rankObjects()` and render the Leaderboard
  - [ ] 3.1 Implement `rankObjects(results)` in `app.js`
    - Filter out entries where `object.startsWith("baseline")`; sort remaining entries by `gain_db` descending, treating `null` as lower than any numeric value; return the sorted array
    - _Requirements: 1.1, 1.2_

  - [ ]* 3.2 Write property test for `rankObjects()` — Property 3: Leaderboard excludes baselines
    - **Property 3: Leaderboard excludes baselines** — every entry in the return value satisfies `!entry.object.startsWith("baseline")`
    - **Validates: Requirements 1.1**

  - [ ]* 3.3 Write property test for `rankObjects()` — Property 4: Leaderboard descending order
    - **Property 4: Leaderboard descending order** — `result[i].gain_db >= result[i+1].gain_db` for all adjacent pairs
    - **Validates: Requirements 1.2**

  - [ ] 3.4 Implement `renderLeaderboard(results, container)` in `app.js`
    - For each ranked entry, build a row using `textContent` only: rank medal (🥇🥈🥉 for top three, plain number thereafter), object name, `gain_db` formatted to two decimal places with a leading `+` for positives and `−` for negatives followed by `" dB"`, "Avg RSSI" label with the `avg_rssi` value, and baseline name from the `baseline` field or `"baseline"` if absent; add an "alt baseline" label for entries whose `baseline === "baseline-end"`; if the ranked list is empty, display "No contestants found"
    - _Requirements: 1.3, 1.4, 1.5_

  - [ ]* 3.5 Write property test for entry rendering — Property 5: Leaderboard entry rendering completeness
    - **Property 5: Leaderboard entry rendering completeness** — rendered output contains object name, gain value in dB, avg RSSI, and baseline name for every entry
    - **Validates: Requirements 1.3**

- [ ] 4. Checkpoint — core data layer complete
  - Ensure all tests in `test.html` pass, ask the user if questions arise.

- [ ] 5. Implement `buildMeterPath()` and mount the GhostMeter SVG
  - [ ] 5.1 Implement `buildMeterPath(signalPct, radiusPx)` in `app.js`
    - Return an SVG arc path string for a semicircular arc (0°–180°) whose sweep angle equals `signalPct / 100 * 180` degrees; return an empty-arc (zero-length) path string when `signalPct === 0`; both inputs are validated: `signalPct ∈ [0, 100]`, `radiusPx > 0`
    - _Requirements: 2.1_

  - [ ]* 5.2 Write property test for `buildMeterPath()` — Property 6: Meter arc range
    - **Property 6: Meter arc range** — `buildMeterPath(p, r)` returns a valid SVG arc path for all `p ∈ [0, 100]`, `r > 0`; at `p=0` it is the empty-arc path; at `p=100` it spans the full 180° semicircle
    - **Validates: Requirements 2.1**

  - [ ] 5.3 Add GhostMeter HTML structure and mount logic in `app.js`
    - Add the SVG element with an arc path, numeric readout labels (rssi, signal%, band, channel) below the arc, and the object-selector `<select>` populated from the non-baseline objects in `results`; wire the `change` event on the selector to restart replay for the chosen object
    - _Requirements: 2.3, 2.5, 2.6_

- [ ] 6. Implement replay mode in GhostMeter
  - [ ] 6.1 Implement `startReplay(readings)` in `app.js`
    - Accept a pre-filtered array of `ReadingEntry` objects (length ≥ 1); clear any existing interval; set a module-level index to 0; start a `setInterval` at 500 ms that increments `index = (index + 1) % readings.length` and calls `updateDisplay(readings[index])`; if `readings` is empty, show the "No signal data" placeholder
    - _Requirements: 2.1, 2.2, 2.6_

  - [ ]* 6.2 Write property test for `startReplay()` — Property 7: Replay index bounds
    - **Property 7: Replay index bounds** — `0 ≤ index < readings.length` after every tick for any `readings` array of length ≥ 1
    - **Validates: Requirements 2.2**

  - [ ] 6.3 Implement `updateDisplay(reading)` in `app.js`
    - Compute `hue = 10 + (reading.signal / 100) * 110`; set the arc's `d` attribute via `buildMeterPath`; set the arc's `stroke` style to `hsl(hue, 90%, 55%)`; update the rssi, signal%, band, and channel labels via `textContent`
    - _Requirements: 2.3, 2.4_

  - [ ]* 6.4 Write property test for `updateDisplay()` — Property 8: Replay colour range
    - **Property 8: Replay colour range** — for any `signal ∈ [0, 100]`, the computed hue is in `[10, 120]`
    - **Validates: Requirements 2.4**

  - [ ]* 6.5 Write property test for object selector — Property 9: Object selector filters replay data
    - **Property 9: Object selector filters replay data** — after a selector change, every reading cycled by the meter has `object === selectedName`
    - **Validates: Requirements 2.5_

- [ ] 7. Implement `probeLive()` and live mode
  - [ ] 7.1 Implement `probeLive(timeoutMs)` in `app.js`
    - Use `Promise.race` between a `fetch('/api/live')` and a timeout promise; return a `LiveReading` only if the response arrives within `timeoutMs`, has HTTP 200, and the JSON body contains `rssi` (number), `signal` (number), `band` (string), `channel` (number); return `null` in all other cases — never throw or reject
    - _Requirements: 3.1, 3.3_

  - [ ]* 7.2 Write property test for `probeLive()` — Property 10: Live fallback guarantee
    - **Property 10: Live fallback guarantee** — `probeLive` returns `null` and never throws for timeout, non-200 status, missing fields, and wrong field types
    - **Validates: Requirements 3.3**

  - [ ] 7.3 Implement `startLive(pollFn)` in `app.js`
    - In live mode, poll `pollFn` every 500 ms; on a valid response call `updateDisplay`; track consecutive failures; after 3 consecutive failures switch to replay mode (call `startReplay` with the current object's readings) and update the mode badge to "🔁 REPLAY"
    - _Requirements: 3.4, 3.5, 3.7_

  - [ ]* 7.4 Write unit tests for live-mode failure transitions
    - Simulate 3 consecutive failed polls and assert the badge switches to "🔁 REPLAY" and `startReplay` is invoked
    - _Requirements: 3.5_

- [ ] 8. Implement `initPage()` — startup orchestration
  - [ ] 8.1 Write `initPage()` in `app.js`
    - Call `loadAll()` inside a try/catch; on error, render the full-viewport error banner and return; on success, call `renderLeaderboard(results, container)`, mount the GhostMeter, then call `probeLive(2000)`; if the result is a valid `LiveReading`, call `startLive` and set the badge to "👻 LIVE"; otherwise call `startReplay` with the first non-baseline object's readings and set the badge to "🔁 REPLAY"; enforce mode exclusivity — only one mode is active at a time
    - _Requirements: 3.1, 3.2, 3.3, 3.6, 3.7, 7.1, 7.3_

  - [ ]* 8.2 Write property test for mode exclusivity — Property 11: Mode exclusivity
    - **Property 11: Mode exclusivity** — at any point in startup, the dashboard is in exactly one mode (LIVE or REPLAY), never both
    - **Validates: Requirements 3.7**
    - Add assertions to `dashboard/test.html`

- [ ] 9. Add page layout, CaveatBanner, and SciencePanel to `index.html` and `style.css`
  - [ ] 9.1 Add the full page layout in `index.html`
    - Add header (title + live/replay badge placeholder), full-width CaveatBanner with the exact uncertainty text, two-column grid wrapper containing the leaderboard card and ghost meter card, full-width SciencePanel card (expandable `<details>`/`<summary>`) with signal-reflection, Faraday-cage, and measurement-uncertainty sections, and a footer with data credit and timestamp; use `textContent` for all dynamic text
    - _Requirements: 4.1, 4.2, 5.1, 5.2, 5.3_

  - [ ] 9.2 Add responsive CSS to `style.css`
    - Default (< 640 px): all cards stack full-width in a single column; at `min-width: 640px`: leaderboard and ghost meter sit side-by-side in a two-column grid, CaveatBanner and SciencePanel span full width; apply all CSS custom properties from the design theme to background, surface, borders, accent colours, and fonts
    - _Requirements: 8.1, 8.2, 8.3_

- [ ] 10. Final checkpoint — wire everything together and validate
  - Confirm `initPage()` is called on `DOMContentLoaded`; open `dashboard/index.html` via `python -m http.server` and verify leaderboard shows strainer → wok → tin in that order; CaveatBanner is visible without scrolling; ghost meter animates in replay mode; object selector switches replay data; "🔁 REPLAY" badge appears; DevTools Network confirms no SSID/MAC fields in fetched responses
  - Ensure all tests in `test.html` pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation at logical boundaries
- Property tests use plain `console.assert` in `dashboard/test.html` — no test runner or build step required
- Unit tests use `fetch` stubs in the same `test.html` file
- Property tests validate universal correctness properties; unit tests cover specific examples and error branches
- The object selector is populated only with non-baseline objects; baseline and baseline-end entries appear in the GhostMeter replay data but are not shown in the leaderboard

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2.1"] },
    { "id": 2, "tasks": ["2.2", "2.3", "2.4"] },
    { "id": 3, "tasks": ["2.5", "3.1"] },
    { "id": 4, "tasks": ["3.2", "3.3", "3.4"] },
    { "id": 5, "tasks": ["3.5"] },
    { "id": 6, "tasks": ["4"] },
    { "id": 7, "tasks": ["5.1"] },
    { "id": 8, "tasks": ["5.2", "5.3"] },
    { "id": 9, "tasks": ["6.1"] },
    { "id": 10, "tasks": ["6.2", "6.3"] },
    { "id": 11, "tasks": ["6.4", "6.5", "7.1"] },
    { "id": 12, "tasks": ["7.2", "7.3"] },
    { "id": 13, "tasks": ["7.4", "8.1"] },
    { "id": 14, "tasks": ["8.2", "9.1"] },

    { "id": 15, "tasks": ["9.2"] },
    { "id": 16, "tasks": ["10"] }
  ]
}
```
