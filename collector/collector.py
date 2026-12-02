"""
collector.py â€” WiFi signal strength collector for Haunted Signal Lab.

Single-file Python 3.11 CLI tool (standard library only) that runs on Windows 11.
Polls `netsh wlan show interfaces` every 2 seconds to measure WiFi signal strength,
writes structured JSON data files consumed by the dashboard, and optionally serves
those files over HTTP with a live-reading API endpoint.

Sub-commands:
    test  â€” structured measurement runs with per-repeat summaries
    serve â€” local HTTP server with live API

Never captures, stores, or displays MAC address, BSSID, or SSID.
"""

import subprocess
import json
import os
import sys
import time
import datetime
from datetime import timezone
import argparse
import http.server
import mimetypes
import urllib.parse
from pathlib import Path
from dataclasses import dataclass
from typing import Optional


class _StrictServer(http.server.ThreadingHTTPServer):
    """ThreadingHTTPServer with SO_REUSEADDR disabled for correct port-busy detection on Windows."""
    allow_reuse_address = False


@dataclass
class Reading:
    timestamp: str    # ISO-8601 UTC, e.g. "2024-10-31T22:00:00Z"
    rssi: int         # dBm, range âˆ’100 to 0 inclusive
    signal: int       # 0â€“100 %
    band: str         # e.g. "5 GHz"
    channel: int
    rx_rate: float    # Mbps
    tx_rate: float    # Mbps


def run_netsh() -> str:
    """
    Run `netsh wlan show interfaces` and return stdout as a string.
    Raises RuntimeError if the command fails (non-zero exit code).
    """
    try:
        result = subprocess.run(
            ["netsh", "wlan", "show", "interfaces"],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
    except UnicodeDecodeError:
        result = subprocess.run(
            ["netsh", "wlan", "show", "interfaces"],
            capture_output=True,
            text=True,
            encoding="cp1252",
        )
    if result.returncode != 0:
        raise RuntimeError(result.stderr)
    return result.stdout

# ---------------------------------------------------------------------------
# Explicit allowlist: only these keys are read and stored from netsh output.
# All other keys â€” including Privacy_Keys â€” are silently skipped.
# ---------------------------------------------------------------------------
_ALLOWED_KEYS = {
    "rssi",
    "signal",
    "band",
    "channel",
    "receive rate (mbps)",
    "transmit rate (mbps)",
    "state",
    "name",
}

# Privacy_Keys: never read, stored, or returned.
# Listed here only for documentation; the allowlist above enforces exclusion.
_PRIVACY_KEYS = {
    "physical address",
    "ap bssid",
    "ssid",
    "profile",
    "guid",
    "description",
}


def parse_adapter_block(text: str, adapter: str) -> Optional[Reading]:
    """
    Find the block for `adapter` in netsh output and return a Reading.

    Returns None if:
    - the adapter is not found
    - its State is not 'connected'
    - any required field is missing or malformed
    - rssi is outside âˆ’100..0 or signal is outside 0..100

    Uses an explicit allowlist of permitted keys; all other keys (including
    all Privacy_Keys) are ignored without being read or stored.
    Never raises an exception.
    """
    lines = text.splitlines()

    # Split into per-adapter blocks; each block begins at a "Name" line.
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("Name") and ":" in stripped:
            if current:
                blocks.append(current)
            current = [line]
        else:
            current.append(line)
    if current:
        blocks.append(current)

    # Find the block whose Name value matches `adapter` (case-insensitive).
    target_block: Optional[dict] = None
    for block in blocks:
        kv: dict[str, str] = {}
        for line in block:
            if ":" in line:
                label, _, value = line.partition(":")
                key = label.strip().lower()
                if key in _ALLOWED_KEYS:
                    kv[key] = value.strip()
                # All other keys â€” including every Privacy_Key â€” are skipped here.
        if kv.get("name", "").lower() == adapter.strip().lower():
            target_block = kv
            break

    if target_block is None:
        return None  # adapter not found

    if target_block.get("state", "").strip().lower() != "connected":
        return None  # adapter exists but is not connected

    # Parse required fields; return None on any missing or malformed value.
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

    # Validate ranges.
    if not (-100 <= rssi <= 0):
        return None
    if not (0 <= signal <= 100):
        return None

    return Reading(
        timestamp=datetime.datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        rssi=rssi,
        signal=signal,
        band=band,
        channel=channel,
        rx_rate=rx_rate,
        tx_rate=tx_rate,
    )


def append_reading(path: str, obj: str, repeat: int, reading: Reading) -> None:
    """
    Append one record to the JSON array at `path`.

    Creates the file (and any missing parent directories) if absent.
    Treats FileNotFoundError and JSONDecodeError â€” and any non-array
    top-level value â€” as an empty list.

    Record schema: {object, repeat, timestamp, rssi, signal, band, channel}.
    MAC, BSSID, and SSID are never written.

    Silently skips writing and prints a warning if validation fails:
      - rssi not in âˆ’100..0
      - signal not in 0..100
      - channel not > 0
    """
    # Validate before touching the file.
    if not (-100 <= reading.rssi <= 0):
        print(
            f"[warning] append_reading: rssi {reading.rssi} is out of range "
            f"(must be âˆ’100..0); record not written."
        )
        return
    if not (0 <= reading.signal <= 100):
        print(
            f"[warning] append_reading: signal {reading.signal} is out of range "
            f"(must be 0..100); record not written."
        )
        return
    if not (reading.channel > 0):
        print(
            f"[warning] append_reading: channel {reading.channel} is invalid "
            f"(must be > 0); record not written."
        )
        return

    # Load existing array, treating missing/corrupt/non-array file as empty.
    try:
        with open(path) as f:
            data = json.load(f)
        if not isinstance(data, list):
            data = []
    except (FileNotFoundError, json.JSONDecodeError):
        data = []

    # Build the record â€” only the allowed fields, no MAC/BSSID/SSID.
    record = {
        "object": obj,
        "repeat": repeat,
        "timestamp": reading.timestamp,
        "rssi": reading.rssi,
        "signal": reading.signal,
        "band": reading.band,
        "channel": reading.channel,
    }

    data.append(record)

    # Ensure the directory exists, then write back.
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2)




