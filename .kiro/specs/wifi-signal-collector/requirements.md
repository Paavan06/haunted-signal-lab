# Requirements Document

## Introduction

The WiFi Signal Collector is a single-file Python 3.11+ CLI tool (`collector/collector.py`) that runs on Windows 11 using the standard library only. It is designed to run under Python 3.14 without triggering deprecation warnings. It polls `netsh wlan show interfaces` every 2 seconds to measure WiFi signal strength for a chosen adapter, writes structured JSON data files consumed by the Haunted Signal Lab dashboard, and optionally serves those files over HTTP with a live-reading API endpoint. The tool is part of the Halloween-themed Haunted Signal Lab hackathon project and must never capture, store, or display MAC address, BSSID, SSID, or other network-identity fields. All UTC timestamps are produced using `datetime.now(timezone.utc)`.

---

## Glossary

- **Collector**: The `collector/collector.py` CLI tool described in this document.
- **Adapter**: A named Windows WiFi adapter (default `"Wi-Fi 3"`) identified by its `Name` field in `netsh` output.
- **Reading**: A single measurement snapshot from one `netsh` invocation containing `rssi`, `signal`, `band`, `channel`, `rx_rate`, `tx_rate`, and a UTC timestamp.
- **Netsh_Runner**: The subsystem that executes `netsh wlan show interfaces` via `subprocess` and returns raw stdout.
- **Parser**: The `parse_adapter_block()` function that extracts a `Reading` from raw `netsh` output.
- **JSON_Writer**: The subsystem (`append_reading` / `update_results`) that persists readings and summaries to `dashboard/data/`.
- **Test_Runner**: The `run_test()` function that orchestrates measurement repeats for the `test` sub-command.
- **Serve_Runner**: The `run_serve()` function that provides the local HTTP server for the `serve` sub-command.
- **readings.json**: Append-only JSON array in `dashboard/data/` storing one flat record per captured Reading.
- **results.json**: JSON array in `dashboard/data/` storing one summary entry per tested object.
- **Baseline**: The object designated as the control measurement; `gain_db` for all other objects is computed relative to its `avg_rssi`.
- **gain_db**: The difference in `avg_rssi` (dBm) between a tested object and the baseline object. The baseline object itself has `gain_db = 0.0`.
- **Dropout**: A polling interval in which `parse_adapter_block` returned `None` or `run_netsh` raised a `RuntimeError`.
- **Data_Dir**: The `dashboard/data/` directory, resolved as the sibling of the `collector/` folder (i.e., `<repo root>/dashboard/data/`).
- **Privacy_Keys**: The set of `netsh` output field labels whose values the Collector must never read or store: `"Physical address"`, `"AP BSSID"`, `"SSID"`, `"Profile"`, `"GUID"`, `"Description"`.

---

## Requirements

### Requirement 1: Adapter Selection

**User Story:** As a researcher, I want to specify which WiFi adapter to measure, so that I can run the collector on machines with multiple adapters.

#### Acceptance Criteria

1. THE Collector SHALL accept a global `--adapter` argument that specifies the adapter name to monitor.
2. IF no `--adapter` argument is provided, THEN THE Collector SHALL use `"Wi-Fi 3"` as the default adapter name.
3. IF an adapter name is supplied, THEN THE Collector SHALL match it against the `Name` field in `netsh` output using a case-insensitive, whitespace-stripped comparison.
4. IF the specified adapter name matches no entry in `netsh` output, THEN THE Collector SHALL exit with a non-zero status code and display an error message indicating the unrecognized adapter name.

---

### Requirement 2: netsh Polling

**User Story:** As a researcher, I want signal strength sampled every 2 seconds, so that I get a consistent time series of measurements.

#### Acceptance Criteria

1. WHEN collecting readings, THE Netsh_Runner SHALL invoke `netsh wlan show interfaces` via `subprocess.run` with `capture_output=True` and `text=True`.
2. WHEN collecting readings, THE Collector SHALL start each poll exactly 2 seconds after the previous poll started, measured as wall-clock time, regardless of how long the `netsh` command takes to return.
3. IF the `netsh` command returns a non-zero exit code, THEN THE Netsh_Runner SHALL raise a `RuntimeError` containing the stderr text.
4. IF a `RuntimeError` is raised during a polling interval, THEN THE Collector SHALL print a warning message indicating the failed interval to stdout and skip that polling interval without terminating the run.
5. IF `parse_adapter_block` returns `None` during a polling interval, THEN THE Collector SHALL skip that interval without writing a reading and without terminating the run.

