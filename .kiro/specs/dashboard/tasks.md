# Implementation Plan: Haunted Signal Lab Dashboard

## Overview

Build a no-build-step static site (`dashboard/index.html`, `dashboard/style.css`, `dashboard/app.js`, and a repo-root `vercel.json`) that loads two JSON data files, ranks tested household objects by WiFi signal gain, animates a ghost-meter SVG arc driven by rssi-vs-baseline (not signal%), probes a live API endpoint on startup with silent replay fallback, and enforces privacy sanitisation — all in vanilla HTML/CSS/ES2020.

## Tasks

- [x] 1. Create project skeleton — `index.html`, `style.css`, `app.js`, and `vercel.json`
  - Create `dashboard/index.html` with HTML5 boilerplate, `<meta charset>`, viewport meta, CSP meta tag (`script-src 'self'`; `style-src 'self' fonts.googleapis.com`; `font-src fonts.gstatic.com`), Google Fonts `<link>` for Creepster with `display=swap`, `<link>` for `style.css`, and `<script defer src="app.js">` (NOT type="module")
  - Create `dashboard/style.css` with all CSS custom properties (`--bg: #0d0d1a`, `--surface: #1a1a2e`, `--border: #2d2d4e`, `--accent-orange: #ff6b35`, `--accent-purple: #7b2d8b`, `--accent-green: #39d353`, `--text-primary: #e8e8f0`, `--text-muted: #8888aa`, `--font-heading: 'Creepster', cursive`, `--font-body: system-ui, sans-serif`) and a bare-bones layout reset
  - Create `dashboard/app.js` as a plain (non-module) script with a `DOMContentLoaded` listener that calls `initPage()`; all functions are defined in global script scope
  - Create `vercel.json` at repo root with `"framework": null` and `"outputDirectory": "dashboard"` — no buildCommand, no Content-Type header rule for /api
  - _Requirements: 9.1, 9.2, 10.1, 10.2, 10.3_

- [x] 2. Implement `sanitise()` and `loadAll()`
  - [x] 2.1 Implement `sanitise(obj)` in `app.js`
    - Accept a plain object; return a shallow copy with any key whose lowercase value is an exact match for `ssid`, `bssid`, `mac`, or `physical_address` removed; if a property value is itself a plain object, recursively sanitise it; never mutate the input
    - _Requirements: 6.1, 6.2_

  - [x] 2.4 Implement `loadAll()` in `app.js`
    - Fetch `data/results.json` and `data/readings.json` in parallel with `Promise.all`; on any network error, non-200 status, or non-array JSON body, throw an `Error` with a human-readable message identifying the failing file; on success, run each array element through `sanitise()` before returning `{ results, readings }`
    - _Requirements: 7.1, 7.2, 7.3_

- [x] 3. Implement `rankObjects()` and render the Leaderboard
  - [x] 3.1 Implement `rankObjects(results)` in `app.js`
    - Filter out entries where `object.startsWith("baseline")`; sort remaining entries by `gain_db` descending, treating `null` as lower than any numeric value; return the sorted array
    - _Requirements: 1.1, 1.2_

  - [x] 3.4 Implement `renderLeaderboard(results, container)` in `app.js`
    - Look up each ranked entry's baseline avg_rssi from results (using the entry's `baseline` field or `"baseline"` if absent)
    - For each ranked entry, build a row using `textContent` only: object name, `gain_db` formatted to two decimal places with a leading `+` for positives and `−` for negatives followed by `" dB"`, the object's own `avg_rssi` labelled "Avg RSSI", its baseline's `avg_rssi` labelled "Baseline Avg RSSI", and the baseline name; add an "alt baseline" label for entries whose `baseline === "baseline-end"`; NO rank medals, NO "winner" wording
    - If the ranked list is empty, display "No contestants found"
    - _Requirements: 1.3, 1.4, 1.5_

- [x] 4. Checkpoint — core data layer complete
  - Confirm `sanitise`, `loadAll`, `rankObjects`, and `renderLeaderboard` are wired; open `dashboard/index.html` via `python -m http.server` and confirm the leaderboard renders strainer → wok → metal tin with avg_rssi and baseline avg_rssi columns, no medals.