def update_results(
    path: str,
    obj: str,
    readings: list[Reading],
    baseline_obj: Optional[str],
    dropouts: int,
) -> None:
    """
    Upsert one summary entry in results.json for `obj`.

    Computes avg_rssi, min_rssi, max_rssi, avg_signal, samples, dropouts from
    `readings`. After upserting, recomputes gain_db for ALL entries relative to
    baseline_obj. Sets baseline entry's own gain_db = 0.0; sets gain_db = null
    if baseline is absent or baseline_obj is falsy.

    Preconditions: readings is non-empty; path ends in .json; dropouts >= 0
    """
    # Load existing results array; treat missing/corrupt file as empty list.
    try:
        with open(path) as f:
            results: list[dict] = json.load(f)
        if not isinstance(results, list):
            results = []
    except (FileNotFoundError, json.JSONDecodeError):
        results = []

    # Compute stats for this object from all readings passed in.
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
        "gain_db": None,  # filled in by global recompute below
        "dropouts": dropouts,
        "baseline": baseline_obj or "baseline",
    }

    # Upsert: replace existing entry for obj, or append if not found.
    for i, entry in enumerate(results):
        if entry["object"] == obj:
            results[i] = new_entry
            break
    else:
        results.append(new_entry)

    # After upsert, recompute gain_db for every entry individually.
    # Build a lookup: object name -> avg_rssi
    rssi_by_obj = {e["object"]: e["avg_rssi"] for e in results}

    for entry in results:
        b = entry.get("baseline", "baseline")
        if b and b in rssi_by_obj:
            baseline_rssi = rssi_by_obj[b]
            if entry["object"] == b:
                entry["gain_db"] = 0.0
            else:
                entry["gain_db"] = round(entry["avg_rssi"] - baseline_rssi, 2)
        else:
            entry["gain_db"] = None

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(results, f, indent=2)


