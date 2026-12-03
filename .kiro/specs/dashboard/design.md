# Design Document: Haunted Signal Lab Dashboard

## Overview

A single-page static site deployed to Vercel that presents WiFi signal-booster experiment results in a spooky Halloween aesthetic. The page loads two JSON data files (`data/results.json` and `data/readings.json`), ranks the tested household objects by measured signal gain, animates a "ghost meter" signal strength display, attempts a live-data feed on startup, and explains the science behind the results — all without a build step, framework, or server runtime.

The design prioritises clarity about measurement uncertainty: a prominent caveat note explains that the two-night setup drift (6.2 dB between baseline sessions) is larger than all of the measured gains, making the ranking tentative. No SSID, BSSID, MAC address, or similar identifiers are ever rendered.

## Architecture

```mermaid
graph TD
    Browser -->|fetch| RF[data/results.json]
    Browser -->|fetch| RD[data/readings.json]
    Browser -->|GET /api/live 2 s timeout| LiveAPI[/api/live endpoint]
    LiveAPI -->|404 / timeout| ReplayMode
    LiveAPI -->|valid JSON| LiveMode

    Browser --> UI[Page Sections]
    UI --> LB[Leaderboard]
    UI --> GM[Ghost Meter]
    UI --> SC[Science Panel]
    UI --> CV[Caveat Note]

    RF --> LB
    RF --> GM
    RD --> GM
    LiveMode --> GM
    ReplayMode --> GM
```

## Page Layout

```mermaid
graph TD
    Header["🎃 Header: Haunted Signal Lab title + live/replay badge"]
    Caveat["⚠️ Caveat Banner (full-width, always visible)"]
    Leaderboard["🏆 Leaderboard Card"]
    GhostMeter["👻 Ghost Meter Card"]
    Science["🔬 Science Panel Card (expandable)"]
    Footer["Footer: data credit, timestamp"]

    Header --> Caveat --> Leaderboard --> GhostMeter --> Science --> Footer
```

On mobile (< 640 px) all cards stack full-width. On wider screens the leaderboard and ghost meter sit side-by-side in a two-column grid, with the science panel spanning full width below.

## Components and Interfaces

### Component 1: DataLoader

**Purpose**: Fetches `results.json` and `readings.json` once on startup, normalises the data, and broadcasts it to other components. Also attempts the live API probe.

**Interface**:
```typescript
interface DataLoader {
  loadAll(): Promise<{ results: ResultEntry[], readings: ReadingEntry[] }>
  probeLive(timeoutMs: number): Promise<LiveReading | null>
}

interface ResultEntry {
  object: string        // e.g. "wok", "strainer", "baseline"
  band: string
  samples: number
  avg_rssi: number
  min_rssi: number
  max_rssi: number
  avg_signal: number
  gain_db: number
  dropouts: number
  baseline?: string     // optional override, e.g. "baseline-end"
}

interface ReadingEntry {
  object: string
  repeat: number
  timestamp: string
  rssi: number
  signal: number
  band: string
  channel: number
}

interface LiveReading {
  rssi: number
  signal: number
  band: string
  channel: number
}
```

**Responsibilities**:
- Strip any field whose lowercase key is an exact match for "ssid", "bssid", "mac", or "physical_address" before storing data
- Use `Promise.race` with a timeout promise to enforce the 2 s live-API deadline
- Return `null` from `probeLive` on any error or timeout — never throw

### Component 2: Leaderboard

**Purpose**: Renders a ranked list of non-baseline objects sorted by `gain_db` descending, with their signal stats and baseline reference.

**Interface**:
```typescript
interface LeaderboardRenderer {
  render(results: ResultEntry[], container: HTMLElement): void
}
```