---

### Requirement 3: Block Parser

**User Story:** As a developer, I want a pure function that extracts adapter metrics from raw `netsh` output, so that the parsing logic is independently testable.

#### Acceptance Criteria

1. WHEN `parse_adapter_block` is called with text containing a connected block for the named adapter, THE Parser SHALL return a `Reading` dataclass where `rssi` and `signal` are integers, `rx_rate` and `tx_rate` are floats, `channel` is an integer, `band` is a string, and each value exactly matches the corresponding value parsed from that block.
2. WHEN `parse_adapter_block` is called with text that contains no block whose `Name` matches the requested adapter, THE Parser SHALL return `None`.
3. WHEN `parse_adapter_block` is called with text containing a matching adapter block whose `State` is not `"connected"`, THE Parser SHALL return `None`.
4. WHEN `parse_adapter_block` is called with text containing multiple adapter blocks, THE Parser SHALL return a `Reading` only for the block whose `Name` matches the requested adapter.
5. IF any required field (`Rssi`, `Signal`, `Band`, `Channel`, `Receive rate (Mbps)`, `Transmit rate (Mbps)`) is absent from the matched block or its value cannot be converted to the expected type (`int` for `Rssi`, `Signal`, `Channel`; `float` for `Receive rate (Mbps)`, `Transmit rate (Mbps)`; non-empty string for `Band`), THEN THE Parser SHALL return `None` without raising an exception.
6. WHEN returning a `Reading`, THE Parser SHALL set the `timestamp` field to the UTC time at the moment the function is called, produced by `datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")`.
7. THE Parser SHALL never read, store, or return values from any field whose label matches a Privacy_Key (`"Physical address"`, `"AP BSSID"`, `"SSID"`, `"Profile"`, `"GUID"`, `"Description"`).
8. THE Parser SHALL extract field values using only an explicit whitelist of permitted keys; all other keys in the `netsh` block SHALL be ignored without being stored.
9. THE Parser SHALL accept a parsed `rssi` value in the range −100 to 0 (inclusive) and a `signal` value in the range 0 to 100 (inclusive); values outside these ranges SHALL cause `parse_adapter_block` to return `None`.

---

### Requirement 4: readings.json Persistence

**User Story:** As a researcher, I want every measurement written to a JSON file, so that the dashboard can visualize the full time series.

#### Acceptance Criteria

1. WHEN a Reading is successfully captured, THE JSON_Writer SHALL append one record to `readings.json` containing `object`, `repeat`, `timestamp`, `rssi`, `signal`, `band`, and `channel`, where `repeat` is a 1-based integer index of the current measurement round.
2. WHEN `readings.json` does not exist, THE JSON_Writer SHALL create the file and write a JSON array containing the new record.
3. THE JSON_Writer SHALL never include `MAC`, `BSSID`, `SSID`, or any Privacy_Key-derived value in any record written to `readings.json`.
4. WHEN `readings.json` contains a `JSONDecodeError` on read, THE JSON_Writer SHALL discard the existing content, treat the file as an empty list, and write a new JSON array containing the pending record on the next append call.
5. WHEN the Data_Dir (`<repo root>/dashboard/data/`) does not exist, THE JSON_Writer SHALL create it before writing any file.
6. IF `readings.json` exists and its top-level value is not a JSON array, THEN THE JSON_Writer SHALL treat the file as an empty list and overwrite it with a JSON array containing the new record.
7. THE JSON_Writer SHALL resolve the path to `readings.json` as `<repo root>/dashboard/data/readings.json`, where `<repo root>` is the parent directory of the `collector/` folder containing `collector.py`.

---

### Requirement 5: results.json Persistence

**User Story:** As a researcher, I want per-object summary statistics in a JSON file, so that the dashboard can display and compare booster performance.

