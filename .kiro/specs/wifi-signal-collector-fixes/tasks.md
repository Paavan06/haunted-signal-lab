# Implementation Plan: WiFi Signal Collector Fixes

## Overview

Three targeted fixes to `collector/collector.py` with accompanying unit tests
in `collector/test_collector.py`. All changes must keep
`py -m unittest discover -s collector` passing.

## Tasks

- [ ] 1. Fix 1 — Add `_StrictServer` and use it in `run_serve`
  - Define `_StrictServer(http.server.ThreadingHTTPServer)` with
    `allow_reuse_address = False` at module level in `collector.py`
  - Replace the `http.server.ThreadingHTTPServer(...)` call inside `run_serve`
    with `_StrictServer(...)`
  - _Requirements: 1.1, 1.2_

  - [ ]* 1.1 Write unit test `TestRunServePortInUse`
    - Patch `socket.socket` so `bind()` raises `OSError`
    - Call `run_serve("Wi-Fi", 8765, "/tmp/dash")`
    - Assert `SystemExit(1)` is raised
    - Assert stdout contains `"haunted"`
    - _Requirements: 1.3, 1.4_

- [ ] 2. Fix 2 — Catch `KeyboardInterrupt` in `main()` for the `test` sub-command
  - Wrap the `run_test(...)` call in `main()` with
    `try / except KeyboardInterrupt: print("[ghost] run cancelled")`
  - _Requirements: 2.1, 2.2_

  - [ ]* 2.1 Write unit test `TestMainKeyboardInterrupt`
    - Patch `collector.collector.run_test` to raise `KeyboardInterrupt`
    - Set `sys.argv` to a valid `test` invocation
    - Capture stdout and call `main()`
    - Assert stdout contains `"[ghost] run cancelled"`
    - Assert no `SystemExit` with code ≠ 0 is raised
    - _Requirements: 2.3_

- [ ] 3. Fix 3 — Clear stale readings at the start of `run_test`
  - At the top of `run_test`, before the measurement loop:
    1. If `readings_path` does not exist, write `[]` to it
    2. Load the JSON array (use `[]` on `JSONDecodeError` or `OSError`)
    3. Filter out records where `record.get("object") == obj`
    4. Write the filtered list back to `readings_path`
  - _Requirements: 3.1, 3.2_

  - [ ]* 3.1 Write unit test `TestRunTestStaleReadingsCleared`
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
    { "id": 3, "tasks": ["4"] }
  ]
}
```