def run_rebaseline(path: str, obj: str, new_baseline: str) -> None:
    """
    Change the baseline for `obj` in results.json and recompute gain_db
    for all entries. Never touches readings.json or any avg_rssi.
    """
    try:
        with open(path) as f:
            results: list[dict] = json.load(f)
        if not isinstance(results, list):
            raise ValueError("not a list")
    except (FileNotFoundError, json.JSONDecodeError, ValueError) as exc:
        print(f"[ghost] cannot read results: {exc}")
        sys.exit(1)

    obj_entry = next((e for e in results if e["object"] == obj), None)
    if obj_entry is None:
        print(f"[ghost] object '{obj}' not found in results")
        sys.exit(1)

    baseline_entry = next((e for e in results if e["object"] == new_baseline), None)
    if baseline_entry is None:
        print(f"[ghost] baseline '{new_baseline}' not found in results")
        sys.exit(1)

    obj_entry["baseline"] = new_baseline

    # Recompute gain_db for all entries using their own "baseline" field.
    rssi_by_obj = {e["object"]: e["avg_rssi"] for e in results}
    for entry in results:
        b = entry.get("baseline", "baseline")
        if b and b in rssi_by_obj:
            baseline_rssi = rssi_by_obj[b]
            if entry["object"] == b:
                entry["gain_db"] = 0.0
            else:
                entry["gain_db"] = round(entry["avg_rssi"] - baseline_rssi, 2)
        else:
            entry["gain_db"] = None

    with open(path, "w") as f:
        json.dump(results, f, indent=2)

    print(f"[rebaseline] {obj} -> {new_baseline}")


def countdown(seconds: int, label: str) -> None:
    """
    Count down from `seconds` to 1, printing an in-place progress line.
    Prints a final newline when done.
    """
    for remaining in range(seconds, 0, -1):
        print(f"\r{label} {remaining:3d}s remaining...", end="", flush=True)
        time.sleep(1)
    print()


def run_test(
    adapter: str,
    obj: str,
    seconds: int,
    repeat: int,
    baseline: str,
    readings_path: str,
    results_path: str,
) -> None:
    """
    Run `repeat` measurement rounds of `seconds` each for `adapter`.

    - Waits 15 s (with in-place countdown) before every round except the first.
    - Polls every 2 s; increments dropout_count on RuntimeError or None reading.
    - Prints each live Reading and per-round avg/min/max rssi summary.
    - Calls append_reading for every successful reading.
    - Calls update_results (with ALL readings collected so far and cumulative
      dropout_count) after each round that has at least one valid reading.
    - Prints "[ghost] signal lost" and continues if a round has zero readings.
    - If the entire run has zero valid readings, prints "[ghost] signal lost"
      and returns without calling update_results.
    """
    all_readings: list[Reading] = []
    dropout_count: int = 0

    # --- Clear stale readings for this object --------------------------------
    os.makedirs(os.path.dirname(readings_path), exist_ok=True)
    if not os.path.exists(readings_path):
        with open(readings_path, "w", encoding="utf-8") as _fh:
            json.dump([], _fh)

    try:
        with open(readings_path, encoding="utf-8") as _fh:
            _existing: list = json.load(_fh)
        if not isinstance(_existing, list):
            _existing = []
    except (json.JSONDecodeError, OSError):
        _existing = []

    _filtered = [r for r in _existing if r.get("object") != obj]
    with open(readings_path, "w", encoding="utf-8") as _fh:
        json.dump(_filtered, _fh, indent=2)
    # -------------------------------------------------------------------------

    for rep in range(1, repeat + 1):
        # 15-second countdown before every repeat after the first.
        if rep > 1:
            countdown(15, "Next repeat in")

        repeat_readings: list[Reading] = []
        interval_start = time.monotonic()
        intervals = max(1, int(seconds / 2))

        for _ in range(intervals):
            # Align each poll to its scheduled 2-second slot.
            elapsed = time.monotonic() - interval_start
            sleep_duration = max(0.0, 2.0 - elapsed)
            time.sleep(sleep_duration)
            interval_start = time.monotonic()

            # --- netsh call --------------------------------------------------
            try:
                text = run_netsh()
            except RuntimeError as exc:
                print(f"[warning] netsh failed: {exc} — skipping interval")
                dropout_count += 1
                continue

            # --- parse -------------------------------------------------------
            reading = parse_adapter_block(text, adapter)
            if reading is None:
                print(
                    f"[ghost] adapter '{adapter}' not found or not connected — skipping"
                )
                dropout_count += 1
                continue

            # --- successful reading ------------------------------------------
            print(
                f"  ts={reading.timestamp}  rssi={reading.rssi} dBm"
                f"  signal={reading.signal}%  band={reading.band}"
                f"  ch={reading.channel}"
                f"  rx={reading.rx_rate} Mbps  tx={reading.tx_rate} Mbps"
            )
            append_reading(readings_path, obj, rep, reading)
            repeat_readings.append(reading)
            all_readings.append(reading)

        # --- per-repeat summary ----------------------------------------------
        if not repeat_readings:
            print(f"[ghost] signal lost")
            continue

        rssi_vals = [r.rssi for r in repeat_readings]
        avg_r = round(sum(rssi_vals) / len(rssi_vals), 2)
        print(
            f"  [repeat {rep}] avg_rssi={avg_r} dBm  "
            f"min={min(rssi_vals)}  max={max(rssi_vals)}"
        )
        update_results(results_path, obj, all_readings, baseline, dropout_count)

    # --- end of run ----------------------------------------------------------
    if not all_readings:
        print("[ghost] signal lost")


