# Design Document

## Overview

Three surgical fixes to `collector/collector.py`, each accompanied by a new unit
test in `collector/test_collector.py`. No new dependencies are introduced; the
existing `unittest` / `unittest.mock` infrastructure is used throughout.

---

## Fix 1 — `_StrictServer` for reliable port-in-use detection on Windows

### Problem

`http.server.ThreadingHTTPServer` inherits `allow_reuse_address = True` from
`socketserver.TCPServer`. On Windows, `SO_REUSEADDR` allows a second process to
bind the same port, so the `OSError` catch in `run_serve` never fires.

### Solution

Define `_StrictServer` as a module-level class in `collector.py` that subclasses
`http.server.ThreadingHTTPServer` and overrides `allow_reuse_address = False`.
Replace the `http.server.ThreadingHTTPServer` instantiation in `run_serve` with
`_StrictServer`.

The existing `try/except OSError` block in `run_serve` already handles the bind
failure path; no other changes to `run_serve` are needed.

### Test approach

Patch `socket.socket` so that `bind()` raises `OSError`. Assert `SystemExit(1)`
is raised and the Port-haunted message appears in stdout.

---

## Fix 2 — Catch `KeyboardInterrupt` in `main()` for the `test` sub-command

### Problem

A `KeyboardInterrupt` raised inside `run_test` propagates through `main()` and
prints a full traceback.

### Solution

Wrap the `run_test(...)` call in `main()` with a `try/except KeyboardInterrupt`
that prints `"[ghost] run cancelled"`.

### Test approach

Patch `run_test` to raise `KeyboardInterrupt`, set `sys.argv` to a valid `test`
invocation, capture stdout, and call `main()`. Assert the Cancelled message
appears and no `SystemExit` with a non-zero code is raised.

---

## Fix 3 — Clear stale readings before a re-run

### Problem

Re-running `run_test` for the same object appends new readings on top of old
ones. `results.json` is recomputed from only the new readings, making the two
files inconsistent.

### Solution

At the start of `run_test`, before the measurement loop:

1. If `readings_path` does not exist, write `[]` to it.
2. Load the file as JSON (treat parse errors as `[]`).
3. Filter out records where `record.get("object") == obj`.
4. Write the filtered list back.

### Test approach

Pre-populate `readings.json` with two stale records for `"wok"` and one for
`"shelf"`. Call `run_test` for `"wok"` with mocked `run_netsh`/`parse_adapter_block`.
Assert `readings.json` contains only the new `"wok"` record(s) plus the untouched
`"shelf"` record.

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid
executions of a system — essentially, a formal statement about what the system
should do.*

### Property 1: Stale-record purge preserves unrelated objects

For any `readings.json` containing records for multiple objects, calling
`run_test` for object X must leave all records for objects other than X unchanged
while removing all pre-existing records for X.

**Validates: Requirements 3.1**

### Property 2: Missing file is created before measurement loop

For any call to `run_test` where `readings_path` does not exist, the file must
exist and contain a valid JSON array before the first measurement interval runs.

**Validates: Requirements 3.2**

---

## Architecture

The collector is a single-module Python CLI (`collector/collector.py`). All three
fixes are applied within that file; no new modules or packages are introduced.

```
collector/
  collector.py      ← modified (3 targeted changes)
  test_collector.py ← modified (3 new test classes appended)
```

---

## Components and Interfaces

### `_StrictServer` (new class in `collector.py`)

```python
class _StrictServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = False
```

Used only inside `run_serve`. Replaces the bare `http.server.ThreadingHTTPServer`
instantiation so that `SO_REUSEADDR` is off on Windows.

### `run_serve` (modified)

Change: `http.server.ThreadingHTTPServer(...)` → `_StrictServer(...)`.

### `run_test` (modified)

Change: prepend stale-record purge block before the measurement loop.

### `main` (modified)

Change: wrap `run_test(...)` call in `try/except KeyboardInterrupt`.

---

## Data Models

No new data models. The existing `readings.json` schema (a JSON array of objects
with at minimum an `"object"` key) is unchanged.

---

## Error Handling

| Failure | Location | Behaviour |
|---|---|---|
| `OSError` on `bind()` | `run_serve` | Print Port-haunted message; `sys.exit(1)` |
| `KeyboardInterrupt` during `run_test` | `main` | Print Cancelled message; return normally |
| Missing `readings_path` | `run_test` (start) | Create file with `[]` |
| Corrupt JSON in `readings_path` | `run_test` (start) | Treat as `[]`, overwrite |

---

## Testing Strategy

Each fix ships one new `unittest.TestCase` class appended to
`collector/test_collector.py`:

- **`TestRunServePortInUse`** — patches `socket.socket.bind` to raise `OSError`,
  asserts `SystemExit(1)` and Port-haunted message.
- **`TestMainKeyboardInterrupt`** — patches `run_test` to raise `KeyboardInterrupt`,
  asserts Cancelled message and no non-zero `SystemExit`.
- **`TestRunTestStaleReadingsCleared`** — pre-populates `readings.json`, runs
  `run_test` with mocked netsh, asserts stale records removed and unrelated
  records preserved.
