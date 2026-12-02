# Implementation Plan: WiFi Signal Collector Fixes

## Overview

Three targeted fixes to `collector/collector.py` with accompanying unit tests
in `collector/test_collector.py`. All changes must keep
`py -m unittest discover -s collector` passing.

## Tasks

- [x] 1. Fix 1 — Add `_StrictServer` and use it in `run_serve`
  - Define `_StrictServer(http.server.ThreadingHTTPServer)` with
    `allow_reuse_address = False` at module level in `collector.py`
  - Replace the `http.server.ThreadingHTTPServer(...)` call inside `run_serve`
    with `_StrictServer(...)`
  - _Requirements: 1.1, 1.2_

  - [x]* 1.1 Write unit test `TestRunServePortInUse`
    - Patch `socket.socket` so `bind()` raises `OSError`
    - Call `run_serve("Wi-Fi", 8765, "/tmp/dash")`
    - Assert `SystemExit(1)` is raised
    - Assert stdout contains `"haunted"`
    - _Requirements: 1.3, 1.4_

- [x] 2. Fix 2 — Catch `KeyboardInterrupt` in `main()` for the `test` sub-command
  - Wrap the `run_test(...)` call in `main()` with
    `try / except KeyboardInterrupt: print("[ghost] run cancelled")`
  - _Requirements: 2.1, 2.2_

  - [x]* 2.1 Write unit test `TestMainKeyboardInterrupt`
    - Patch `collector.collector.run_test` to raise `KeyboardInterrupt`
    - Set `sys.argv` to a valid `test` invocation
    - Capture stdout and call `main()`
    - Assert stdout contains `"[ghost] run cancelled"`
    - Assert no `SystemExit` with code != 0 is raised
    - _Requirements: 2.3_

- [x] 3. Fix 3 — Clear stale readings at the start of `run_test`
  - At the top of `run_test`, before the measurement loop:
    1. If `readings_path` does not exist, write `[]` to it
    2. Load the JSON array (use `[]` on `JSONDecodeError` or `OSError`)
    3. Filter out records where `record.get("object") == obj`
    4. Write the filtered list back to `readings_path`
  - _Requirements: 3.1, 3.2_

  - [x]* 3.1 Write unit test `TestRunTestStaleReadingsCleared`
    - In a temp directory, write two stale records for `"wok"` and one for
      `"shelf"` to `readings.json` using `append_reading`
    - Patch `run_netsh` / `parse_adapter_block` to return one valid reading
    - Call `run_test` for `"wok"`
    - Assert `readings.json` contains exactly one `"wok"` record (the new one)
      plus the untouched `"shelf"` record
    - _Requirements: 3.3_
    - **Property 1: Stale-record purge preserves unrelated objects**
    - **Validates: Requirements 3.1**

- [x] 4. Checkpoint — run full test suite
  - Ensure all tests pass, ask the user if questions arise.

- [x] 5. Add `"baseline"` field to results.json entries and update `update_results`
  - In `update_results`, when building `new_entry`, add `"baseline": baseline_obj or "baseline"` as a field
  - Change the global gain_db recompute so each entry uses **its own** `entry["baseline"]` to look up the baseline avg_rssi, rather than a single shared `baseline_obj`
  - For an entry whose `entry["baseline"]` names an object not present in results, set `gain_db = None`
  - Never touch `readings.json` or any `avg_rssi` value
  - _Requirements: 4.1, 4.2, 4.3_

- [x] 6. Add `rebaseline` sub-command
  - Add a `rebaseline` sub-parser to `main()` with two required arguments: `--object NAME` and `--baseline NAME`
  - Implement `run_rebaseline(path: str, obj: str, new_baseline: str) -> None`:
    - Load results.json (print error + exit 1 if file missing or not a list)
    - Find the entry for `obj` (print error + exit 1 if not found)
    - Find the entry for `new_baseline` (print error + exit 1 if not found)
    - Set `entry["baseline"] = new_baseline` for `obj`'s entry
    - Recompute gain_db for ALL entries using each entry's own `"baseline"` field (same logic as updated `update_results`)
    - Write results.json back; never touch readings.json
    - Print `[rebaseline] obj -> new_baseline` on success
  - _Requirements: 5.1, 5.2, 5.3, 5.4_

- [x] 7. Tests for per-object baseline and rebaseline
  - `TestUpdateResultsPerObjectBaseline`:
    - Call `update_results` for two objects with different baselines; assert each entry's `"baseline"` field matches what was passed; assert each `gain_db` is computed against that entry's own baseline
    - Assert `avg_rssi` values are not modified
  - `TestRunRebaseline`:
    - Build a temp results.json with entries for `"baseline"`, `"wok"`, `"strainer"`, `"tin"`, `"baseline-end"` using real avg_rssi values (baseline=-48.29, wok=-45.13, strainer=-43.02, tin=-39.44, baseline-end=-42.07); all entries start with `"baseline": "baseline"`
    - Call `run_rebaseline(path, obj="tin", new_baseline="baseline-end")`
    - Assert `tin` gain_db == 2.63
    - Assert `wok` gain_db == 3.16 (still uses `"baseline"`)
    - Assert `strainer` gain_db == 5.27 (still uses `"baseline"`)
    - Assert no entry's `avg_rssi` changed
  - `TestRebaselineErrors`:
    - Missing object -> SystemExit(1)
    - Missing baseline -> SystemExit(1)
    - Missing results.json -> SystemExit(1)
  - _Requirements: 4.3, 5.2, 5.3, 5.4_

- [x] 8. Checkpoint — run full test suite and execute rebaseline command
  - Run `py -m unittest discover -s collector` — all tests must pass
  - Run `py collector\collector.py rebaseline --object tin --baseline baseline-end` against the live results.json
  - Verify wok gain_db=3.16, strainer gain_db=5.27, tin gain_db=2.63
  - _Requirements: all_

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP
- Each task references specific requirements for traceability
- Property tests validate universal correctness properties

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["2.1"] },
    { "id": 2, "tasks": ["3.1"] },
    { "id": 3, "tasks": ["4"] },
    { "id": 4, "tasks": ["5", "6"] },
    { "id": 5, "tasks": ["7"] },
    { "id": 6, "tasks": ["8"] }
  ]
}
```