def run_serve(adapter: str, port: int, dashboard_dir: str) -> None:
    """
    Start a ThreadingHTTPServer on `port` bound to 127.0.0.1.
    Serves files from `dashboard_dir`.

    GET /         → serve dashboard/index.html
    GET /api/live → run_netsh → parse → JSON (Cache-Control: no-store);
                    {"error": "..."} with HTTP 200 + Cache-Control: no-store if None
    All other GET → static file from dashboard_dir with path-traversal check;
                    403 if outside dashboard_dir, 404 if file absent

    Binds to 127.0.0.1 only.  Catches OSError on bind and exits with code 1.
    Never returns MAC, BSSID, SSID, or any Privacy_Key-derived value.
    """
    dashboard_real = os.path.realpath(dashboard_dir)

    class _Handler(http.server.BaseHTTPRequestHandler):

        def log_message(self, fmt: str, *args) -> None:  # type: ignore[override]
            # Suppress the default per-request console noise; keep it quiet.
            pass

        def _send_json(self, payload: dict) -> None:
            body = json.dumps(payload, indent=2).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # type: ignore[override]
            # Strip query string before routing.
            path = urllib.parse.urlparse(self.path).path

            # --- /api/live ---------------------------------------------------
            if path == "/api/live":
                try:
                    text = run_netsh()
                    reading = parse_adapter_block(text, adapter)
                except RuntimeError as exc:
                    self._send_json({"error": str(exc)})
                    return

                if reading is None:
                    self._send_json(
                        {"error": f"adapter '{adapter}' not found or not connected"}
                    )
                    return

                # Build response from Reading — explicitly exclude Privacy_Keys.
                self._send_json(
                    {
                        "timestamp": reading.timestamp,
                        "rssi": reading.rssi,
                        "signal": reading.signal,
                        "band": reading.band,
                        "channel": reading.channel,
                        "rx_rate": reading.rx_rate,
                        "tx_rate": reading.tx_rate,
                    }
                )
                return

            # --- "/" → index.html --------------------------------------------
            if path == "/":
                path = "/index.html"

            # --- Static files ------------------------------------------------
            # Remove leading slash and join with the dashboard directory.
            rel = path.lstrip("/")
            candidate = os.path.realpath(os.path.join(dashboard_real, rel))

            # Path-traversal check: resolved path must be inside dashboard_dir.
            if not candidate.startswith(dashboard_real + os.sep) and candidate != dashboard_real:
                self.send_response(403)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            if not os.path.isfile(candidate):
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            content_type, _ = mimetypes.guess_type(candidate)
            if not content_type:
                content_type = "application/octet-stream"

            with open(candidate, "rb") as fh:
                body = fh.read()

            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    try:
        server = _StrictServer(("127.0.0.1", port), _Handler)
    except OSError:
        print(f"[ghost] port {port} is haunted — try another")
        sys.exit(1)

    print(f"[haunted-signal-lab] serving on http://127.0.0.1:{port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[haunted-signal-lab] server stopped.")
        server.server_close()