- [x] 5. Implement `buildMeterPath()` and mount the GhostMeter SVG
  - [x] 5.1 Implement `buildMeterPath(fraction, radiusPx)` in `app.js`
    - Accept `fraction` ∈ [0, 1] and `radiusPx` > 0; return an SVG arc path string for a semicircular arc (left to right, 0°–180°) whose sweep equals `fraction * 180` degrees; return an empty-arc (zero-length) path string when `fraction === 0`
    - _Requirements: 2.1, 2.8_

  - [x] 5.3 Add GhostMeter HTML structure and mount logic in `app.js`
    - Add the SVG element (semicircle arc, background track, scale labels "−10 dB" at left and "+10 dB" at right), numeric readout labels (rssi in dBm, relDb with sign, band, channel) below the arc, and the object-selector `<select>` populated from the non-baseline objects in `results`; wire the `change` event on the selector to restart replay for the chosen object
    - In live mode, replace the arc scale labels with "−80 dBm" at left and "−30 dBm" at right
    - _Requirements: 2.3, 2.5, 2.6, 2.8_

- [x] 6. Implement replay mode in GhostMeter
  - [x] 6.1 Implement `startReplay(readings, baselineAvgRssi)` in `app.js`
    - Accept a pre-filtered array of `ReadingEntry` objects (length ≥ 1) and the baseline's avg_rssi; clear any existing interval; set a module-level index to 0; start a `setInterval` at 500 ms that increments `index = (index + 1) % readings.length` and calls `updateDisplay(readings[index], baselineAvgRssi)`; if `readings` is empty, show the "No signal data" placeholder
    - _Requirements: 2.1, 2.2, 2.6_

  - [x] 6.3 Implement `updateDisplay(reading, baselineAvgRssi)` in `app.js`
    - Compute `relDb = reading.rssi - baselineAvgRssi`; compute `fraction = Math.max(0, Math.min(1, (relDb + 10) / 20))`; set the arc's `d` attribute via `buildMeterPath(fraction, METER_RADIUS)`; compute `hue = 10 + fraction * 110`; set the arc's `stroke` style to `hsl(hue, 90%, 55%)`; update rssi label with `reading.rssi + " dBm"`, relDb label with sign-prefixed one-decimal string, band, and channel labels — all via `textContent`
    - _Requirements: 2.3, 2.4_

