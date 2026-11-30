# Implementation Plan: WiFi Signal Collector

## Overview

Implement `collector/collector.py` as a single-file Python 3.11 CLI tool (standard library only) with `test` and `serve` sub-commands, plus `collector/test_collector.py` for unit and property tests. Tasks are ordered so each step builds on the previous and no code is left unintegrated.

## Tasks

- [ ] 1. Scaffold file structure and core data model
  - Create `collector/collector.py` with module docstring and import block (`subprocess`, `json`, `os`, `time`, `datetime`, `argparse`, `http.server`, `mimetypes`, `dataclasses`, `typing`)
  - Define the `Reading` dataclass with fields: `timestamp: str`, `rssi: int`, `signal: int`, `band: str`, `channel: int`, `rx_rate: float`, `tx_rate: float`
  - Create empty `collector/test_collector.py` with `import unittest` and `if __name__ == "__main__": unittest.main()`
  - _Requirements: 3.1, 8.1_

- [ ] 2. Implement the netsh runner and block parser
  - [ ] 2.1 Implement `run_netsh() -> str`
    - Use `subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True, encoding="utf-8")`; fall back to `encoding="cp1252"` on `UnicodeDecodeError`
    - Raise `RuntimeError` containing stderr text on non-zero exit code
    - _Requirements: 2.1, 2.3_

  - [ ] 2.2 Implement `parse_adapter_block(text: str, adapter: str) -> Optional[Reading]`
    - Split text into per-adapter blocks on lines starting with `"Name"` and containing `":"`
    - Find the block whose `Name` value matches `adapter` (case-insensitive strip); return `None` if absent
    - Return `None` if `State` ≠ `"connected"`
    - Use an explicit allowlist of permitted keys (`Rssi`, `Signal`, `Band`, `Channel`, `Receive rate (Mbps)`, `Transmit rate (Mbps)`, `State`, `Name`); skip all other keys without storing them
    - Parse `Rssi` (int), `Signal` (int, strip `%`), `Band` (str), `Channel` (int), `Receive rate (Mbps)` (float), `Transmit rate (Mbps)` (float); return `None` on any `KeyError` or `ValueError`
    - Return `None` if `rssi` is outside −100..0 or `signal` is outside 0..100
    - Set `timestamp` to `datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")`
    - Never read, store, or return values from Privacy_Key fields: `"Physical address"`, `"AP BSSID"`, `"SSID"`, `"Profile"`, `"GUID"`, `"Description"`
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 9.2, 9.3_

  - [ ]* 2.3 Write unit tests for `parse_adapter_block`
    - Happy path: sample block from design → correct `Reading` values
    - Adapter name absent in output → `None`
    - Adapter disconnected (`State: disconnected`) → `None`
    - Two adapters present, target is second → correct `Reading`
    - `Signal` field without `%` suffix → `None`
    - `Rssi` field non-numeric → `None`
    - `rssi = 1` (positive, out of range) → `None`
    - `rssi = -101` (too low) → `None`
    - `signal = 101` → `None`
    - Privacy sentinel tests: inject exact Privacy_Key labels (`"Physical address"`, `"AP BSSID"`, `"SSID"`, `"Profile"`, `"GUID"`, `"Description"`) with sentinel values and assert none appear in the returned `Reading`
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_

  - [ ]* 2.4 Write property test for `parse_adapter_block` — Property 1 (absent adapter)
    - **Property 1: Parser returns None for absent adapter**
    - Generate synthetic netsh output blocks for adapter names that differ from the requested adapter; assert `parse_adapter_block` returns `None` for all
    - Use `unittest.TestCase.subTest` to exercise a range of adapter-name variations
    - **Validates: Requirements 3.2**

  - [ ]* 2.5 Write property test for `parse_adapter_block` — Property 2 (disconnected adapter)
    - **Property 2: Parser returns None for disconnected adapter**
    - Generate synthetic blocks for the target adapter with `State` values other than `"connected"`; assert result is `None`
    - **Validates: Requirements 3.3**

  - [ ]* 2.6 Write property test for `parse_adapter_block` — Property 3 (correct field extraction)
    - **Property 3: Parser extracts correct fields from connected block**
    - Generate synthetic connected adapter blocks with varying `rssi` (−100 to 0), `signal` (0–100), `channel` (1–165), `rx_rate`, `tx_rate` values; assert returned `Reading` fields exactly match inputs
    - **Validates: Requirements 3.1, 3.4, 3.5**

  - [ ]* 2.7 Write property test for `parse_adapter_block` — Property 7 (privacy)
    - **Property 7: Parser never surfaces MAC/BSSID/SSID**
    - Generate connected blocks containing the exact Privacy_Key labels (`"Physical address"`, `"AP BSSID"`, `"SSID"`, `"Profile"`, `"GUID"`, `"Description"`) with sentinel values; assert none appear in the returned `Reading`
    - **Validates: Requirements 3.7, 9.1, 9.2**

