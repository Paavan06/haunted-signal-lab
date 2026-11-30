# Design Document: WiFi Signal Collector

## Overview

`collector/collector.py` is a single-file Python 3.11 CLI tool (standard library only) that runs on Windows 11. It polls `netsh wlan show interfaces` every 2 seconds to measure WiFi signal strength for a chosen adapter, writes structured JSON data files consumed by the Haunted Signal Lab dashboard, and optionally serves those files over HTTP with a live-reading API endpoint.

The collector has two sub-commands: `test` (structured measurement runs with per-repeat summaries) and `serve` (local HTTP + live API). It never captures, stores, or displays MAC address, BSSID, or SSID.

---

## Architecture

```mermaid
graph TD
    CLI["CLI Entry Point\ncollector.py __main__"] --> PARSE["ArgumentParser\n--adapter, subcommands"]
    PARSE --> TEST["test command\n--object --seconds --repeat"]
    PARSE --> SERVE["serve command\n--port"]

    TEST --> NETSH["netsh runner\nsubprocess.run"]
    NETSH --> PARSER["Block Parser\nparse_adapter_block()"]
    PARSER --> READING["Reading dataclass\nrssi, signal, band, channel, rx_rate, tx_rate"]
    READING --> PRINTER["Live printer\nprint_reading()"]
    READING --> WRITER["JSON writer\nappend_readings_json()\nupdate_results_json()"]

    SERVE --> HTTP["ThreadingHTTPServer\n(stdlib http.server)"]
    HTTP --> STATIC["Static handler\nserve dashboard/ files"]
    HTTP --> LIVEAPI["GET /api/live\nnetsh → parse → JSON"]
```

---

## Sequence Diagrams

### test command flow

```mermaid
sequenceDiagram
    participant User
    participant CLI
    participant Netsh
    participant Parser
    participant JSONWriter

    User->>CLI: python collector.py test --object wok --seconds 30 --repeat 3
    loop repeat 1..3
        CLI->>User: countdown 15 s (skipped for repeat 1)
        loop every 2 s for --seconds
            CLI->>Netsh: subprocess.run(netsh wlan show interfaces)
            Netsh-->>CLI: stdout text
            CLI->>Parser: parse_adapter_block(text, adapter)
            Parser-->>CLI: Reading | None
            CLI->>User: print live reading
            CLI->>JSONWriter: append to readings.json
        end
        CLI->>User: print avg/min/max Rssi for this repeat
        CLI->>JSONWriter: update results.json summary
    end
```

### serve command flow

```mermaid
sequenceDiagram
    participant Browser
    participant ThreadingHTTPServer
    participant Netsh
    participant Parser

    Browser->>ThreadingHTTPServer: GET /
    ThreadingHTTPServer-->>Browser: dashboard/index.html

    Browser->>ThreadingHTTPServer: GET /api/live?t=123
    Note over ThreadingHTTPServer: strip query string → /api/live
    ThreadingHTTPServer->>Netsh: subprocess.run(netsh wlan show interfaces)
    Netsh-->>ThreadingHTTPServer: stdout text
    ThreadingHTTPServer->>Parser: parse_adapter_block(text, adapter)
    Parser-->>ThreadingHTTPServer: Reading | None
    ThreadingHTTPServer-->>Browser: JSON reading or {"error": "..."}\n(Cache-Control: no-store)
```

---

## Components and Interfaces

### Component 1: CLI Entry Point

**Purpose**: Parse arguments and dispatch to `run_test()` or `run_serve()`.

**Interface**:
```python
def main() -> None:
    """Entry point. Parses sys.argv and calls run_test or run_serve."""
```

**Responsibilities**:
- Define `ArgumentParser` with global `--adapter` (default `"Wi-Fi 3"`)
- Register `test` and `serve` sub-parsers
- Call the appropriate runner

---

### Component 2: netsh Runner

**Purpose**: Execute `netsh wlan show interfaces` and return raw stdout.