#### Acceptance Criteria

1. WHEN `update_results` is called for an object, THE JSON_Writer SHALL upsert one entry in `results.json` containing `object`, `band`, `samples`, `avg_rssi`, `min_rssi`, `max_rssi`, `avg_signal`, `gain_db`, and `dropouts`, where `avg_rssi` and `avg_signal` are each rounded to 2 decimal places.
2. WHEN an entry for the same object already exists in `results.json`, THE JSON_Writer SHALL replace that entry and leave all other entries unchanged.
3. WHEN a baseline object name is provided as a non-empty string and an entry for that object exists in `results.json`, THE JSON_Writer SHALL recompute `gain_db` for every entry in `results.json` as `round(entry_avg_rssi − baseline_avg_rssi, 2)`, and SHALL set the baseline entry's own `gain_db` to `0.0`.
4. IF no entry for the baseline object exists in `results.json`, THEN THE JSON_Writer SHALL set `gain_db` to `null` for all entries.
5. WHEN `results.json` contains a `JSONDecodeError` on read, THE JSON_Writer SHALL discard the existing content, treat the file as an empty list, and write a new JSON array containing the pending entry on the next update call.
6. IF `update_results` is called without a baseline object name, THEN THE JSON_Writer SHALL set `gain_db` to `null` for all entries.
7. THE JSON_Writer SHALL record the `dropouts` field as the count of polling intervals during the measurement session in which `parse_adapter_block` returned `None` or `run_netsh` raised a `RuntimeError`.
8. THE JSON_Writer SHALL resolve the path to `results.json` as `<repo root>/dashboard/data/results.json`, where `<repo root>` is the parent directory of the `collector/` folder containing `collector.py`.

---

### Requirement 6: test Sub-command

**User Story:** As a researcher, I want to run a structured measurement session with multiple repeats, so that I can compare objects with enough statistical samples.

#### Acceptance Criteria

1. WHEN the `test` sub-command is invoked, THE Test_Runner SHALL accept `--object` (string), `--seconds` (integer ≥ 1), `--repeat` (integer ≥ 1), and `--baseline` (string, default `"baseline"`) arguments.
2. IF `--seconds` or `--repeat` is less than 1 or is not an integer, THEN THE Test_Runner SHALL print an error message indicating the invalid argument and exit with code 2.
3. WHEN starting a repeat after the first, THE Test_Runner SHALL display an in-place countdown by printing the remaining seconds updated each second on the same line using a carriage return, for 15 seconds before beginning measurements.
4. WHEN collecting readings within a repeat, THE Test_Runner SHALL print each live Reading's `timestamp`, `rssi`, `signal`, `band`, `channel`, `rx_rate`, and `tx_rate` fields to stdout as it is captured.
5. WHEN a repeat completes with at least one valid reading, THE Test_Runner SHALL print the `avg_rssi` (rounded to 2 decimal places), `min_rssi`, and `max_rssi` for that repeat.
6. WHEN a Reading is successfully captured, THE Test_Runner SHALL call `append_reading` to persist it to `readings.json`.
7. WHEN a repeat completes, THE Test_Runner SHALL call `update_results` with all readings collected during the current invocation for the current object to update `results.json`.
8. WHEN `parse_adapter_block` returns `None` during a polling interval, THE Test_Runner SHALL print a message indicating the adapter was not found or not connected, skip that interval without writing a record, and continue the run.
9. IF a repeat captures zero valid readings, THEN THE Test_Runner SHALL print `"[ghost] signal lost"` and continue to the next repeat without crashing.
10. IF the entire run across all repeats captures zero valid readings, THEN THE Test_Runner SHALL print `"[ghost] signal lost"` and exit without calling `update_results` or writing to `results.json`.
11. WHEN a polling interval produces a Dropout, THE Test_Runner SHALL increment the dropout counter for the current run; this count SHALL be passed to `update_results` for inclusion in the `results.json` entry.

---

### Requirement 7: serve Sub-command

**User Story:** As a researcher, I want a local HTTP server that serves the dashboard and a live-reading API, so that I can view results in a browser during testing.

#### Acceptance Criteria

