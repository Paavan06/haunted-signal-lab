# Requirements Document

## Introduction

The Haunted Signal Lab Dashboard is a single-page static site (plain HTML, CSS, and vanilla JavaScript) deployable to Vercel. It loads two local JSON data files, ranks tested household objects by measured WiFi signal gain, animates a ghost meter signal-strength display, probes a live data endpoint on startup with silent fallback to replay mode, and presents measurement context and science explanations in a Halloween-themed layout. No build step, framework, or server runtime is required.

## Glossary

- **Dashboard**: The single-page static site described in this document.
- **DataLoader**: The JS module responsible for fetching and sanitising `results.json` and `readings.json`.
- **Leaderboard**: The ranked list of non-baseline tested objects sorted by `gain_db` descending.
- **GhostMeter**: The animated circular arc meter that visualises current signal strength.
- **SciencePanel**: The expandable explanatory section covering signal reflection and Faraday cages.
- **CaveatBanner**: The full-width, always-visible measurement-uncertainty warning.
- **ResultEntry**: One row of `results.json`, representing aggregate stats for one object/band combination.
- **ReadingEntry**: One row of `readings.json`, representing a single timestamped WiFi measurement.
- **LiveReading**: A JSON object returned by `/api/live` containing `rssi`, `signal`, `band`, and `channel`.
- **Sanitiser**: The function that removes privacy-sensitive keys from every data object before it reaches the DOM.
- **Replay mode**: Dashboard state in which the GhostMeter cycles through `readings.json` entries at ~500 ms intervals.
- **Live mode**: Dashboard state in which the GhostMeter polls `/api/live` every 1 second (after each response).
- **RelativeDb**: For replay mode, the arc position expressed as the reading's rssi minus the avg_rssi of that object's own baseline entry, scaled over −10..+10 dB, clamped, with 0 at the midpoint.

---

## Requirements

### Requirement 1: Leaderboard Rendering

**User Story:** As a visitor, I want to see household objects ranked by signal gain, so that I can understand which object performed best as a DIY WiFi booster.

#### Acceptance Criteria

1. WHEN `results.json` is loaded, THE Leaderboard SHALL exclude every entry whose `object` field starts with `"baseline"` from the ranked list.
2. WHEN `results.json` is loaded, THE Leaderboard SHALL sort the remaining entries by `gain_db` in descending order, treating any entry with a `null` `gain_db` as lower than any entry with a numeric `gain_db` and placing such entries at the bottom of the ranked list.
3. WHEN the Leaderboard renders an entry, THE Leaderboard SHALL display the object name (the data name "tin" shown as "metal tin"; data files are not renamed), `gain_db` value formatted to two decimal places with a leading `+` sign for positive values and a `−` sign for negative values followed by `" dB"`, the object's own `avg_rssi` and its baseline's `avg_rssi` shown side by side labelled "Avg RSSI" and "Baseline Avg RSSI" respectively, and the baseline name taken from the entry's `baseline` field or `"baseline"` if that field is absent. The Leaderboard SHALL NOT display rank medals or any "winner" wording.
4. WHEN the Leaderboard renders an entry whose `baseline` field equals `"baseline-end"`, THE Leaderboard SHALL display a visible text label reading "alt baseline" alongside that entry's other fields.
5. IF `results.json` is missing, contains invalid JSON, or contains no rankable entries after filtering, THEN THE Leaderboard SHALL display a "No contestants found" message in place of the ranked list.

---

### Requirement 2: Ghost Meter Animation

**User Story:** As a visitor, I want an animated signal-strength meter, so that I can experience the experiment data visually.

#### Acceptance Criteria