**Interface**:
```python
def run_netsh() -> str:
    """
    Run `netsh wlan show interfaces` and return stdout as a string.
    Raises RuntimeError if the command fails.
    """
```

**Responsibilities**:
- Use `subprocess.run` with `capture_output=True`, `text=True`, `encoding="utf-8"` (fallback `"cp1252"`)
- Raise `RuntimeError` on non-zero exit code

---

### Component 3: Block Parser

**Purpose**: Extract one adapter's metrics from netsh output. This is the core testable logic.

**Interface**:
```python
from dataclasses import dataclass
from typing import Optional

@dataclass
class Reading:
    timestamp: str      # ISO-8601 UTC
    rssi: int           # dBm, range −100 to 0 inclusive
    signal: int         # 0-100 %
    band: str           # e.g. "5 GHz"
    channel: int
    rx_rate: float      # Mbps
    tx_rate: float      # Mbps

def parse_adapter_block(text: str, adapter: str) -> Optional[Reading]:
    """
    Find the block for `adapter` in netsh output and return a Reading.
    Returns None if the adapter is not found, its State is not 'connected',
    any required field is missing/malformed, or rssi/signal are out of range.
    Uses an explicit allowlist of permitted keys; all other keys (including
    all Privacy_Keys) are ignored without being read or stored.
    """
```

**Responsibilities**:
- Split `text` into per-adapter blocks on lines that start with `"Name"`
- Select the block whose `Name` value equals `adapter` (case-insensitive strip)
- Reject blocks where `State` ≠ `"connected"`
- Parse only the allowlisted fields: `Rssi`, `Signal`, `Band`, `Channel`, `Receive rate (Mbps)`, `Transmit rate (Mbps)`
- Reject parsed `rssi` outside −100..0 or `signal` outside 0..100 by returning `None`
- Stamp `timestamp` as `datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")`
- Return `None` on any parse failure; never raise an exception

---

### Component 4: JSON Writer

**Purpose**: Persist readings and per-object summaries to `dashboard/data/`.

**Interface**:
```python
def append_reading(path: str, obj: str, repeat: int, reading: Reading) -> None:
    """
    Append one record to readings.json (creates file if absent).
    Record schema: {object, repeat, timestamp, rssi, signal, band, channel}.
    """

def update_results(path: str, obj: str, readings: list[Reading],
                   baseline_obj: Optional[str], dropouts: int) -> None:
    """
    Upsert one summary entry in results.json for `obj`.
    Computes avg_rssi, min_rssi, max_rssi, avg_signal, samples, dropouts.
    After upserting, recomputes gain_db for ALL entries relative to baseline_obj.
    Sets baseline entry's own gain_db = 0.0; sets gain_db = null if baseline absent.
    """
```

**Responsibilities**:
- Atomically read-modify-write JSON (read whole file, mutate list in memory, write back)
- Resolve `dashboard/data/` as `Path(__file__).parent.parent / "dashboard" / "data"` (parent of the `collector/` folder), not relative to cwd
- Create `dashboard/data/` directory if absent using `os.makedirs(..., exist_ok=True)`
- `readings.json` is a JSON array of flat objects; `results.json` is a JSON array of summary objects
- Never store MAC, BSSID, or SSID

---

### Component 5: test Runner

**Purpose**: Orchestrate measurement repeats with countdown, live printing, and JSON writing.

**Interface**:
```python
def run_test(adapter: str, obj: str, seconds: int, repeat: int,
             baseline: str, readings_path: str, results_path: str) -> None:
    """
    Run `repeat` measurement rounds of `seconds` each.
    Waits 15 s before each round (with countdown) except the first.
    Prints each live reading and per-round avg/min/max Rssi.
    Tracks dropout count across all intervals in the run.
    If a repeat has zero valid readings, prints '[ghost] signal lost' and continues.
    If the entire run has zero valid readings, prints '[ghost] signal lost' and returns
    without calling update_results.
    Writes to readings.json and results.json after each round with dropout count.
    `readings_path` and `results_path` are resolved as siblings of the collector/ folder
    at <repo root>/dashboard/data/ using Path(__file__).parent.parent / "dashboard" / "data".
    """
```