1. WHEN the `serve` sub-command is invoked, THE Serve_Runner SHALL accept a `--port` argument specifying the listening port as an integer in the range 1 to 65535 inclusive.
2. IF the `--port` value is outside the range 1 to 65535 or is not an integer, THEN THE Serve_Runner SHALL print an error message indicating the invalid port and exit with code 2.
3. WHEN a request for `/api/live` is received, THE Serve_Runner SHALL strip any query string from the request path before routing, invoke `netsh wlan show interfaces`, parse the result for the adapter specified by the global `--adapter` argument, and return the Reading as a JSON response with a `Cache-Control: no-store` header.
4. IF `parse_adapter_block` returns `None` for a `/api/live` request, THEN THE Serve_Runner SHALL return a JSON object containing an `"error"` key with a message indicating the adapter was not found or not connected, with HTTP status 200 and a `Cache-Control: no-store` header.
5. WHEN a request for `"/"` is received, THE Serve_Runner SHALL serve `dashboard/index.html` as the response.
6. WHEN a request for any path other than `/api/live` or `"/"` is received, THE Serve_Runner SHALL serve the corresponding static file from the `dashboard/` directory with a `Content-Type` header derived from the file's extension using MIME-type resolution.
7. THE Serve_Runner SHALL bind to `127.0.0.1` (localhost) only.
8. THE Serve_Runner SHALL validate that any static file path resolves to a location inside `dashboard/` before serving it.
9. THE Serve_Runner SHALL never include Privacy_Key-derived values (`"Physical address"`, `"AP BSSID"`, `"SSID"`, `"Profile"`, `"GUID"`, `"Description"`) in any HTTP response.
10. IF the requested port is already in use, THEN THE Serve_Runner SHALL print an error message indicating the port number and exit with code 1.
11. THE Serve_Runner SHALL use `ThreadingHTTPServer` (from `http.server`) rather than the single-threaded `HTTPServer`, so that concurrent requests do not block each other.

---

### Requirement 8: Parser — Pretty Printer and Round-Trip

**User Story:** As a developer, I want to verify that Reading objects can be serialized to JSON and deserialized back without data loss, so that the dashboard always receives accurate data.

#### Acceptance Criteria

1. THE JSON_Writer SHALL serialize `Reading` fields to JSON using only JSON-native types (`int`, `float`, `str`), producing a flat JSON object with keys `timestamp`, `rssi`, `signal`, `band`, `channel`, `rx_rate`, and `tx_rate`.
2. FOR ALL valid `Reading` objects, serializing to JSON and then deserializing SHALL produce an equivalent `Reading` with all field values preserved, where `int` and `str` fields are equal by value and `float` fields (`rx_rate`, `tx_rate`) are equal to within 0.001.
3. IF a `Reading` has a `rssi` value outside −100 to 0 dBm, a `signal` value outside 0 to 100, or a `channel` that is not a positive integer, THEN THE JSON_Writer SHALL silently skip writing that record and print a warning to stdout; it SHALL NOT raise an exception or crash the calling code.

---

### Requirement 9: Privacy Constraints

**User Story:** As a user, I want assurance that the tool never exposes network identity information, so that I can run it safely on any network.

#### Acceptance Criteria

1. THE Collector SHALL never write values derived from Privacy_Keys (`"Physical address"`, `"AP BSSID"`, `"SSID"`, `"Profile"`, `"GUID"`, `"Description"`) to any file, stdout, stderr, or HTTP response.
2. WHEN parsing `netsh` output, THE Parser SHALL use an explicit whitelist of permitted field labels and SHALL skip all other fields — including all Privacy_Keys — without reading or storing their values.
3. IF a `netsh` output block contains any Privacy_Key field, THEN THE Parser SHALL produce a `Reading` whose fields contain no value derived from those fields.
4. WHEN property tests verify privacy behaviour, THE tests SHALL inject sentinel values into blocks under the exact Privacy_Key labels (`"Physical address"`, `"AP BSSID"`, `"SSID"`, `"Profile"`, `"GUID"`, `"Description"`) and assert that none of those sentinel values appear in the returned `Reading` or in any file written by the JSON_Writer.