- [ ] 3. Implement the JSON writer
  - [ ] 3.1 Implement `append_reading(path: str, obj: str, repeat: int, reading: Reading) -> None`
    - Load existing JSON array from `path` (treat `FileNotFoundError` and `JSONDecodeError` as empty list; treat non-array top-level as empty list)
    - Build record dict with keys `object`, `repeat`, `timestamp`, `rssi`, `signal`, `band`, `channel` — no `MAC`, `BSSID`, or `SSID`
    - Validate `rssi` in −100..0, `signal` in 0..100, `channel` > 0; silently skip writing and print a warning to stdout if any check fails (do NOT raise an exception)
    - Append record and write back with `json.dump(..., indent=2)`; call `os.makedirs(os.path.dirname(path), exist_ok=True)` first
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 8.1, 8.3, 9.1_

  - [ ] 3.2 Implement `update_results(path: str, obj: str, readings: list[Reading], baseline_obj: Optional[str], dropouts: int) -> None`
    - Load existing results array (treat `FileNotFoundError` and `JSONDecodeError` as empty list)
    - Compute `avg_rssi`, `min_rssi`, `max_rssi`, `avg_signal`, `samples` from `readings`; set `band` from `readings[-1].band`; include `dropouts` in the upserted entry dict
    - Upsert entry for `obj`; write back with `json.dump(..., indent=2)`
    - After upserting, recompute `gain_db` for ALL entries: find baseline `avg_rssi` from the entry for `baseline_obj`; set `gain_db = round(entry_avg_rssi − baseline_avg_rssi, 2)` for each entry; set baseline entry's own `gain_db = 0.0`; set all entries to `null` if baseline is not found or `baseline_obj` is falsy
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8_

  - [ ]* 3.3 Write unit tests for `append_reading` and `update_results`
    - `append_reading` to absent file → creates file with one element
    - `append_reading` twice → two elements in array
    - `append_reading` with corrupt JSON → overwrites with single-element array
    - `update_results` upsert: second call replaces first entry, length unchanged
    - `gain_db` is `None` when baseline object not in results
    - `gain_db` correct when baseline object present
    - `update_results` with two non-baseline objects: after adding baseline entry, both get correct non-null `gain_db`; baseline entry gets `gain_db = 0.0`
    - `update_results` stores `dropouts` field correctly
    - _Requirements: 4.1, 4.2, 4.4, 4.6, 5.1, 5.2, 5.3, 5.4, 5.7_

  - [ ]* 3.4 Write property test for `append_reading` — Property 4 (round-trip)
    - **Property 4: readings.json round-trip**
    - Generate N `Reading` instances with varying field values; call `append_reading` N times; reload file; assert all N records match inputs exactly (int/str by equality, float within 0.001)
    - **Validates: Requirements 4.1, 8.1, 8.2**

  - [ ]* 3.5 Write property test for `update_results` — Property 5 (upsert idempotence)
    - **Property 5: results.json upsert is idempotent for same object**
    - Call `update_results` twice with the same readings list and the same `dropouts` count; assert the resulting file has exactly one entry for the object and both calls produce identical content (including `dropouts`)
    - **Validates: Requirements 5.1, 5.2**

  - [ ]* 3.6 Write property test for `update_results` — Property 6 (gain_db correctness)
    - **Property 6: gain_db correctness and null behaviour**
    - For baseline present: assert `gain_db == round(avg_rssi − baseline_avg_rssi, 2)` across a range of rssi values; assert baseline entry's own `gain_db == 0.0`
    - For baseline absent: assert `gain_db is None`
    - **Validates: Requirements 5.3, 5.4, 5.6**

  - [ ]* 3.7 Write property test for `append_reading` — Property 8 (privacy in records)
    - **Property 8: readings.json records never contain privacy-sensitive fields**
    - For arbitrary `Reading` inputs, assert no key or value in the written JSON record corresponds to `MAC`, `BSSID`, or `SSID`
    - **Validates: Requirements 4.3, 9.1**

- [ ] 4. Checkpoint — Ensure all tests pass
  - Run `python -m unittest collector/test_collector.py` and confirm all tests pass; ask the user if questions arise.