**Responsibilities**:
- Accept `--baseline` argument (default `"baseline"`)
- Countdown using `\r` carriage-return in-place printing
- Collect readings at 2-second intervals; skip `None` readings (adapter gone mid-run)
- Increment dropout counter for every interval where `parse_adapter_block` returns `None` or `run_netsh` raises `RuntimeError`
- Print per-repeat summary after each round; print `"[ghost] signal lost"` for zero-reading repeats
- Skip `update_results` if the entire run produces zero valid readings
- Call `append_reading` for every successful reading
- Call `update_results` after every repeat (when at least one reading exists) with all readings collected so far for this object and the cumulative dropout count

---

### Component 6: serve Runner

**Purpose**: Serve the dashboard folder as static files and expose `/api/live`.

**Interface**:
```python
def run_serve(adapter: str, port: int, dashboard_dir: str) -> None:
    """
    Start a ThreadingHTTPServer on `port` bound to 127.0.0.1.
    Serves files from `dashboard_dir`.
    GET /api/live returns the latest reading for `adapter` as JSON
    with Cache-Control: no-store (both success and error responses).
    GET / serves dashboard/index.html.
    """
```

**Responsibilities**:
- Subclass `http.server.BaseHTTPRequestHandler`
- Use `ThreadingHTTPServer` (from `http.server`) so concurrent requests do not block each other
- Strip query strings before routing using `urllib.parse.urlparse(self.path).path`
- Route `"/"` → serve `dashboard/index.html`
- Route `/api/live` → run_netsh → parse → return JSON (200) with `Cache-Control: no-store` header; return `{"error": "..."}` with HTTP 200 and `Cache-Control: no-store` if `parse_adapter_block` returns `None`
- All other paths → serve static files from `dashboard_dir` (using `mimetypes` for Content-Type)
- Validate that any static file path resolves inside `dashboard_dir` before serving (path traversal prevention)
- Bind to `127.0.0.1` only
- Never return or log MAC, BSSID, or SSID fields

---

## Data Models

### readings.json — append-only array

```python
[
    {
        "object":    str,   # e.g. "wok"
        "repeat":   int,    # 1-based repeat index
        "timestamp": str,   # ISO-8601 UTC, e.g. "2024-10-31T22:00:00.123456Z"
        "rssi":     int,    # dBm, e.g. -59
        "signal":   int,    # 0-100
        "band":     str,    # e.g. "5 GHz"
        "channel":  int     # e.g. 149
    },
    ...
]
```

**Validation Rules**:
- `rssi` is an integer in the range −100 to 0 (inclusive)
- `signal` is 0–100 inclusive
- `band` is a non-empty string
- `channel` is a positive integer

---

### results.json — keyed by object name, stored as array

```python
[
    {
        "object":    str,
        "band":      str,
        "samples":   int,
        "avg_rssi":  float,
        "min_rssi":  int,
        "max_rssi":  int,
        "avg_signal": float,
        "gain_db":   float | None,  # null until baseline measured; 0.0 for baseline itself
        "dropouts":  int            # failed polling intervals in the measurement session
    },
    ...
]
```

---

## Algorithmic Pseudocode

### Main Parsing Algorithm