def main() -> None:
    """
    CLI entry-point for the Haunted Signal Lab collector.

    Sub-commands
    ------------
    test   – structured measurement run (see run_test)
    serve  – local HTTP server with live API (see run_serve)
    """
    _DATA_DIR = Path(__file__).parent.parent / "dashboard" / "data"
    readings_path = str(_DATA_DIR / "readings.json")
    results_path = str(_DATA_DIR / "results.json")

    parser = argparse.ArgumentParser(
        prog="collector",
        description="Haunted Signal Lab – WiFi signal strength collector",
    )
    parser.add_argument(
        "--adapter",
        default="Wi-Fi 3",
        help="Name of the WiFi adapter as reported by netsh (default: 'Wi-Fi 3')",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # ------------------------------------------------------------------
    # test sub-command
    # ------------------------------------------------------------------
    test_parser = subparsers.add_parser(
        "test",
        help="Run structured measurement rounds and write readings/results JSON",
    )
    test_parser.add_argument(
        "--object",
        dest="object",
        required=True,
        help="Label for the object under test (e.g. 'baseline', 'foil-1')",
    )
    test_parser.add_argument(
        "--seconds",
        type=int,
        default=30,
        help="Duration of each measurement round in seconds (default: 30, min: 1)",
    )
    test_parser.add_argument(
        "--repeat",
        type=int,
        default=1,
        help="Number of measurement rounds to run (default: 1, min: 1)",
    )
    test_parser.add_argument(
        "--baseline",
        default="baseline",
        help="Object label to use as the dB gain baseline (default: 'baseline')",
    )

    # ------------------------------------------------------------------
    # serve sub-command
    # ------------------------------------------------------------------
    serve_parser = subparsers.add_parser(
        "serve",
        help="Start a local HTTP server that serves the dashboard and a live API",
    )
    serve_parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="TCP port to listen on (default: 8765, range: 1–65535)",
    )

    # ------------------------------------------------------------------
    # rebaseline sub-command
    # ------------------------------------------------------------------
    rebaseline_parser = subparsers.add_parser(
        "rebaseline",
        help="Change the baseline for an object and recompute gain_db",
    )
    rebaseline_parser.add_argument("--object", dest="object", required=True,
        help="Object whose baseline to change")
    rebaseline_parser.add_argument("--baseline", required=True,
        help="New baseline object name")

    args = parser.parse_args()

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------
    if args.command == "test":
        if args.seconds < 1:
            parser.error("--seconds must be >= 1")
            sys.exit(2)
        if args.repeat < 1:
            parser.error("--repeat must be >= 1")
            sys.exit(2)

        try:
            run_test(
                adapter=args.adapter,
                obj=args.object,
                seconds=args.seconds,
                repeat=args.repeat,
                baseline=args.baseline,
                readings_path=readings_path,
                results_path=results_path,
            )
        except KeyboardInterrupt:
            print("[ghost] run cancelled")

    elif args.command == "serve":
        if not (1 <= args.port <= 65535):
            parser.error("--port must be between 1 and 65535")
            sys.exit(2)

        dashboard_dir = str(Path(__file__).parent.parent / "dashboard")
        run_serve(
            adapter=args.adapter,
            port=args.port,
            dashboard_dir=dashboard_dir,
        )

    elif args.command == "rebaseline":
        run_rebaseline(
            path=results_path,
            obj=args.object,
            new_baseline=args.baseline,
        )


if __name__ == "__main__":
    main()
