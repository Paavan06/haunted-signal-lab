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
import time
import datetime
from datetime import timezone
import argparse
import http.server
import mimetypes
from dataclasses import dataclass
from typing import Optional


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
    }

    # Upsert: replace existing entry for obj, or append if not found.
    for i, entry in enumerate(results):
        if entry["object"] == obj:
            results[i] = new_entry
            break
    else:
        results.append(new_entry)

    # Global gain_db recompute: locate baseline avg_rssi.
    baseline_rssi: Optional[float] = None
    if baseline_obj:
        for entry in results:
            if entry["object"] == baseline_obj:
                baseline_rssi = entry["avg_rssi"]
                break

    # Apply gain_db to every entry.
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