```python
# Explicit allowlist of permitted field labels (case-insensitive after strip)
ALLOWED_KEYS = {
    "state", "band", "channel",
    "receive rate (mbps)", "transmit rate (mbps)",
    "signal", "rssi",
}
# Privacy_Keys that must never be read or stored
PRIVACY_KEYS = {
    "physical address", "ap bssid", "ssid",
    "profile", "guid", "description",
}

def parse_adapter_block(text: str, adapter: str) -> Optional[Reading]:
    # Split into blocks; each block starts at a "Name" line
    lines = text.splitlines()
    blocks = []
    current = []
    for line in lines:
        if line.strip().startswith("Name") and ":" in line:
            if current:
                blocks.append(current)
            current = [line]
        else:
            current.append(line)
    if current:
        blocks.append(current)

    # Find matching adapter block using the Name line only (not stored in Reading)
    target_block = None
    for block in blocks:
        kv = {}
        for line in block:
            if ":" in line:
                label, _, value = line.partition(":")
                key = label.strip().lower()
                # Only store allowed keys; skip privacy keys and all others
                if key == "name":
                    kv["name"] = value.strip()
                elif key in ALLOWED_KEYS:
                    kv[key] = value.strip()
                # Privacy_Keys and all other keys: silently skipped — never stored
        if kv.get("name", "").lower() == adapter.strip().lower():
            target_block = kv
            break

    if target_block is None:
        return None  # adapter not found

    if target_block.get("state", "").strip().lower() != "connected":
        return None  # adapter exists but not connected

    # Extract fields; return None on any missing/malformed field
    try:
        rssi = int(target_block["rssi"])
        signal_str = target_block["signal"].replace("%", "").strip()
        signal = int(signal_str)
        band = target_block["band"].strip()
        channel = int(target_block["channel"])
        rx_rate = float(target_block["receive rate (mbps)"])
        tx_rate = float(target_block["transmit rate (mbps)"])
    except (KeyError, ValueError):
        return None

    # Validate ranges
    if not (-100 <= rssi <= 0):
        return None
    if not (0 <= signal <= 100):
        return None

    return Reading(
        timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        rssi=rssi,
        signal=signal,
        band=band,
        channel=channel,
        rx_rate=rx_rate,
        tx_rate=tx_rate,
    )
```

**Preconditions:**
- `text` is a non-empty string containing output from `netsh wlan show interfaces`
- `adapter` is a non-empty string naming the target adapter

**Postconditions:**
- Returns a `Reading` with all fields populated if and only if the named adapter is present, connected, all required fields parse successfully, `rssi` is in −100..0, and `signal` is in 0..100
- Returns `None` if the adapter is absent, disconnected, any required field cannot be parsed, or either range check fails
- Never raises an exception
- Does not read, store, or return any value from Privacy_Key fields (`"Physical address"`, `"AP BSSID"`, `"SSID"`, `"Profile"`, `"GUID"`, `"Description"`)

**Loop Invariants:**
- After processing each line, `current` holds the lines of the in-progress block
- After each outer-loop iteration over `blocks`, the matched block (if any) is in `target_block`
- Key-value loop: at each iteration, only keys in `ALLOWED_KEYS` have been stored; all Privacy_Keys have been skipped

---

### Countdown Algorithm

```python
def countdown(seconds: int, label: str) -> None:
    for remaining in range(seconds, 0, -1):
        print(f"\r{label} {remaining:3d}s remaining...", end="", flush=True)
        time.sleep(1)
    print()  # newline after countdown
```

**Preconditions:** `seconds >= 0`
**Postconditions:** Exactly `seconds` seconds elapse; cursor returns to new line.

---

### update_results Algorithm