1. WHEN the GhostMeter is in replay mode and displays a reading, THE GhostMeter SHALL position the arc based on the RelativeDb value: the reading's `rssi` minus the `avg_rssi` of that object's own baseline entry, scaled linearly over the range −10 dB (arc at 0°) to +10 dB (arc at 180°), with 0 dB at the midpoint (90°), clamped so values outside −10..+10 dB map to the endpoints. The arc SHALL NOT be driven from `signal` percentage.
2. WHEN the GhostMeter is in replay mode, THE GhostMeter SHALL advance one `ReadingEntry` every 500 ms and loop back to the first entry after the last.
3. WHEN the GhostMeter displays a reading, THE GhostMeter SHALL show the current raw `rssi` as an integer in dBm, the RelativeDb value rounded to one decimal place with sign, `band`, and `channel` as labels beneath the arc. The scale labels "−10 dB" and "+10 dB" SHALL be shown at the left and right ends of the arc respectively, with "0" at the midpoint.
4. WHEN the GhostMeter is in replay mode, THE GhostMeter SHALL transition the arc stroke colour from red (hue 10°) to green (hue 120°) as the RelativeDb value increases from −10 to +10.
5. WHEN a visitor selects a different object from the object-selector dropdown, THE GhostMeter SHALL stop the current replay, filter `readings.json` to that object's entries, and restart replay from the first entry.
6. IF `readings.json` contains no entries for the selected object, THEN THE GhostMeter SHALL display a "No signal data" placeholder instead of the arc.
7. IF `readings.json` fails to load or cannot be parsed, THEN THE GhostMeter SHALL display an error message indicating data is unavailable and SHALL NOT start replay.
8. WHEN the GhostMeter is in live mode, THE GhostMeter SHALL position the arc based on the raw `rssi` from `/api/live`, scaled linearly over the range −80 dBm (arc at 0°) to −30 dBm (arc at 180°), clamped to those endpoints. The scale labels "−80 dBm" and "−30 dBm" SHALL be shown at the left and right ends of the arc respectively.

---

### Requirement 3: Live Mode and Fallback

**User Story:** As a visitor, I want the dashboard to show live signal data when available, so that I can see real-time readings if the collector is running.

#### Acceptance Criteria

1. WHEN the page loads, THE DataLoader SHALL issue a GET request to `/api/live` with a 2-second timeout.
2. WHEN `/api/live` responds within 2 seconds with HTTP 200 and a JSON body containing `rssi` as a number, `signal` as a number, `band` as a string, and `channel` as a number, THE Dashboard SHALL enter live mode and display the "👻 LIVE" badge.
3. IF `/api/live` times out, returns a non-200 status, or returns JSON that is missing any required field or has a field of a wrong type, THEN THE Dashboard SHALL enter replay mode without showing an error message to the visitor, and SHALL display the "🔁 REPLAY" badge.
4. WHILE in live mode, THE GhostMeter SHALL poll `/api/live` by awaiting each response and then waiting 1 second before issuing the next request (sequential, not concurrent), and SHALL update all displayed signal values on each valid response.
5. IF a live-mode poll times out, returns a non-200 status, or returns a malformed JSON body, THEN THE GhostMeter SHALL retain the last valid displayed values and, after 3 consecutive such failures, THE Dashboard SHALL transition to replay mode and display the "🔁 REPLAY" badge.
6. WHILE in live mode, THE GhostMeter SHALL ignore the object-selector dropdown.
7. THE Dashboard SHALL be in exactly one mode (live or replay) at any given time.

---

### Requirement 4: Caveat Banner

**User Story:** As a visitor, I want a clear warning about measurement uncertainty, so that I understand the limitations of the experiment results.

#### Acceptance Criteria

1. THE CaveatBanner SHALL be visible in the viewport without scrolling on viewports at least 320 px wide (mobile) and at least 1024 px wide (desktop).
2. THE CaveatBanner SHALL state that objects were measured over two nights, each compared against that night's baseline, that the empty-setup signal shifted 6.2 dB between nights, that the 6.2 dB shift is larger than all of the measured gains, and that the ranking is therefore tentative with no confident winner.

---

### Requirement 5: Science Panel

**User Story:** As a visitor, I want scientifically accurate explanations of the results, so that I can understand why certain objects affected the signal.

#### Acceptance Criteria

1. THE SciencePanel SHALL explain that metal surfaces act as reflectors for radio waves and that curved or bowl-shaped metal can focus reflected energy toward a receiver, stating that reflection is a likely (not proven) explanation for the gains observed for the wok, strainer, and metal tin.
2. THE SciencePanel SHALL refer to the third object as "metal tin" (not "sealed tin") and SHALL NOT state or imply that it enclosed or surrounded the router. Objects were placed at the USB WiFi adapter, not at the router; the SciencePanel SHALL NOT claim otherwise. The SciencePanel SHALL explain Faraday cages as a general science concept — conductive enclosures that attenuate electromagnetic fields — without claiming any of the tested objects functioned as one.
3. THE SciencePanel SHALL explain that RSSI varies due to multipath, interference, and adapter firmware, and that the 6.2 dB drift between baseline sessions is larger than all of the measured gains, so no object can be declared the winner.

---

