# Requirements Document

## Introduction

Three targeted bug-fixes for `collector/collector.py`. All changes must keep the
existing test suite (`py -m unittest discover -s collector`) green, and each fix
ships with a new unit test.

## Glossary

- **Collector**: The Python module at `collector/collector.py`.
- **run_serve**: The function in Collector that starts the HTTP server.
- **run_test**: The function in Collector that runs structured measurement rounds.
- **_StrictServer**: A `ThreadingHTTPServer` subclass with `allow_reuse_address = False`.
- **readings.json**: The JSON file that stores per-object measurement records.
- **Port-haunted message**: The string `"[ghost] port {port} is haunted — try another"` printed by `run_serve` on bind failure.
- **Cancelled message**: The string `"[ghost] run cancelled"` printed by `main()` on `KeyboardInterrupt`.

## Requirements

### Requirement 1: Port-in-use check on Windows

**User Story:** As a user on Windows, I want the collector to detect a busy port
and exit cleanly, so that I see a clear error message instead of silently sharing
a port with another process.

#### Acceptance Criteria

1. THE Collector SHALL define `_StrictServer` as a subclass of
   `http.server.ThreadingHTTPServer` with `allow_reuse_address = False`.
2. WHEN `run_serve` creates its HTTP server, THE Collector SHALL instantiate
   `_StrictServer` instead of `http.server.ThreadingHTTPServer`.
3. WHEN `socket.socket.bind()` raises `OSError`, THE Collector SHALL print the
   Port-haunted message and call `sys.exit(1)`.
4. WHEN a unit test patches `socket.socket` so that `bind()` raises `OSError`,
   THE test suite SHALL assert that `sys.exit(1)` is raised and the Port-haunted
   message is printed.

### Requirement 2: Suppress KeyboardInterrupt traceback in test sub-command

**User Story:** As a user who presses Ctrl+C during a measurement run, I want to
see a short cancellation message instead of a Python traceback, so that the
terminal stays readable.

#### Acceptance Criteria

1. WHEN `KeyboardInterrupt` is raised during the `test` sub-command dispatch in
   `main()`, THE Collector SHALL catch it and print the Cancelled message.
2. IF a `KeyboardInterrupt` is raised during `run_test`, THEN THE Collector
   SHALL NOT propagate the exception beyond `main()`.
3. WHEN a unit test patches `run_test` to raise `KeyboardInterrupt` and invokes
   `main()`, THE test suite SHALL assert the Cancelled message appears in stdout
   and no `SystemExit` with a non-zero code is raised.

### Requirement 3: Stale readings cleared before a re-run

**User Story:** As a user who re-runs the `test` sub-command for the same object,
I want the previous readings for that object removed before the new run starts,
so that `readings.json` and `results.json` remain consistent.

#### Acceptance Criteria

1. WHEN `run_test` is called for an object `obj`, THE Collector SHALL load
   `readings_path`, remove every record where `record["object"] == obj`, and
   write the filtered list back before beginning the measurement loop.
2. IF `readings_path` does not exist, THEN THE Collector SHALL create it as an
   empty JSON array before the measurement loop begins.
3. WHEN a unit test writes stale records for `"wok"` and unrelated records for
   `"shelf"` to `readings.json`, then calls `run_test` for `"wok"`, THE test
   suite SHALL assert that `readings.json` contains exactly the records written
   during the new `run_test` call for `"wok"` plus the untouched `"shelf"` records.