**Responsibilities**:
- Filter: only objects whose `object` field does NOT start with `"baseline"`
- Sort: descending by `gain_db`
- Display: object name (the data name "tin" is shown as "metal tin" through a display-name helper; data files are not renamed), gain_db formatted to two decimal places with sign ("+3.16 dB"), the object's own avg_rssi and its baseline's avg_rssi side by side labelled "Avg RSSI" and "Baseline Avg RSSI", and the baseline name
- Annotate entries with `baseline === "baseline-end"` with an "alt baseline" label
- NO rank medals, NO "winner" wording

### Component 3: GhostMeter

**Purpose**: Animated circular arc meter representing signal strength relative to baseline (replay mode) or raw dBm (live mode).

**Interface**:
```typescript
interface GhostMeter {
  mount(container: HTMLElement, results: ResultEntry[]): void
  startReplay(readings: ReadingEntry[], baselineAvgRssi: number): void
  startLive(pollFn: () => Promise<LiveReading>): void
  stop(): void
}
```

**Responsibilities**:

**Replay mode arc**: position = clamp((relDb + 10) / 20, 0, 1) * 180°, where relDb = reading.rssi − baselineAvgRssi. Scale runs −10 dB (left, 0°) to +10 dB (right, 180°), 0 at 90°. Arc colour interpolates hue 10°→120° as relDb goes −10→+10.

**Live mode arc**: position = clamp((rssi − (−80)) / (−30 − (−80)), 0, 1) * 180°. Scale runs −80 dBm (left) to −30 dBm (right).

Both modes display raw rssi. Replay also shows the relDb value rounded to one decimal place with sign. Scale labels are shown at arc endpoints.

- Object selector dropdown drives which object's replay data is loaded; on change, restart replay for that object
- In live mode: ignore object selector while live
- Display the mode badge ("👻 LIVE" or "🔁 REPLAY") in the header area
- Poll in live mode: await each response, then wait 1 s before the next request (sequential, not concurrent)
- After 3 consecutive live poll failures, switch to replay mode

### Component 4: SciencePanel

**Purpose**: Static explanatory text with brief, accurate science notes.

**Interface**: Pure HTML, no JS logic needed.

**Sections**:
- **Signal Reflection**: Metal surfaces act as reflectors for radio waves (similar to a parabolic dish). Curved or bowl-shaped metal objects can focus reflected energy toward a receiver, increasing received power. Reflection is a likely explanation for the gains observed for the wok, strainer, and metal tin — but it is not the only possible factor, and the results are not conclusive.
- **Faraday Cages**: A conductive enclosure attenuates electromagnetic fields by redistributing charges on its surface. This is an established physics principle. None of the objects tested here were evaluated as Faraday cages; the gains measured for all three objects are more consistent with reflection than shielding. Objects were placed at the USB WiFi adapter, not the router, and the panel makes no claim about enclosing anything.
- **Measurement Uncertainty**: RSSI varies moment-to-moment due to multipath, interference, and adapter firmware. All conclusions are based on 45-sample averages per run. The 6.2 dB drift between the Day 1 and Day 2 baselines is larger than all of the measured gains (wok +3.16 dB, strainer +5.27 dB, metal tin +2.63 dB), so no object can be declared the winner.

### Component 5: CaveatBanner

**Purpose**: Keeps the measurement-uncertainty warning permanently visible.

**Content**: "Measured over two nights, each object compared with that night's baseline. The empty-setup signal shifted 6.2 dB between nights — larger than all the measured gains — so this ranking is tentative. No winner can be declared with confidence."

## Data Models

### ResultEntry validation rules
- `object` must be a non-empty string
- `gain_db` is a finite number (may be 0.0 for baseline)
- Objects with `object.startsWith("baseline")` are reference-only, excluded from ranking
- `baseline` field is optional; if absent, the entry implicitly uses the global `"baseline"` object

### ReadingEntry validation rules
- `rssi` is a negative integer in the range [-100, 0]
- `signal` is an integer in [0, 100]
- `timestamp` is an ISO 8601 string
- `channel` is a positive integer