- [ ] 5. Implement the test runner and serve runner
  - [ ] 5.1 Implement helper `countdown(seconds: int, label: str) -> None`
    - Loop from `seconds` down to 1, printing `\r{label} {remaining:3d}s remaining...` with `end=""` and `flush=True`; print a final newline
    - _Requirements: 6.3_

  - [ ] 5.2 Implement `run_test(adapter: str, obj: str, seconds: int, repeat: int, baseline: str, readings_path: str, results_path: str) -> None`
    - Accept `--baseline` argument (default `"baseline"`); pass it to `update_results`
    - For each repeat (1-based): call `countdown(15, "Next repeat in")` before repeats 2+
    - Inner polling loop: record start time, poll every 2 s (sleep = max(0, 2 − elapsed)); call `run_netsh()`, catch `RuntimeError` (print warning, increment `dropout_count`, skip); call `parse_adapter_block`, handle `None` with skip message per requirement 6.8 and increment `dropout_count`
    - On successful reading: print all seven fields; call `append_reading`
    - After each repeat: print avg/min/max rssi for that repeat; if repeat captured zero valid readings print `"[ghost] signal lost"` and continue to next repeat; otherwise call `update_results` with all readings collected so far for `obj` and the cumulative `dropout_count`
    - If the entire run across all repeats captures zero valid readings: print `"[ghost] signal lost"` and return without calling `update_results`
    - _Requirements: 2.2, 2.4, 2.5, 6.1, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 6.9, 6.10, 6.11_

  - [ ] 5.3 Implement `run_serve(adapter: str, port: int, dashboard_dir: str) -> None`
    - Subclass `http.server.BaseHTTPRequestHandler`; strip query strings using `urllib.parse.urlparse(self.path).path` before routing
    - Route `GET "/"` to serve `dashboard/index.html`
    - Route `GET /api/live`: invoke `run_netsh` → `parse_adapter_block` → return JSON with `Cache-Control: no-store` header; return `{"error": "..."}` with HTTP 200 and `Cache-Control: no-store` if result is `None`; never include MAC/BSSID/SSID in response
    - For all other paths: resolve path inside `dashboard_dir` using `os.path.realpath`; return 403 if outside; serve file with `Content-Type` from `mimetypes.guess_type`; return 404 if file absent
    - Bind `ThreadingHTTPServer` to `("127.0.0.1", port)`; catch `OSError` on bind and print port-haunted message then exit with code 1
    - _Requirements: 7.1, 7.3, 7.4, 7.5, 7.6, 7.7, 7.8, 7.9, 7.10, 7.11, 9.1_

- [ ] 6. Implement the CLI entry point and wire everything together
  - [ ] 6.1 Implement `main() -> None`
    - Create `ArgumentParser` with global `--adapter` (default `"Wi-Fi 3"`)
    - Add `test` sub-parser with `--object` (required str), `--seconds` (int, default 30), `--repeat` (int, default 1), `--baseline` (str, default `"baseline"`); validate `--seconds` and `--repeat` both ≥ 1 and exit code 2 on failure
    - Add `serve` sub-parser with `--port` (int, default 8765); validate 1–65535 and exit code 2 on failure
    - Dispatch to `run_test` or `run_serve`; derive `readings_path` and `results_path` as `Path(__file__).parent.parent / "dashboard" / "data"`
    - Import `pathlib.Path` and `urllib.parse`
    - Add `if __name__ == "__main__": main()` guard at module bottom
    - _Requirements: 1.1, 1.2, 1.3, 4.7, 5.8, 6.1, 6.2, 7.1, 7.2_

  - [ ]* 6.2 Write unit tests for CLI argument validation
    - `--seconds 0` exits with code 2
    - `--repeat 0` exits with code 2
    - `--port 0` exits with code 2
    - `--port 65536` exits with code 2
    - _Requirements: 6.2, 7.2_

- [ ] 7. Final checkpoint — Ensure all tests pass
  - Run `python -m unittest collector/test_collector.py` and confirm all tests pass; ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP
- Each task references specific requirements for traceability
- Checkpoints validate incremental progress before moving to the next phase
- Property tests use `unittest.TestCase.subTest` — no external PBT library required
- Unit tests and property tests live together in `collector/test_collector.py`

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2.1", "2.2"] },
    { "id": 2, "tasks": ["2.3", "2.4", "2.5", "2.6", "2.7"] },
    { "id": 3, "tasks": ["3.1", "3.2"] },
    { "id": 4, "tasks": ["3.3", "3.4", "3.5", "3.6", "3.7"] },
    { "id": 5, "tasks": ["4"] },
    { "id": 6, "tasks": ["5.1", "5.2", "5.3"] },
    { "id": 7, "tasks": ["6.1"] },
    { "id": 8, "tasks": ["6.2"] },
    { "id": 9, "tasks": ["7"] }
  ]
}
```