```python
def update_results(path: str, obj: str, readings: list[Reading],
                   baseline_obj: Optional[str], dropouts: int) -> None:
    # Load existing results
    try:
        with open(path) as f:
            results: list[dict] = json.load(f)
        if not isinstance(results, list):
            results = []
    except (FileNotFoundError, json.JSONDecodeError):
        results = []

    # Compute stats for this object (using all readings passed in)
    rssi_values = [r.rssi for r in readings]
    avg_rssi = round(sum(rssi_values) / len(rssi_values), 2)

    new_entry = {
        "object": obj,
        "band": readings[-1].band,
        "samples": len(readings),
        "avg_rssi": avg_rssi,
        "min_rssi": min(rssi_values),
        "max_rssi": max(rssi_values),
        "avg_signal": round(sum(r.signal for r in readings) / len(readings), 2),
        "gain_db": None,   # filled in by global recompute below
        "dropouts": dropouts,
    }

    # Upsert this object's entry
    for i, entry in enumerate(results):
        if entry["object"] == obj:
            results[i] = new_entry
            break
    else:
        results.append(new_entry)

    # Global gain_db recompute: find baseline avg_rssi
    baseline_rssi: Optional[float] = None
    if baseline_obj:
        for entry in results:
            if entry["object"] == baseline_obj:
                baseline_rssi = entry["avg_rssi"]
                break

    # Apply gain_db to every entry
    for entry in results:
        if baseline_rssi is None:
            entry["gain_db"] = None
        elif entry["object"] == baseline_obj:
            entry["gain_db"] = 0.0
        else:
            entry["gain_db"] = round(entry["avg_rssi"] - baseline_rssi, 2)

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(results, f, indent=2)
```

**Preconditions:** `readings` is non-empty; `path` ends in `.json`; `dropouts >= 0`
**Postconditions:**
- `results.json` contains exactly one entry for `obj` with correct stats and the given `dropouts` count.
- All other entries are unchanged except that their `gain_db` has been recomputed globally.
- If `baseline_obj` is present in `results.json`, its `gain_db` is `0.0` and every other entry's `gain_db` equals `round(entry_avg_rssi − baseline_avg_rssi, 2)`.
- If `baseline_obj` is absent or `None`, all entries have `gain_db = None`.

**Loop Invariants:**
- Upsert loop: all previously examined entries in `results` are unchanged at the moment of examination.
- If the for-else `else` branch executes, `obj` was not found, so it is appended.
- Global recompute loop: at each iteration, all previously processed entries have their `gain_db` correctly set.

---

## Key Functions with Formal Specifications

### `parse_adapter_block(text, adapter) -> Optional[Reading]`

**Preconditions:**
- `text` is a `str`; may be empty
- `adapter` is a non-empty `str`

**Postconditions:**
- If adapter block found AND `State == "connected"` AND all required fields parse AND `rssi` in −100..0 AND `signal` in 0..100: returns `Reading`
- Otherwise: returns `None`
- Never raises an exception
- Returned `Reading` contains no value derived from Privacy_Key fields

---

### `append_reading(path, obj, repeat, reading) -> None`

**Preconditions:**
- `reading` is a valid `Reading` instance
- `repeat >= 1`

**Postconditions:**
- File at `path` is a valid JSON array
- Last element of array matches `{object: obj, repeat: repeat, ...reading fields}`
- Length of array increased by exactly 1 (or equals 1 if file was absent)

---

### `run_test(adapter, obj, seconds, repeat, baseline, readings_path, results_path) -> None`

**Preconditions:**
- `seconds >= 1`, `repeat >= 1`
- `adapter` is non-empty

**Postconditions:**
- `readings.json` has been extended with all successful readings from this run (if any)
- `results.json` has been updated with the latest summary for `obj` (only if at least one valid reading was captured across all repeats)
- Exactly `repeat` rounds were attempted; each round lasted `seconds` seconds
- If a repeat captures zero valid readings, `"[ghost] signal lost"` was printed and the run continued
- If the entire run captures zero valid readings, `"[ghost] signal lost"` was printed and `update_results` was not called

---

### `update_results(path, obj, readings, baseline_obj, dropouts) -> None`

**Preconditions:**
- `readings` is non-empty
- `path` ends in `.json`
- `dropouts >= 0`

**Postconditions:**
- File at `path` is a valid JSON array
- Contains exactly one entry for `obj` with correct stats, `dropouts` count, and `gain_db`
- If `baseline_obj` is present in the array, every entry's `gain_db` has been globally recomputed; baseline entry has `gain_db = 0.0`
- All other entries' non-`gain_db` fields are unchanged