## Sequence Diagrams

### Startup Flow

```mermaid
sequenceDiagram
    participant Page as page load
    participant DL as DataLoader
    participant GM as GhostMeter
    participant LB as Leaderboard
    participant Live as /api/live

    Page->>DL: loadAll()
    DL-->>Page: { results, readings }
    Page->>LB: render(results)
    Page->>GM: mount(container, results)
    Page->>DL: probeLive(2000)
    DL->>Live: GET /api/live
    alt responds within 2s with valid JSON
        Live-->>DL: { rssi, signal, band, channel }
        DL-->>Page: LiveReading
        Page->>GM: startLive(pollFn)
        Page-->>Header: badge = "👻 LIVE"
    else timeout or error or missing fields
        DL-->>Page: null
        Page->>GM: startReplay(readings for default object, baselineAvgRssi)
        Page-->>Header: badge = "🔁 REPLAY"
    end
```

### Replay Loop

```mermaid
sequenceDiagram
    participant UI as User
    participant GM as GhostMeter
    participant Timer as setInterval 500ms

    UI->>GM: select object from dropdown
    GM->>GM: stop() — clear existing interval
    GM->>GM: filter readings by object, look up baselineAvgRssi
    GM->>Timer: setInterval(tick, 500)
    loop every 500ms
        Timer->>GM: tick()
        GM->>GM: advance index (mod length)
        GM->>GM: updateDisplay(reading[index], baselineAvgRssi)
    end
```

### Live Poll Loop

```mermaid
sequenceDiagram
    participant GM as GhostMeter
    participant Live as /api/live

    loop until stop() or 3 failures
        GM->>Live: await fetch /api/live
        Live-->>GM: response
        GM->>GM: validate response
        alt valid
            GM->>GM: updateDisplay(liveReading)
            GM->>GM: failCount = 0
        else invalid / timeout
            GM->>GM: failCount++
            GM->>GM: retain last display
        end
        GM->>GM: await sleep(1000)
    end
    GM->>GM: switch to replay mode if failCount >= 3
```

## Key Functions with Formal Specifications

### `loadAll()`

```typescript
async function loadAll(): Promise<{ results: ResultEntry[], readings: ReadingEntry[] }>
```

**Preconditions:**
- `data/results.json` and `data/readings.json` are reachable relative URLs
- Both files contain valid JSON arrays

**Postconditions:**
- Returns arrays with any privacy-sensitive fields stripped
- Never rejects; on fetch error, throws an Error with a human-readable message so the caller can show a fallback UI

### `probeLive(timeoutMs)`

```typescript
async function probeLive(timeoutMs: number): Promise<LiveReading | null>
```

**Preconditions:**
- `timeoutMs` > 0

**Postconditions:**
- Returns a `LiveReading` only if the response arrives within `timeoutMs`, has HTTP 200, and the JSON contains `rssi`, `signal`, `band`, `channel` as the right types
- Returns `null` in all other cases — never rejects

### `sanitise(obj)`

```typescript
function sanitise(obj: Record<string, unknown>): Record<string, unknown>
```

**Preconditions:**
- `obj` is a plain object (not null, not an array)

**Postconditions:**
- Returns a shallow copy with any key whose lowercase name is an exact match for `ssid`, `bssid`, `mac`, or `physical_address` removed
- Input object is not mutated

**Loop Invariant**: every key processed so far that matched the privacy pattern is absent from the output object.

### `buildMeterPath(fraction, radiusPx)`

```typescript
function buildMeterPath(fraction: number, radiusPx: number): string
```

**Preconditions:**
- `fraction` ∈ [0, 1] (0 = fully left / no deflection, 1 = fully right)
- `radiusPx` > 0

**Postconditions:**
- Returns an SVG arc path string for a semicircular arc covering `fraction * 180` degrees
- Returns the empty-arc path string (zero-length arc) when `fraction === 0`