### Requirement 6: Privacy Enforcement

**User Story:** As a user, I want the dashboard to never expose network identifiers, so that no SSID, BSSID, or MAC address is revealed through the UI or data responses.

#### Acceptance Criteria

1. WHEN `results.json` or `readings.json` is loaded, THE Sanitiser SHALL remove every key whose lowercase name is an exact match for `ssid`, `bssid`, `mac`, or `physical_address` from every object in the array before any data is passed to a rendering component.
2. THE Sanitiser SHALL NOT mutate the original fetched objects; it SHALL return a new object for each sanitised entry by copying all properties shallowly except the removed keys, and if any property value is itself an object, that nested object SHALL also be sanitised by the same exact-match rules.
3. WHEN dynamic content is written to the DOM, THE Dashboard SHALL use `textContent` or controlled SVG attribute assignment, never `innerHTML` with unsanitised strings.

---

### Requirement 7: Data Loading and Error Handling

**User Story:** As a visitor, I want the page to handle data-loading failures gracefully, so that I am not left with a broken or empty page without explanation.

#### Acceptance Criteria

1. IF a fetch of `results.json` or `readings.json` results in a network error, a non-200 HTTP status, or a response body that is not a JSON array, THEN THE Dashboard SHALL cover the full viewport with an error banner containing a message that identifies which file failed and states that the data could not be loaded, and SHALL NOT render the Leaderboard, GhostMeter, or SciencePanel.
2. WHEN both `results.json` and `readings.json` are fetched successfully and both parse as JSON arrays, THE DataLoader SHALL pass the sanitised `results` array and the sanitised `readings` array to the rendering components before the Leaderboard, GhostMeter, or SciencePanel mounts.
3. THE DataLoader SHALL complete fetching and sanitisation of both data files before mounting the GhostMeter or rendering the Leaderboard.

---

### Requirement 8: Responsive Layout

**User Story:** As a visitor on any device, I want the dashboard to be readable and usable, so that I can access the results on a phone or a wide desktop screen.

#### Acceptance Criteria

1. WHEN the viewport width is less than 640 px, THE Dashboard SHALL stack the CaveatBanner, Leaderboard, GhostMeter, and SciencePanel cards full-width in a single column.
2. WHEN the viewport width is 640 px or greater, THE Dashboard SHALL place the Leaderboard and GhostMeter side-by-side in a two-column grid, with the CaveatBanner and SciencePanel each spanning full width.
3. THE Dashboard SHALL render the page background in the colour defined by `--bg`, card surfaces in the colour defined by `--surface`, primary interactive and highlight elements in the colour defined by `--accent-orange`, positive-signal indicators in the colour defined by `--accent-green`, and headings in the font defined by `--font-heading`, where the CSS custom properties have the values `--bg: #0d0d1a`, `--surface: #1a1a2e`, `--accent-orange: #ff6b35`, `--accent-green: #39d353`, and `--font-heading: 'Creepster', cursive`.

---

### Requirement 9: Vercel Deployment

**User Story:** As a developer, I want a correct Vercel configuration, so that the dashboard deploys as a static site and the live API fallback works cleanly.

#### Acceptance Criteria

1. THE repository SHALL include a `vercel.json` configuration file at the repository root with `"framework": null`, no `buildCommand`, and `"outputDirectory": "dashboard"`.
2. WHEN the deployed site receives a request matching the `/api/*` path pattern and no Vercel serverless function handles that path, THE Vercel deployment SHALL respond with an HTTP status code other than 200 so that the client's `probeLive` function enters replay mode. The `vercel.json` SHALL NOT include a `Content-Type` header rule for `/api` paths.

---

### Requirement 10: Content Security

**User Story:** As a developer, I want the page to restrict script sources, so that the dashboard is not vulnerable to cross-site scripting through injected third-party scripts.

#### Acceptance Criteria

1. THE Dashboard SHALL include a `Content-Security-Policy` meta tag whose `script-src` directive restricts script execution to `'self'` only, whose `style-src` directive allows `'self'` and `fonts.googleapis.com`, and whose `font-src` directive allows `fonts.gstatic.com`.
2. THE Dashboard SHALL load the Creepster font from `fonts.googleapis.com` via a `<link>` tag with `display=swap`, with `system-ui, sans-serif` as the fallback stack.
3. THE Dashboard SHALL load `app.js` with a `defer` attribute (not as a `type="module"` ES module), so the script executes after HTML parsing without blocking rendering.