---

## Example Usage

```python
# From the command line:
# python collector/collector.py test --object wok --seconds 30 --repeat 3
# python collector/collector.py --adapter "Wi-Fi 3" test --object baseline --seconds 60 --repeat 1
# python collector/collector.py serve --port 8765

# Programmatic (unit test context):
sample = """
Name                   : Wi-Fi 3
State                  : connected
Band                   : 5 GHz
Channel                : 149
Receive rate (Mbps)    : 325
Transmit rate (Mbps)   : 325
Signal                 : 76%
Rssi                   : -59
"""
reading = parse_adapter_block(sample, "Wi-Fi 3")
assert reading is not None
assert reading.rssi == -59
assert reading.signal == 76
assert reading.channel == 149
```

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Parser returns None for absent adapter

*For any* netsh output string that does not contain a block whose `Name` value equals the requested adapter name, `parse_adapter_block` SHALL return `None`.

**Validates: Requirements 3.2**

### Property 2: Parser returns None for disconnected adapter

*For any* netsh output string containing a block for the requested adapter whose `State` is not `"connected"`, `parse_adapter_block` SHALL return `None`.

**Validates: Requirements 3.3**

### Property 3: Parser extracts correct fields from connected block

*For any* well-formed connected adapter block with varying `rssi` (in −100..0), `signal` (in 0..100), `band`, `channel`, `rx_rate`, and `tx_rate` values, `parse_adapter_block` SHALL return a `Reading` whose fields exactly match the values in the block.

**Validates: Requirements 3.1, 3.4, 3.5**

### Property 4: readings.json round-trip

*For any* valid `Reading` appended via `append_reading`, loading `readings.json` and finding the last entry SHALL produce an equivalent object (all fields preserved after JSON serialization/deserialization).

**Validates: Requirements 4.1, 8.1, 8.2**

### Property 5: results.json upsert is idempotent for same object

*For any* object name, calling `update_results` twice with the same readings list and the same `dropouts` count SHALL produce the same `results.json` entry as calling it once (idempotence). The entry SHALL include the correct `dropouts` value from the argument passed.

**Validates: Requirements 5.1, 5.2**

### Property 6: gain_db correctness and null behaviour

*For any* call to `update_results` where the baseline object is present in `results.json`, every entry's `gain_db` SHALL equal `round(entry_avg_rssi − baseline_avg_rssi, 2)`, and the baseline entry's own `gain_db` SHALL be `0.0`; and *for any* call where no entry for the baseline object exists (or no baseline name is given), `gain_db` SHALL be `None` (serialized as JSON `null`) for all entries.

**Validates: Requirements 5.3, 5.4, 5.6**

### Property 7: Parser never surfaces privacy-sensitive fields

*For any* netsh output string containing sentinel values under the exact Privacy_Key labels (`"Physical address"`, `"AP BSSID"`, `"SSID"`, `"Profile"`, `"GUID"`, `"Description"`), the `Reading` returned by `parse_adapter_block` SHALL contain no value derived from those sentinel values, and no file written by the JSON_Writer SHALL contain those values.

**Validates: Requirements 3.7, 3.8, 9.1, 9.2, 9.4**

### Property 8: readings.json records never contain privacy-sensitive fields

*For any* `Reading` written via `append_reading`, the resulting JSON record SHALL contain no key or value corresponding to `"Physical address"`, `"AP BSSID"`, `"SSID"`, `"Profile"`, `"GUID"`, or `"Description"`.

**Validates: Requirements 4.3, 9.1**

### Property 9: Parser returns None for out-of-range rssi or signal

*For any* netsh output block where `rssi` is outside −100..0 (inclusive) or `signal` is outside 0..100 (inclusive), `parse_adapter_block` SHALL return `None` without raising an exception.

**Validates: Requirements 3.9**

---

## Error Handling

### Scenario 1: netsh command fails