**Callers compute fraction as:**
- Replay: `fraction = clamp((relDb + 10) / 20, 0, 1)` where `relDb = reading.rssi - baselineAvgRssi`
- Live: `fraction = clamp((rssi - (-80)) / 50, 0, 1)`

### `startReplay(readings, baselineAvgRssi)`

```typescript
function startReplay(readings: ReadingEntry[], baselineAvgRssi: number): void
```

**Preconditions:**
- `readings.length` ≥ 1
- Any previous interval is already cleared

**Postconditions:**
- A `setInterval` fires every 500 ms, advancing a module-level index through `readings`
- Index wraps: `index = (index + 1) % readings.length`
- Each tick calls `updateDisplay(readings[index], baselineAvgRssi)`

**Loop Invariant**: `0 ≤ index < readings.length` before and after every tick.

## Algorithmic Pseudocode

### Main Initialisation

```pascal
PROCEDURE initPage()
  SEQUENCE
    { results, readings } <- await loadAll()

    IF loadAll raised an error THEN
      showErrorBanner("👻 The spirits couldn't load the data. Refresh to try again.")
      RETURN
    END IF

    renderLeaderboard(results)
    mountGhostMeter(container, results)

    liveData <- await probeLive(2000)

    IF liveData IS NOT NULL THEN
      setBadge("👻 LIVE")
      startLive(pollLive)
    ELSE
      defaultObject <- first non-baseline object in results
      baselineAvgRssi <- avg_rssi of defaultObject's baseline entry in results
      setBadge("🔁 REPLAY")
      startReplay(filterReadings(readings, defaultObject.object), baselineAvgRssi)
    END IF
  END SEQUENCE
END PROCEDURE
```

### Privacy Sanitisation Pass

```pascal
PROCEDURE sanitiseArray(arr)
  INPUT: arr — array of raw JSON objects
  OUTPUT: new array — each object privacy-scrubbed, originals not mutated

  PRIVACY_KEYS = { "ssid", "bssid", "mac", "physical_address" }
  result = []

  FOR each item IN arr DO
    newItem = {}
    FOR each key IN item.keys() DO
      IF key.toLowerCase() NOT IN PRIVACY_KEYS THEN
        newItem[key] = item[key]
      END IF
    END FOR
    result.push(newItem)
  END FOR

  RETURN result
END PROCEDURE
```

### Ghost Meter Tick (Replay)

```pascal
PROCEDURE tick()
  SEQUENCE
    index <- (index + 1) MOD readings.length
    reading <- readings[index]

    relDb    <- reading.rssi - baselineAvgRssi     // e.g. -45.13 - (-48.29) = +3.16
    fraction <- clamp((relDb + 10) / 20, 0, 1)    // 0..1

    arcPath <- buildMeterPath(fraction, METER_RADIUS)
    svgArc.setAttribute("d", arcPath)

    // Colour: hue 10 (red) -> 120 (green) as fraction 0->1
    hue <- 10 + fraction * 110
    svgArc.style.stroke <- "hsl(" + hue + ", 90%, 55%)"

    labelRSSI.textContent    <- reading.rssi + " dBm"
    labelRelDb.textContent   <- (relDb >= 0 ? "+" : "") + relDb.toFixed(1) + " dB"
    labelBand.textContent    <- reading.band
    labelChannel.textContent <- reading.channel
  END SEQUENCE
END PROCEDURE
```

### Ghost Meter Live Poll Loop

```pascal
PROCEDURE livePollLoop()
  failCount <- 0

  WHILE NOT stopped DO
    TRY
      response <- await fetchWithTimeout("/api/live", 2000)
      IF response.ok AND isValidLiveReading(response.json()) THEN
        updateDisplayLive(response.json())
        failCount <- 0
      ELSE
        failCount <- failCount + 1
      END IF
    CATCH
      failCount <- failCount + 1
    END TRY

    IF failCount >= 3 THEN
      switchToReplay()
      RETURN
    END IF

    await sleep(1000)
  END WHILE
END PROCEDURE
```