- [x] 7. Implement `probeLive()` and live mode
  - [x] 7.1 Implement `probeLive(timeoutMs)` in `app.js`
    - Use `Promise.race` between a `fetch('/api/live')` and a timeout promise; return a `LiveReading` only if the response arrives within `timeoutMs`, has HTTP 200, and the JSON body contains `rssi` (number), `signal` (number), `band` (string), `channel` (number); return `null` in all other cases — never throw or reject
    - _Requirements: 3.1, 3.3_

  - [x] 7.3 Implement `startLive(pollFn)` in `app.js`
    - Use an async loop (not setInterval): await `pollFn()`, call `updateDisplayLive(reading)` on a valid response (compute `fraction = clamp((rssi - (-80)) / 50, 0, 1)`, drive the arc with that fraction and raw rssi); then `await sleep(1000)` before the next poll; track consecutive failures; after 3 consecutive failures switch to replay mode (call `startReplay` with the current default object's readings and baselineAvgRssi) and update the mode badge to "🔁 REPLAY"; set a module-level `stopped` flag that the loop checks to exit cleanly when `stop()` is called
    - _Requirements: 3.4, 3.5, 3.7_

- [x] 8. Implement `initPage()` — startup orchestration
  - [x] 8.1 Write `initPage()` in `app.js`
    - Call `loadAll()` inside a try/catch; on error, render the full-viewport error banner and return; on success, call `renderLeaderboard(results, container)`, mount the GhostMeter (populate object selector from non-baseline results), then call `probeLive(2000)`; if the result is a valid `LiveReading`, call `startLive` and set the badge to "👻 LIVE"; otherwise determine the first non-baseline object, look up its baseline avg_rssi from results, call `startReplay(filteredReadings, baselineAvgRssi)` and set the badge to "🔁 REPLAY"; enforce mode exclusivity — only one mode is active at a time
    - _Requirements: 3.1, 3.2, 3.3, 3.6, 3.7, 7.1, 7.3_

- [x] 9. Add page layout, CaveatBanner, and SciencePanel to `index.html` and `style.css`
  - [x] 9.1 Add the full page layout in `index.html`
    - Add header (title + live/replay badge placeholder), full-width CaveatBanner with the exact text: "Measured over two nights, each object compared with that night's baseline. The empty-setup signal shifted 6.2 dB between nights — larger than all the measured gains — so this ranking is tentative. No winner can be declared with confidence."
    - Add two-column grid wrapper containing the leaderboard card and ghost meter card
    - Add full-width SciencePanel card (expandable `<details>`/`<summary>`) with three sections:
      1. Signal Reflection: metal surfaces reflect radio waves; curved/bowl shapes can focus energy toward a receiver; reflection is a likely (not proven) explanation for all three objects
      2. Faraday Cages: general science only — conductive enclosures attenuate EM fields; do NOT say any tested object was a Faraday cage, and do NOT make any claim about the objects being placed near or around the router (objects were placed at the USB WiFi adapter); refer to the third object as "metal tin" throughout
      3. Measurement Uncertainty: RSSI varies due to multipath/interference/firmware; the 6.2 dB drift is larger than ALL measured gains (wok +3.16, strainer +5.27, metal tin +2.63); no winner can be declared
    - Add a footer linking to https://github.com/Paavan06/haunted-signal-lab; use `textContent` for all dynamic text
    - _Requirements: 4.1, 4.2, 5.1, 5.2, 5.3_

  - [x] 9.2 Add responsive CSS to `style.css`
    - Default (< 640 px): all cards stack full-width in a single column; at `min-width: 640px`: leaderboard and ghost meter sit side-by-side in a two-column grid, CaveatBanner and SciencePanel span full width; apply all CSS custom properties from the design theme to background, surface, borders, accent colours, and fonts
    - _Requirements: 8.1, 8.2, 8.3_

- [x] 10. Final checkpoint — wire everything together and validate
  - Confirm `initPage()` is called on `DOMContentLoaded`; open `dashboard/index.html` via `python -m http.server` and verify:
    - Leaderboard shows strainer (5.27 dB) → wok (3.16 dB) → metal tin (2.63 dB), no medals, with Avg RSSI and Baseline Avg RSSI columns
    - CaveatBanner visible without scrolling, mentions 6.2 dB is larger than all gains
    - Ghost meter arc moves on the −10..+10 dB scale (not signal%), with scale labels visible
    - Object selector switches replay data
    - Science panel says "metal tin", no "sealed tin", no claim about placement near/around the router, Faraday cage is general science
    - "🔁 REPLAY" badge appears
    - DevTools Network confirms no SSID/MAC fields in fetched responses

## Notes

- Skip all tasks marked `*` (optional property tests)
- Each task references specific requirements for traceability
- `app.js` uses global scope (no ES modules) so it works when opened as a local file without a server
- The object selector is populated only with non-baseline objects; the data name "tin" is displayed as "metal tin" via a display-name helper (data files are never renamed or modified)
- `baselineAvgRssi` is looked up from `results` by finding the entry whose `object` matches the contestant's `baseline` field (or `"baseline"` if absent)

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2.1"] },
    { "id": 2, "tasks": ["2.4", "3.1"] },
    { "id": 3, "tasks": ["3.4"] },
    { "id": 4, "tasks": ["4"] },
    { "id": 5, "tasks": ["5.1"] },
    { "id": 6, "tasks": ["5.3", "6.1"] },
    { "id": 7, "tasks": ["6.3", "7.1"] },
    { "id": 8, "tasks": ["7.3", "8.1"] },
    { "id": 9, "tasks": ["9.1", "9.2"] },
    { "id": 10, "tasks": ["10"] }
  ]
}
```