**Condition**: `subprocess.run` returns a non-zero exit code (e.g. WLAN service stopped).
**Response**: Raise `RuntimeError` with the stderr text; `run_test` catches it, prints a warning, and skips that polling interval.
**Recovery**: Next 2-second poll retries automatically.

### Scenario 2: Adapter not found or disconnected

**Condition**: `parse_adapter_block` returns `None`.
**Response**: Print `"[ghost] adapter not found or not connected — skipping"` and skip the reading.
**Recovery**: Polling continues; reading is not written to JSON.

### Scenario 3: JSON file corrupt

**Condition**: `json.JSONDecodeError` on reading `readings.json` or `results.json`.
**Response**: Treat file as empty list and overwrite on next write.
**Recovery**: Data loss limited to previous corrupt file; new writes succeed.

### Scenario 4: `dashboard/data/` directory absent

**Condition**: First run, directory not yet created.
**Response**: `os.makedirs(Path(__file__).parent.parent / "dashboard" / "data", exist_ok=True)` creates it before writing. Path is always relative to the `collector/` folder's parent, never to cwd.
**Recovery**: Transparent to user.

### Scenario 5: Port already in use (serve)

**Condition**: `OSError: [Errno 10048]` on `HTTPServer.server_bind()`.
**Response**: Print `"[ghost] port {port} is haunted — try another"` and exit with code 1.
**Recovery**: User re-runs with a different `--port`.

---

## Testing Strategy

### Unit Testing Approach

All unit tests use `unittest` from the standard library and live in `collector/test_collector.py`.

Key test cases for `parse_adapter_block`:
- Happy path: the sample block from the feature spec → correct `Reading` values
- Adapter name missing: entire output has no matching `Name` → `None`
- Adapter disconnected: block present, `State: disconnected` → `None`
- Two adapters in output: target adapter is the second one → correct `Reading`
- Signal field without `%` suffix — graceful `None`
- Rssi field non-numeric — graceful `None`

Key test cases for `append_reading` / `update_results`:
- Append to absent file → creates file with one element
- Append twice → two elements
- `update_results` upsert: second call replaces first entry, not appends
- `gain_db` is `None` when baseline object not in results

### Property-Based Testing Approach

No external PBT library is used (standard library only). Property tests are expressed as parameterized `unittest` cases exercising a range of synthetic inputs.

**Property Test Library**: `unittest` (parametrize with `subTest`)

Targeted properties:
- Property 3: generate synthetic adapter blocks with varying rssi/signal/channel values and verify round-trip fidelity
- Property 4: append N readings, reload JSON, confirm all N records match

### Integration Testing Approach

Not included in the initial implementation — the tool is a hackathon project. Manual end-to-end validation suffices.

---

## Performance Considerations

- `netsh` takes ~200–400 ms on Windows 11; polling at 2-second intervals leaves ample headroom.
- JSON files are read and rewritten in full on every update. For a 30-second, 3-repeat run (~45 readings) this is negligible (<10 KB).
- The HTTP server uses `ThreadingHTTPServer`; concurrent requests from one local browser tab are handled without blocking.

---

## Security Considerations

- Never expose MAC address, BSSID, or SSID in any output, JSON file, log, or HTTP response.
- The serve command uses `ThreadingHTTPServer` and binds to `127.0.0.1` (localhost only) by default to avoid exposing readings on the LAN.
- Path traversal: static file handler validates that the resolved path is inside `dashboard_dir` before serving.

---

## Dependencies

- Python 3.11+ standard library only (compatible with 3.14): `subprocess`, `json`, `os`, `pathlib`, `time`, `datetime`, `timezone`, `argparse`, `http.server`, `mimetypes`, `unittest`, `dataclasses`, `typing`, `urllib.parse`
- `datetime.utcnow()` is **not used** (deprecated in Python 3.12); all UTC timestamps are produced via `datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")`
- No `pip` installs required
- Requires Windows 11 with `netsh` available on PATH and the WLAN AutoConfig service running