## File Structure

```
haunted-signal-lab/
├── vercel.json             <- repo root; framework null, outputDirectory "dashboard"
└── dashboard/
    ├── index.html          <- loads style.css and app.js (defer, not type=module)
    ├── style.css           <- all styles; uses CSS custom properties for theme
    ├── app.js              <- all JS; vanilla ES2020, no dependencies, global scope via defer
    └── data/
        ├── results.json
        └── readings.json
```

## CSS Theme Variables

```css
:root {
  --bg:          #0d0d1a;   /* near-black purple */
  --surface:     #1a1a2e;   /* card background */
  --border:      #2d2d4e;   /* card border */
  --accent-orange: #ff6b35; /* pumpkin orange */
  --accent-purple: #7b2d8b; /* deep purple */
  --accent-green:  #39d353; /* ghost green */
  --text-primary:  #e8e8f0;
  --text-muted:    #8888aa;
  --font-heading:  'Creepster', cursive;
  --font-body:     system-ui, sans-serif;
}
```

## Vercel Configuration

`vercel.json` at repo root:

```json
{
  "framework": null,
  "outputDirectory": "dashboard"
}
```

`framework: null` tells Vercel this is a plain static site with no framework build step. `outputDirectory: "dashboard"` points Vercel at the right subdirectory. No `buildCommand` is set. No `Content-Type` header rule for `/api` paths — Vercel returns 404 for any `/api/*` path with no matching file or function, which is a non-200 status and correctly triggers the replay fallback.

## Error Handling

| Scenario | Response |
|---|---|
| `results.json` or `readings.json` fails to fetch | Show full-page error banner; do not render partial UI |
| `results.json` has zero rankable objects | Leaderboard shows "No contestants found" message |
| `readings.json` has no readings for selected object | Ghost meter shows "No signal data" placeholder |
| `/api/live` times out or returns non-200 | Silent fallback to replay; badge shows "🔁 REPLAY" |
| `/api/live` returns JSON missing required fields | Treated as invalid; fallback to replay |
| 3 consecutive live-poll failures | Switch to replay; badge shows "🔁 REPLAY" |
| Browser has no network | Same as fetch failure above |

## Testing Strategy

### Unit Testing Approach

Each pure function (`sanitise`, `buildMeterPath`, `rankObjects`) is testable in isolation. Because the stack uses no build tooling, tests can be written as a plain `test.html` file that imports `app.js` and runs assertions via `console.assert`.

### Property-Based Testing Approach

Key properties to verify:
- `sanitise(obj)` never returns an object containing a privacy key
- `buildMeterPath(0, r)` produces the empty-arc path
- `buildMeterPath(1, r)` produces an arc that spans the full 180° semicircle
- `rankObjects(results)` returns only entries where `!object.startsWith("baseline")`
- `rankObjects(results)` is sorted: `result[i].gain_db >= result[i+1].gain_db` for all i

### Integration Testing Approach

Manual smoke test checklist:
1. Open `dashboard/index.html` via a local static server (`python -m http.server`)
2. Verify leaderboard shows strainer (5.27 dB), wok (3.16 dB), metal tin (2.63 dB) in that order — no medals
3. Verify leaderboard shows each object's avg_rssi alongside its baseline's avg_rssi
4. Verify caveat banner is visible without scrolling on desktop and mobile
5. Verify ghost meter arc moves based on rssi-vs-baseline, with scale labels −10 dB and +10 dB
6. Verify object selector changes the replay data
7. Verify "🔁 REPLAY" badge appears (live API absent locally)
8. Open DevTools Network tab and confirm no request contains MAC/SSID fields in the response

## Performance Considerations

- Both JSON files are small (< 50 KB). No lazy loading or pagination needed.
- The replay `setInterval` at 500 ms produces minimal CPU load.
- Google Fonts are loaded via a single `<link>` tag with `display=swap`; body text falls back to `system-ui` immediately.
- No external JS libraries. The entire `app.js` should stay under 10 KB uncompressed.

## Security Considerations

- **Privacy**: the `sanitise()` function runs over every object in both JSON arrays before any data touches the DOM. Keys with an exact lowercase match for `ssid`, `bssid`, `mac`, or `physical_address` are removed.
- **XSS**: all dynamic content is set via `textContent` or controlled SVG attribute values, never `innerHTML` with untrusted strings.
- **CSP**: a `<meta http-equiv="Content-Security-Policy">` tag restricts scripts to `'self'`; `style-src` allows `fonts.googleapis.com`; `font-src` allows `fonts.gstatic.com`.
- **Script loading**: `app.js` is loaded with `<script defer src="app.js">`, not as a `type="module"` ES module, keeping global scope and avoiding CORS restrictions when opened as a local file.

## Dependencies

| Dependency | Source | Purpose |
|---|---|---|
| Creepster font | fonts.googleapis.com | Spooky heading typeface |
| None (JS) | — | Vanilla ES2020 only |
| None (CSS) | — | Plain CSS, no framework |
| Vercel | vercel.com | Static hosting |

## Correctness Properties

### Property 1: Privacy invariant

*For any* array of raw data objects, after `sanitise` is applied to each object, no key in the resulting object has a lowercase name that is an exact match for `ssid`, `bssid`, `mac`, or `physical_address`.

**Validates: Requirements 6.1**

### Property 2: Sanitiser immutability

*For any* input object passed to `sanitise`, the original object's keys and values are unchanged after the call returns.

**Validates: Requirements 6.2**

### Property 3: Leaderboard excludes baselines

*For any* array of `ResultEntry` objects passed to `rankObjects`, every entry in the returned array satisfies `entry.object.startsWith("baseline") === false`.

**Validates: Requirements 1.1**

### Property 4: Leaderboard descending order

*For any* non-empty array of non-baseline `ResultEntry` objects, the output of `rankObjects` satisfies `result[i].gain_db >= result[i+1].gain_db` for all adjacent pairs `(i, i+1)`.

**Validates: Requirements 1.2**

### Property 5: Leaderboard entry rendering completeness

*For any* `ResultEntry` passed to the leaderboard renderer, the rendered output contains the object name, gain value in dB, the object's own avg_rssi, its baseline's avg_rssi, and the baseline name. No rank medals are rendered.

**Validates: Requirements 1.3**

### Property 6: Meter arc range

*For any* call `buildMeterPath(f, r)` where `0 ≤ f ≤ 1` and `r > 0`, the returned SVG arc path subtends an angle between 0° and 180° inclusive, equal to `f * 180°`.

**Validates: Requirements 2.1, 2.8**

### Property 7: Replay index bounds

*For any* `readings` array of length ≥ 1, the replay index satisfies `0 ≤ index < readings.length` after every tick, so no out-of-bounds access can occur.

**Validates: Requirements 2.2**

### Property 8: Replay colour range

*For any* fraction `f` in `[0, 1]`, the computed arc stroke hue is in `[10, 120]` degrees.

**Validates: Requirements 2.4**

### Property 9: Object selector filters replay data

*For any* selected object name and `readings` array, after the object selector changes, the GhostMeter replays only entries whose `object` field equals the selected name.

**Validates: Requirements 2.5**

### Property 10: Live fallback guarantee

*For any* failure mode (network error, timeout, non-200 response, or JSON missing required fields), `probeLive(t)` returns `null` and never throws, ensuring the page always reaches a defined display state.

**Validates: Requirements 3.3**

### Property 11: Mode exclusivity

*For any* startup sequence, the dashboard is in exactly one mode (LIVE or REPLAY) at any point in time, never both simultaneously.

**Validates: Requirements 3.7**
