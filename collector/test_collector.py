import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
from collector import (
    append_reading,
    parse_adapter_block,
    Reading,
    run_netsh,
    run_rebaseline,
    update_results,
)


class TestRunNetsh(unittest.TestCase):

    def _make_result(self, returncode: int, stdout: str = "", stderr: str = "") -> MagicMock:
        r = MagicMock()
        r.returncode = returncode
        r.stdout = stdout
        r.stderr = stderr
        return r

    def test_returns_stdout_on_success(self):
        expected = "some netsh output"
        with patch("subprocess.run", return_value=self._make_result(0, stdout=expected)):
            self.assertEqual(run_netsh(), expected)

    def test_raises_runtime_error_on_nonzero_exit(self):
        with patch("subprocess.run", return_value=self._make_result(1, stderr="service not running")):
            with self.assertRaises(RuntimeError) as ctx:
                run_netsh()
        self.assertIn("service not running", str(ctx.exception))

    def test_fallback_to_cp1252_on_unicode_decode_error(self):
        fallback_output = "netsh output via cp1252"

        def side_effect(*args, **kwargs):
            if kwargs.get("encoding") == "utf-8":
                raise UnicodeDecodeError("utf-8", b"", 0, 1, "invalid byte")
            return self._make_result(0, stdout=fallback_output)

        with patch("subprocess.run", side_effect=side_effect):
            self.assertEqual(run_netsh(), fallback_output)

    def test_raises_runtime_error_stderr_text_preserved(self):
        stderr_msg = "The wireless LAN interface is turned off."
        with patch("subprocess.run", return_value=self._make_result(2, stderr=stderr_msg)):
            with self.assertRaises(RuntimeError) as ctx:
                run_netsh()
        self.assertEqual(str(ctx.exception), stderr_msg)


def _make_privacy_block(privacy_key: str, sentinel: str) -> str:
    """
    Build a minimal netsh block for adapter 'Wi-Fi' in connected state,
    with one privacy-sensitive key injected alongside the required fields.
    Used exclusively by TestParseAdapterBlockPrivacy.
    """
    return (
        f"    Name                   : Wi-Fi\n"
        f"    {privacy_key}          : {sentinel}\n"
        f"    State                  : connected\n"
        f"    RSSI                   : -60\n"
        f"    Signal                 : 70%\n"
        f"    Band                   : 5 GHz\n"
        f"    Channel                : 36\n"
        f"    Receive rate (Mbps)    : 300\n"
        f"    Transmit rate (Mbps)   : 300\n"
    )


class TestParseAdapterBlockPrivacy(unittest.TestCase):
    """
    Property 7: parse_adapter_block never surfaces MAC/BSSID/SSID.

    For each Privacy_Key label, inject a distinctive sentinel value into an
    otherwise valid connected block and assert that the sentinel does not
    appear in any field of the returned Reading.

    Validates: Requirements 3.7, 9.1, 9.2
    """

    # Privacy_Key labels exactly as they appear in netsh output.
    PRIVACY_KEYS = [
        "Physical address",
        "AP BSSID",
        "SSID",
        "Profile",
        "GUID",
        "Description",
    ]

    SENTINELS = [
        "SENTINEL_VALUE_ALPHA",
        "00:11:22:33:44:55",
        "MySecretSSID",
        "sensitive-profile-name",
        "{12345678-ABCD-EF01-2345-678901234567}",
        "Intel(R) Wi-Fi 6 AX200 160MHz",
    ]

    def _reading_field_values(self, reading: Reading) -> list:
        """Return all field values from a Reading as strings."""
        return [
            str(reading.timestamp),
            str(reading.rssi),
            str(reading.signal),
            str(reading.band),
            str(reading.channel),
            str(reading.rx_rate),
            str(reading.tx_rate),
        ]

    def test_privacy_keys_not_surfaced_in_reading(self):
        for privacy_key in self.PRIVACY_KEYS:
            with self.subTest(privacy_key=privacy_key):
                for sentinel in self.SENTINELS:
                    with self.subTest(sentinel=sentinel):
                        block = _make_privacy_block(privacy_key, sentinel)
                        reading = parse_adapter_block(block, "Wi-Fi")

                        # The block is valid — a Reading must be returned.
                        self.assertIsNotNone(
                            reading,
                            msg=(
                                f"parse_adapter_block returned None for a valid connected block "
                                f"(privacy_key={privacy_key!r}, sentinel={sentinel!r})"
                            ),
                        )

                        # The sentinel must not appear in any field value.
                        for field_value in self._reading_field_values(reading):
                            self.assertNotIn(
                                sentinel,
                                field_value,
                                msg=(
                                    f"Sentinel {sentinel!r} (from privacy key {privacy_key!r}) "
                                    f"leaked into Reading field value {field_value!r}"
                                ),
                            )


def _make_adapter_block(adapter: str, state: str) -> str:
    """Build a minimal netsh-style block for the given adapter and State value."""
    return (
        f"    Name                   : {adapter}\n"
        f"    State                  : {state}\n"
        f"    RSSI                   : -55\n"
        f"    Signal                 : 70%\n"
        f"    Band                   : 5 GHz\n"
        f"    Channel                : 36\n"
        f"    Receive rate (Mbps)    : 300\n"
        f"    Transmit rate (Mbps)   : 300\n"
    )


class TestParseAdapterBlockDisconnected(unittest.TestCase):
    """Property 2: parse_adapter_block returns None for disconnected adapters.

    Validates: Requirements 3.3
    """

    NON_CONNECTED_STATES = [
        "disconnected",
        "Disconnected",
        "DISCONNECTED",
        "authenticating",
        "associating",
        "discovering",
        "not connected",
        "",
        "  ",
    ]

    def test_returns_none_for_non_connected_states(self):
        """For any State value other than 'connected', result must be None."""
        adapter = "Wi-Fi"
        for state in self.NON_CONNECTED_STATES:
            with self.subTest(state=repr(state)):
                block = _make_adapter_block(adapter, state)
                result = parse_adapter_block(block, adapter)
                self.assertIsNone(
                    result,
                    msg=f"Expected None for State={state!r}, got {result!r}",
                )


def _make_netsh_block(adapter_name: str, state: str = "connected") -> str:
    """Return a minimal netsh block for the given adapter name."""
    return (
        f"    Name                   : {adapter_name}\n"
        f"    State                  : {state}\n"
        f"    RSSI                   : -55\n"
        f"    Signal                 : 80%\n"
        f"    Band                   : 5 GHz\n"
        f"    Channel                : 36\n"
        f"    Receive  rate (Mbps)   : 433.3\n"
        f"    Transmit rate (Mbps)   : 433.3\n"
    )


class TestParseAdapterBlockAbsentAdapter(unittest.TestCase):
    """
    Property 1: parse_adapter_block returns None when the requested adapter
    is absent from the netsh output.

    Validates: Requirements 3.2
    """

    # Adapter names present in the synthetic output (the wrong ones).
    _PRESENT_NAMES = [
        "Wi-Fi",
        "Wi-Fi 2",
        "Ethernet",
        "Local Area Connection* 10",
        "wi-fi",          # lower-case variant — still a different logical name
        "Wireless Network Connection",
        "WLAN",
        "adapter-ñ",      # non-ASCII
        "",               # blank name line edge-case
    ]

    # Adapter names we ask for — none of which appear in the output.
    _REQUESTED_NAMES = [
        "Wi-Fi 3",
        "NoSuchAdapter",
        "ethernet",       # present as "Ethernet" but we request lower-case variant
                          # NOTE: matching IS case-insensitive, so this would match
                          # "Ethernet"; keep it out of _PRESENT_NAMES to stay disjoint
        "Ghost Adapter",
        "  Wi-Fi  ",      # extra whitespace around a name that isn't present
        "Wi\u2011Fi",     # non-breaking hyphen — visually similar but different char
        "adapter",
        "ADAPTER",
    ]

    def _build_output(self, present_names: list) -> str:
        """Concatenate netsh blocks for every name in `present_names`."""
        return "\n".join(_make_netsh_block(n) for n in present_names)

    def test_returns_none_for_absent_adapter_single_block(self):
        """Output contains exactly one adapter; requested name never matches it."""
        for requested in self._REQUESTED_NAMES:
            with self.subTest(requested=requested):
                # Build output with a single block whose name differs from requested.
                present = "Wi-Fi"
                # Skip if present and requested would actually match (case-insensitive).
                if present.strip().lower() == requested.strip().lower():
                    continue
                output = _make_netsh_block(present)
                result = parse_adapter_block(output, requested)
                self.assertIsNone(
                    result,
                    msg=f"Expected None for adapter={requested!r} not in output",
                )

    def test_returns_none_for_absent_adapter_multiple_blocks(self):
        """Output contains several adapters; none matches the requested name."""
        present_names = ["Wi-Fi", "Wi-Fi 2", "Ethernet"]
        output = self._build_output(present_names)

        absent_names = [
            "Wi-Fi 3",
            "NoSuchAdapter",
            "Ghost Adapter",
            "Wi\u2011Fi",
        ]
        for requested in absent_names:
            with self.subTest(requested=requested):
                result = parse_adapter_block(output, requested)
                self.assertIsNone(
                    result,
                    msg=f"Expected None for adapter={requested!r} absent from output",
                )

    def test_returns_none_for_empty_output(self):
        """Empty netsh output always produces None regardless of adapter name."""
        for requested in self._REQUESTED_NAMES:
            with self.subTest(requested=requested):
                result = parse_adapter_block("", requested)
                self.assertIsNone(result)

    def test_returns_none_for_all_present_name_variations_vs_different_request(self):
        """
        Sweep over every present-name / requested-name pair that are genuinely
        disjoint (case-insensitive), confirming None is returned for each.
        """
        for present in self._PRESENT_NAMES:
            for requested in self._REQUESTED_NAMES:
                # Only test pairs that are truly disjoint.
                if present.strip().lower() == requested.strip().lower():
                    continue
                with self.subTest(present=present, requested=requested):
                    output = _make_netsh_block(present)
                    result = parse_adapter_block(output, requested)
                    self.assertIsNone(
                        result,
                        msg=(
                            f"Expected None: output has {present!r}, "
                            f"requested {requested!r}"
                        ),
                    )


if __name__ == "__main__":
    unittest.main()


def _make_connected_block(
    adapter: str,
    rssi: int,
    signal: int,
    channel: int,
    rx_rate: float,
    tx_rate: float,
    band: str = "5 GHz",
) -> str:
    """Build a synthetic netsh adapter block for a connected adapter.

    Key spellings must match the _ALLOWED_KEYS set in collector.py
    (single-space "receive rate (mbps)" and "transmit rate (mbps)").
    """
    return (
        f"    Name                   : {adapter}\n"
        f"    State                  : connected\n"
        f"    Band                   : {band}\n"
        f"    Channel                : {channel}\n"
        f"    Receive rate (Mbps)    : {rx_rate}\n"
        f"    Transmit rate (Mbps)   : {tx_rate}\n"
        f"    Signal                 : {signal}%\n"
        f"    RSSI                   : {rssi}\n"
    )


class TestParseAdapterBlockProperty3(unittest.TestCase):
    """
    Property 3: Parser extracts correct fields from a connected adapter block.

    For a range of valid (rssi, signal, channel, rx_rate, tx_rate) combinations,
    parse_adapter_block must return a Reading whose fields exactly match the inputs.

    Validates: Requirements 3.1, 3.4, 3.5
    """

    # Discrete sample points that span the valid input space.
    RSSI_VALUES    = [-100, -80, -60, -40, -20, -1, 0]
    SIGNAL_VALUES  = [0, 10, 25, 50, 75, 90, 100]
    CHANNEL_VALUES = [1, 6, 11, 36, 100, 149, 165]
    RATE_PAIRS     = [
        (0.0, 0.0),
        (54.0, 54.0),
        (300.0, 150.0),
        (866.7, 866.7),
        (1200.0, 600.0),
    ]

    def test_rssi_field_matches_input(self):
        """Returned rssi equals the value embedded in the block."""
        adapter = "Wi-Fi"
        for rssi in self.RSSI_VALUES:
            with self.subTest(rssi=rssi):
                block = _make_connected_block(
                    adapter=adapter, rssi=rssi, signal=50,
                    channel=6, rx_rate=300.0, tx_rate=300.0,
                )
                reading = parse_adapter_block(block, adapter)
                self.assertIsNotNone(reading, f"Expected a Reading for rssi={rssi}")
                self.assertEqual(reading.rssi, rssi)

    def test_signal_field_matches_input(self):
        """Returned signal equals the value embedded in the block."""
        adapter = "Wi-Fi"
        for signal in self.SIGNAL_VALUES:
            with self.subTest(signal=signal):
                block = _make_connected_block(
                    adapter=adapter, rssi=-50, signal=signal,
                    channel=6, rx_rate=300.0, tx_rate=300.0,
                )
                reading = parse_adapter_block(block, adapter)
                self.assertIsNotNone(reading, f"Expected a Reading for signal={signal}")
                self.assertEqual(reading.signal, signal)

    def test_channel_field_matches_input(self):
        """Returned channel equals the value embedded in the block."""
        adapter = "Wi-Fi"
        for channel in self.CHANNEL_VALUES:
            with self.subTest(channel=channel):
                block = _make_connected_block(
                    adapter=adapter, rssi=-50, signal=50,
                    channel=channel, rx_rate=300.0, tx_rate=300.0,
                )
                reading = parse_adapter_block(block, adapter)
                self.assertIsNotNone(reading, f"Expected a Reading for channel={channel}")
                self.assertEqual(reading.channel, channel)

    def test_rx_rate_and_tx_rate_fields_match_input(self):
        """Returned rx_rate and tx_rate exactly match the values embedded in the block."""
        adapter = "Wi-Fi"
        for rx_rate, tx_rate in self.RATE_PAIRS:
            with self.subTest(rx_rate=rx_rate, tx_rate=tx_rate):
                block = _make_connected_block(
                    adapter=adapter, rssi=-50, signal=50,
                    channel=6, rx_rate=rx_rate, tx_rate=tx_rate,
                )
                reading = parse_adapter_block(block, adapter)
                self.assertIsNotNone(reading, f"Expected a Reading for rx={rx_rate}, tx={tx_rate}")
                self.assertEqual(reading.rx_rate, rx_rate)
                self.assertEqual(reading.tx_rate, tx_rate)

    def test_all_fields_match_across_combined_inputs(self):
        """All Reading fields match simultaneously for a cross-product of representative values."""
        adapter = "Wi-Fi"
        # Use a compact representative set to keep the cross-product manageable.
        cases = [
            # (rssi, signal, channel, rx_rate, tx_rate)
            (-100, 0,   1,   0.0,    0.0),
            (-80,  25,  6,   54.0,   54.0),
            (-60,  50,  36,  300.0,  150.0),
            (-40,  75,  100, 866.7,  866.7),
            (-20,  90,  149, 1200.0, 600.0),
            (-1,   100, 165, 300.0,  300.0),
            (0,    50,  11,  54.0,   54.0),
        ]
        for rssi, signal, channel, rx_rate, tx_rate in cases:
            with self.subTest(rssi=rssi, signal=signal, channel=channel,
                              rx_rate=rx_rate, tx_rate=tx_rate):
                block = _make_connected_block(
                    adapter=adapter, rssi=rssi, signal=signal,
                    channel=channel, rx_rate=rx_rate, tx_rate=tx_rate,
                )
                reading = parse_adapter_block(block, adapter)
                self.assertIsNotNone(reading)
                self.assertIsInstance(reading, Reading)
                self.assertEqual(reading.rssi, rssi)
                self.assertEqual(reading.signal, signal)
                self.assertEqual(reading.channel, channel)
                self.assertEqual(reading.rx_rate, rx_rate)
                self.assertEqual(reading.tx_rate, tx_rate)


# ---------------------------------------------------------------------------
# Shared sample block used across multiple tests (from design doc example).
# ---------------------------------------------------------------------------
_SAMPLE_BLOCK = """\
Name                   : Wi-Fi 3
State                  : connected
Band                   : 5 GHz
Channel                : 149
Receive rate (Mbps)    : 325
Transmit rate (Mbps)   : 325
Signal                 : 76%
Rssi                   : -59
"""


class TestParseAdapterBlock(unittest.TestCase):

    # ------------------------------------------------------------------
    # Happy path
    # ------------------------------------------------------------------
    def test_happy_path_returns_correct_reading(self):
        """Design-doc sample block → correct Reading field values."""
        reading = parse_adapter_block(_SAMPLE_BLOCK, "Wi-Fi 3")
        self.assertIsNotNone(reading)
        self.assertEqual(reading.rssi, -59)
        self.assertEqual(reading.signal, 76)
        self.assertEqual(reading.band, "5 GHz")
        self.assertEqual(reading.channel, 149)
        self.assertAlmostEqual(reading.rx_rate, 325.0)
        self.assertAlmostEqual(reading.tx_rate, 325.0)

    # ------------------------------------------------------------------
    # Absent adapter
    # ------------------------------------------------------------------
    def test_adapter_name_absent_returns_none(self):
        """Output contains no block for the requested adapter name."""
        reading = parse_adapter_block(_SAMPLE_BLOCK, "Wi-Fi 99")
        self.assertIsNone(reading)

    # ------------------------------------------------------------------
    # Disconnected adapter
    # ------------------------------------------------------------------
    def test_adapter_disconnected_returns_none(self):
        """Block present but State is 'disconnected'."""
        text = """\
Name                   : Wi-Fi 3
State                  : disconnected
Band                   : 5 GHz
Channel                : 149
Receive rate (Mbps)    : 325
Transmit rate (Mbps)   : 325
Signal                 : 76%
Rssi                   : -59
"""
        self.assertIsNone(parse_adapter_block(text, "Wi-Fi 3"))

    # ------------------------------------------------------------------
    # Two adapters — target is second
    # ------------------------------------------------------------------
    def test_two_adapters_target_is_second(self):
        """When two adapter blocks appear, the correct (second) one is selected."""
        text = """\
Name                   : Wi-Fi 1
State                  : connected
Band                   : 2.4 GHz
Channel                : 6
Receive rate (Mbps)    : 130
Transmit rate (Mbps)   : 130
Signal                 : 50%
Rssi                   : -70

Name                   : Wi-Fi 3
State                  : connected
Band                   : 5 GHz
Channel                : 149
Receive rate (Mbps)    : 325
Transmit rate (Mbps)   : 325
Signal                 : 76%
Rssi                   : -59
"""
        reading = parse_adapter_block(text, "Wi-Fi 3")
        self.assertIsNotNone(reading)
        self.assertEqual(reading.rssi, -59)
        self.assertEqual(reading.channel, 149)

    # ------------------------------------------------------------------
    # Signal field without '%' suffix
    # ------------------------------------------------------------------
    def test_signal_without_percent_suffix_returns_none(self):
        """Signal value that cannot be parsed as an integer returns None."""
        text = """\
Name                   : Wi-Fi 3
State                  : connected
Band                   : 5 GHz
Channel                : 149
Receive rate (Mbps)    : 325
Transmit rate (Mbps)   : 325
Signal                 : seventy-six
Rssi                   : -59
"""
        self.assertIsNone(parse_adapter_block(text, "Wi-Fi 3"))

    # ------------------------------------------------------------------
    # Rssi field non-numeric
    # ------------------------------------------------------------------
    def test_rssi_non_numeric_returns_none(self):
        """Non-numeric Rssi value returns None."""
        text = """\
Name                   : Wi-Fi 3
State                  : connected
Band                   : 5 GHz
Channel                : 149
Receive rate (Mbps)    : 325
Transmit rate (Mbps)   : 325
Signal                 : 76%
Rssi                   : strong
"""
        self.assertIsNone(parse_adapter_block(text, "Wi-Fi 3"))

    # ------------------------------------------------------------------
    # Out-of-range rssi and signal values
    # ------------------------------------------------------------------
    def test_rssi_positive_out_of_range_returns_none(self):
        """rssi = 1 (positive) is outside −100..0, so None is returned."""
        text = _SAMPLE_BLOCK.replace("Rssi                   : -59",
                                     "Rssi                   : 1")
        self.assertIsNone(parse_adapter_block(text, "Wi-Fi 3"))

    def test_rssi_too_low_returns_none(self):
        """rssi = -101 is below the −100 lower bound, so None is returned."""
        text = _SAMPLE_BLOCK.replace("Rssi                   : -59",
                                     "Rssi                   : -101")
        self.assertIsNone(parse_adapter_block(text, "Wi-Fi 3"))

    def test_signal_above_100_returns_none(self):
        """signal = 101 exceeds the 0..100 upper bound, so None is returned."""
        text = _SAMPLE_BLOCK.replace("Signal                 : 76%",
                                     "Signal                 : 101%")
        self.assertIsNone(parse_adapter_block(text, "Wi-Fi 3"))

    # ------------------------------------------------------------------
    # Privacy sentinel tests
    # ------------------------------------------------------------------
    def test_privacy_keys_not_present_in_returned_reading(self):
        """
        Inject exact Privacy_Key labels with sentinel values; assert none
        appear in any field of the returned Reading.

        Privacy_Key labels tested:
            "Physical address", "AP BSSID", "SSID", "Profile", "GUID", "Description"
        """
        sentinel_values = {
            "Physical address": "AA-BB-CC-DD-EE-FF",
            "AP BSSID"        : "11-22-33-44-55-66",
            "SSID"            : "HauntedNetwork",
            "Profile"         : "GhostProfile",
            "GUID"            : "{DEAD-BEEF-1234}",
            "Description"     : "Spooky WiFi Adapter",
        }

        # Build a block that contains all privacy fields alongside valid data.
        privacy_lines = "\n".join(
            f"{label:<23}: {value}"
            for label, value in sentinel_values.items()
        )
        text = f"""\
Name                   : Wi-Fi 3
State                  : connected
{privacy_lines}
Band                   : 5 GHz
Channel                : 149
Receive rate (Mbps)    : 325
Transmit rate (Mbps)   : 325
Signal                 : 76%
Rssi                   : -59
"""
        reading = parse_adapter_block(text, "Wi-Fi 3")
        self.assertIsNotNone(reading, "Expected a valid Reading despite privacy fields")

        # Collect every string value present in the returned Reading.
        reading_values = [
            reading.timestamp,
            reading.band,
            str(reading.rssi),
            str(reading.signal),
            str(reading.channel),
            str(reading.rx_rate),
            str(reading.tx_rate),
        ]
        combined = " ".join(reading_values)

        for label, sentinel in sentinel_values.items():
            with self.subTest(privacy_key=label):
                self.assertNotIn(
                    sentinel,
                    combined,
                    f"Privacy sentinel '{sentinel}' (from key '{label}') "
                    f"must not appear in any Reading field",
                )



def _make_reading(rssi: int = -60, signal: int = 70, channel: int = 36) -> Reading:
    return Reading(
        timestamp="2024-10-31T22:00:00Z",
        rssi=rssi,
        signal=signal,
        band="5 GHz",
        channel=channel,
        rx_rate=300.0,
        tx_rate=300.0,
    )


class TestAppendReading(unittest.TestCase):

    def _tmp_path(self, td: str) -> str:
        return os.path.join(td, "data", "readings.json")

    # ------------------------------------------------------------------
    # Creates file when absent
    # ------------------------------------------------------------------
    def test_creates_file_with_one_element_when_absent(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            reading = _make_reading()
            append_reading(path, "wok", 1, reading)

            with open(path) as f:
                data = json.load(f)

            self.assertIsInstance(data, list)
            self.assertEqual(len(data), 1)
            rec = data[0]
            self.assertEqual(rec["object"], "wok")
            self.assertEqual(rec["repeat"], 1)
            self.assertEqual(rec["timestamp"], reading.timestamp)
            self.assertEqual(rec["rssi"], reading.rssi)
            self.assertEqual(rec["signal"], reading.signal)
            self.assertEqual(rec["band"], reading.band)
            self.assertEqual(rec["channel"], reading.channel)

    # ------------------------------------------------------------------
    # Appends to existing file
    # ------------------------------------------------------------------
    def test_appends_to_existing_file(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            r1 = _make_reading(rssi=-70, signal=50)
            r2 = _make_reading(rssi=-55, signal=80)
            append_reading(path, "shelf", 1, r1)
            append_reading(path, "shelf", 1, r2)

            with open(path) as f:
                data = json.load(f)

            self.assertEqual(len(data), 2)
            self.assertEqual(data[0]["rssi"], -70)
            self.assertEqual(data[1]["rssi"], -55)

    # ------------------------------------------------------------------
    # Treats corrupt file as empty list
    # ------------------------------------------------------------------
    def test_corrupt_json_treated_as_empty_list(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write("not valid json {{")
            append_reading(path, "wok", 1, _make_reading())

            with open(path) as f:
                data = json.load(f)
            self.assertEqual(len(data), 1)

    # ------------------------------------------------------------------
    # Treats non-array top-level as empty list
    # ------------------------------------------------------------------
    def test_non_array_top_level_treated_as_empty_list(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                json.dump({"key": "value"}, f)
            append_reading(path, "wok", 1, _make_reading())

            with open(path) as f:
                data = json.load(f)
            self.assertEqual(len(data), 1)

    # ------------------------------------------------------------------
    # Record never contains MAC / BSSID / SSID keys
    # ------------------------------------------------------------------
    def test_record_contains_no_privacy_keys(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            append_reading(path, "wok", 1, _make_reading())
            with open(path) as f:
                data = json.load(f)
            rec = data[0]
            for forbidden in ("MAC", "BSSID", "SSID", "Physical address",
                              "AP BSSID", "Profile", "GUID", "Description"):
                self.assertNotIn(forbidden, rec,
                                 f"Record must not contain key {forbidden!r}")

    # ------------------------------------------------------------------
    # Record contains exactly the expected keys
    # ------------------------------------------------------------------
    def test_record_has_expected_keys_only(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            append_reading(path, "wok", 1, _make_reading())
            with open(path) as f:
                data = json.load(f)
            self.assertEqual(
                set(data[0].keys()),
                {"object", "repeat", "timestamp", "rssi", "signal", "band", "channel"},
            )

    # ------------------------------------------------------------------
    # Validation: out-of-range rssi — skips write
    # ------------------------------------------------------------------
    def test_out_of_range_rssi_skips_write(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            bad = _make_reading(rssi=1)       # rssi > 0
            append_reading(path, "wok", 1, bad)
            self.assertFalse(os.path.exists(path))

    def test_rssi_too_low_skips_write(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            bad = _make_reading(rssi=-101)    # rssi < -100
            append_reading(path, "wok", 1, bad)
            self.assertFalse(os.path.exists(path))

    # ------------------------------------------------------------------
    # Validation: out-of-range signal — skips write
    # ------------------------------------------------------------------
    def test_out_of_range_signal_skips_write(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            bad = _make_reading(signal=101)
            append_reading(path, "wok", 1, bad)
            self.assertFalse(os.path.exists(path))

    # ------------------------------------------------------------------
    # Validation: invalid channel (≤ 0) — skips write
    # ------------------------------------------------------------------
    def test_zero_channel_skips_write(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            bad = _make_reading(channel=0)
            append_reading(path, "wok", 1, bad)
            self.assertFalse(os.path.exists(path))

    def test_negative_channel_skips_write(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            bad = _make_reading(channel=-1)
            append_reading(path, "wok", 1, bad)
            self.assertFalse(os.path.exists(path))

    # ------------------------------------------------------------------
    # Boundary values accepted
    # ------------------------------------------------------------------
    def test_boundary_rssi_minus100_accepted(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            append_reading(path, "wok", 1, _make_reading(rssi=-100))
            with open(path) as f:
                data = json.load(f)
            self.assertEqual(data[0]["rssi"], -100)

    def test_boundary_rssi_zero_accepted(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            append_reading(path, "wok", 1, _make_reading(rssi=0))
            with open(path) as f:
                data = json.load(f)
            self.assertEqual(data[0]["rssi"], 0)

    def test_boundary_signal_zero_accepted(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            append_reading(path, "wok", 1, _make_reading(signal=0))
            with open(path) as f:
                data = json.load(f)
            self.assertEqual(data[0]["signal"], 0)

    def test_boundary_signal_100_accepted(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            append_reading(path, "wok", 1, _make_reading(signal=100))
            with open(path) as f:
                data = json.load(f)
            self.assertEqual(data[0]["signal"], 100)

    def test_boundary_channel_1_accepted(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            append_reading(path, "wok", 1, _make_reading(channel=1))
            with open(path) as f:
                data = json.load(f)
            self.assertEqual(data[0]["channel"], 1)


class TestUpdateResultsUpsertIdempotence(unittest.TestCase):
    """
    Property 5: results.json upsert is idempotent for the same object.

    Calling update_results twice with the same readings list and the same
    dropouts count must leave exactly one entry for the object, and both
    calls must produce identical file content (including the dropouts field).

    Validates: Requirements 5.1, 5.2
    """

    def _tmp_path(self, td: str) -> str:
        return os.path.join(td, "data", "results.json")

    # Representative object names covering normal, unicode, and whitespace-
    # adjacent cases.
    OBJECT_NAMES = [
        "wok",
        "shelf",
        "corner",
        "router-room",
        "upstairs hallway",
        "café table",
        "spot_42",
    ]

    def test_upsert_idempotence_multiple_object_names(self):
        """
        For each object name: calling update_results twice with identical
        arguments yields a file with exactly one entry for that object, and
        the content after the first call equals the content after the second.
        """
        readings = [
            _make_reading(rssi=-65, signal=60, channel=36),
            _make_reading(rssi=-60, signal=70, channel=36),
            _make_reading(rssi=-55, signal=80, channel=36),
        ]
        dropouts = 2

        for obj in self.OBJECT_NAMES:
            with self.subTest(obj=obj):
                with tempfile.TemporaryDirectory() as td:
                    path = self._tmp_path(td)

                    # First call.
                    update_results(path, obj, readings, baseline_obj=None, dropouts=dropouts)
                    with open(path) as f:
                        content_after_first = f.read()

                    # Second call with identical arguments.
                    update_results(path, obj, readings, baseline_obj=None, dropouts=dropouts)
                    with open(path) as f:
                        content_after_second = f.read()

                    results = json.loads(content_after_second)

                    # Exactly one entry for this object.
                    matching = [e for e in results if e["object"] == obj]
                    self.assertEqual(
                        len(matching),
                        1,
                        msg=(
                            f"Expected exactly 1 entry for object={obj!r}, "
                            f"found {len(matching)}: {matching}"
                        ),
                    )

                    # File content is identical after both calls.
                    self.assertEqual(
                        content_after_first,
                        content_after_second,
                        msg=(
                            f"File content changed between first and second call "
                            f"for object={obj!r}.\n"
                            f"After first:\n{content_after_first}\n"
                            f"After second:\n{content_after_second}"
                        ),
                    )

                    # dropouts field matches the value passed in.
                    self.assertEqual(
                        matching[0]["dropouts"],
                        dropouts,
                        msg=f"dropouts field mismatch for object={obj!r}",
                    )


class TestAppendReadingPrivacyProperty8(unittest.TestCase):
    """
    Property 8: readings.json records never contain privacy-sensitive fields.

    For arbitrary Reading inputs, no key or value in the written JSON record
    shall correspond to MAC, BSSID, SSID, or any other privacy-sensitive label.

    Validates: Requirements 4.3, 9.1
    """

    # Privacy-sensitive strings that must never appear as keys or values.
    FORBIDDEN = [
        "MAC",
        "BSSID",
        "SSID",
        "Physical address",
        "AP BSSID",
        "Profile",
        "GUID",
        "Description",
    ]

    # Representative Reading inputs covering boundary and typical values.
    READINGS = [
        Reading(timestamp="2024-10-31T22:00:00Z", rssi=-100, signal=0,   band="2.4 GHz", channel=1,   rx_rate=0.0,    tx_rate=0.0),
        Reading(timestamp="2024-11-01T00:00:00Z", rssi=-80,  signal=25,  band="5 GHz",   channel=36,  rx_rate=54.0,   tx_rate=54.0),
        Reading(timestamp="2024-11-01T01:00:00Z", rssi=-60,  signal=50,  band="5 GHz",   channel=100, rx_rate=300.0,  tx_rate=150.0),
        Reading(timestamp="2024-11-01T02:00:00Z", rssi=-40,  signal=75,  band="5 GHz",   channel=149, rx_rate=866.7,  tx_rate=866.7),
        Reading(timestamp="2024-11-01T03:00:00Z", rssi=0,    signal=100, band="6 GHz",   channel=5,   rx_rate=1200.0, tx_rate=600.0),
    ]

    def _record_strings(self, record: dict) -> list[str]:
        """Return every key and string-converted value from the record."""
        parts = []
        for k, v in record.items():
            parts.append(str(k))
            parts.append(str(v))
        return parts

    def test_no_privacy_key_or_value_in_written_records(self):
        """
        Each Reading in READINGS, when written via append_reading, produces
        a JSON record whose keys and values contain no privacy-sensitive string.
        """
        for reading in self.READINGS:
            with self.subTest(rssi=reading.rssi, signal=reading.signal,
                              channel=reading.channel, band=reading.band):
                with tempfile.TemporaryDirectory() as td:
                    path = os.path.join(td, "data", "readings.json")
                    append_reading(path, "wok", 1, reading)

                    with open(path) as f:
                        data = json.load(f)

                    self.assertEqual(len(data), 1,
                                     "Expected exactly one record in readings.json")
                    record = data[0]
                    all_strings = self._record_strings(record)

                    for forbidden in self.FORBIDDEN:
                        for s in all_strings:
                            self.assertNotIn(
                                forbidden.lower(),
                                s.lower(),
                                msg=(
                                    f"Privacy-sensitive string {forbidden!r} found in "
                                    f"record field {s!r} (rssi={reading.rssi}, "
                                    f"signal={reading.signal}, channel={reading.channel})"
                                ),
                            )


def _make_results_path(td: str) -> str:
    return os.path.join(td, "data", "results.json")


class TestUpdateResultsGainDb(unittest.TestCase):
    """
    Property 6: gain_db correctness and null behaviour.

    For baseline present:
      - Non-baseline entries: gain_db == round(avg_rssi − baseline_avg_rssi, 2)
      - Baseline entry's own gain_db == 0.0

    For baseline absent (baseline_obj is None or falsy):
      - Every entry's gain_db is None

    Validates: Requirements 5.3, 5.4, 5.6
    """

    # Representative RSSI values to exercise across sub-tests.
    RSSI_VALUES = [-100, -90, -80, -70, -60, -50, -40, -30, -20, -10, -1, 0]

    def _make_readings(self, rssi: int) -> list:
        """Return a single-element reading list with the given rssi."""
        return [Reading(
            timestamp="2024-10-31T22:00:00Z",
            rssi=rssi,
            signal=70,
            band="5 GHz",
            channel=36,
            rx_rate=300.0,
            tx_rate=300.0,
        )]

    # ------------------------------------------------------------------
    # gain_db is correct for non-baseline objects
    # ------------------------------------------------------------------
    def test_gain_db_equals_avg_rssi_minus_baseline_avg_rssi(self):
        """
        For each rssi value, non-baseline gain_db == round(avg_rssi − baseline_avg_rssi, 2).
        """
        baseline_rssi = -60

        for obj_rssi in self.RSSI_VALUES:
            with self.subTest(baseline_rssi=baseline_rssi, obj_rssi=obj_rssi):
                with tempfile.TemporaryDirectory() as td:
                    path = _make_results_path(td)

                    # Write baseline first.
                    update_results(
                        path,
                        obj="baseline_obj",
                        readings=self._make_readings(baseline_rssi),
                        baseline_obj="baseline_obj",
                        dropouts=0,
                    )
                    # Write the object under test.
                    update_results(
                        path,
                        obj="test_obj",
                        readings=self._make_readings(obj_rssi),
                        baseline_obj="baseline_obj",
                        dropouts=0,
                    )

                    with open(path) as f:
                        results = json.load(f)

                    test_entry = next(e for e in results if e["object"] == "test_obj")
                    expected_gain = round(obj_rssi - baseline_rssi, 2)
                    self.assertEqual(
                        test_entry["gain_db"],
                        expected_gain,
                        msg=(
                            f"obj_rssi={obj_rssi}, baseline_rssi={baseline_rssi}: "
                            f"expected gain_db={expected_gain}, got {test_entry['gain_db']}"
                        ),
                    )

    # ------------------------------------------------------------------
    # Baseline entry's own gain_db == 0.0
    # ------------------------------------------------------------------
    def test_baseline_entry_gain_db_is_zero(self):
        """
        The baseline object's own gain_db must be 0.0 regardless of its rssi.
        """
        for baseline_rssi in self.RSSI_VALUES:
            with self.subTest(baseline_rssi=baseline_rssi):
                with tempfile.TemporaryDirectory() as td:
                    path = _make_results_path(td)

                    update_results(
                        path,
                        obj="baseline_obj",
                        readings=self._make_readings(baseline_rssi),
                        baseline_obj="baseline_obj",
                        dropouts=0,
                    )

                    with open(path) as f:
                        results = json.load(f)

                    baseline_entry = next(e for e in results if e["object"] == "baseline_obj")
                    self.assertEqual(
                        baseline_entry["gain_db"],
                        0.0,
                        msg=(
                            f"baseline_rssi={baseline_rssi}: "
                            f"expected baseline gain_db=0.0, got {baseline_entry['gain_db']}"
                        ),
                    )

    # ------------------------------------------------------------------
    # gain_db is None when baseline is absent
    # ------------------------------------------------------------------
    def test_gain_db_is_none_when_no_baseline(self):
        """
        When baseline_obj is None or falsy, every entry's gain_db must be None.
        """
        objects = ["obj_a", "obj_b", "obj_c"]
        falsy_baselines = [None, "", False]

        for baseline_obj in falsy_baselines:
            with self.subTest(baseline_obj=baseline_obj):
                with tempfile.TemporaryDirectory() as td:
                    path = _make_results_path(td)

                    for obj_name, rssi in zip(objects, [-50, -60, -70]):
                        update_results(
                            path,
                            obj=obj_name,
                            readings=self._make_readings(rssi),
                            baseline_obj=baseline_obj,
                            dropouts=0,
                        )

                    with open(path) as f:
                        results = json.load(f)

                    for entry in results:
                        self.assertIsNone(
                            entry["gain_db"],
                            msg=(
                                f"baseline_obj={baseline_obj!r}, object={entry['object']!r}: "
                                f"expected gain_db=None, got {entry['gain_db']!r}"
                            ),
                        )

    # ------------------------------------------------------------------
    # gain_db is None when baseline object is not in results
    # ------------------------------------------------------------------
    def test_gain_db_is_none_when_baseline_not_in_results(self):
        """
        When baseline_obj is provided but no matching entry exists in results,
        gain_db must be None for all entries.
        """
        for obj_rssi in self.RSSI_VALUES:
            with self.subTest(obj_rssi=obj_rssi):
                with tempfile.TemporaryDirectory() as td:
                    path = _make_results_path(td)

                    update_results(
                        path,
                        obj="test_obj",
                        readings=self._make_readings(obj_rssi),
                        baseline_obj="nonexistent_baseline",
                        dropouts=0,
                    )

                    with open(path) as f:
                        results = json.load(f)

                    test_entry = next(e for e in results if e["object"] == "test_obj")
                    self.assertIsNone(
                        test_entry["gain_db"],
                        msg=(
                            f"obj_rssi={obj_rssi}: expected gain_db=None when baseline "
                            f"not in results, got {test_entry['gain_db']!r}"
                        ),
                    )

    # ------------------------------------------------------------------
    # Multiple objects: all gain_db values recomputed correctly
    # ------------------------------------------------------------------
    def test_all_entries_gain_db_recomputed_correctly(self):
        """
        After writing multiple objects with a common baseline, every entry's
        gain_db equals round(its avg_rssi − baseline_avg_rssi, 2).
        """
        baseline_rssi = -55

        # (object_name, rssi) pairs for non-baseline objects.
        test_objects = [
            ("wok",    -50),
            ("shelf",  -65),
            ("fridge", -80),
            ("door",   -40),
            ("window", -72),
        ]

        with tempfile.TemporaryDirectory() as td:
            path = _make_results_path(td)

            # Write baseline.
            update_results(
                path,
                obj="baseline",
                readings=self._make_readings(baseline_rssi),
                baseline_obj="baseline",
                dropouts=0,
            )

            # Write each test object.
            for obj_name, rssi in test_objects:
                update_results(
                    path,
                    obj=obj_name,
                    readings=self._make_readings(rssi),
                    baseline_obj="baseline",
                    dropouts=0,
                )

            with open(path) as f:
                results = json.load(f)

            index = {e["object"]: e for e in results}

            # Baseline entry must have gain_db == 0.0.
            self.assertEqual(index["baseline"]["gain_db"], 0.0)

            # Every other entry must have the correct gain_db.
            for obj_name, rssi in test_objects:
                with self.subTest(obj=obj_name, rssi=rssi):
                    expected = round(rssi - baseline_rssi, 2)
                    self.assertEqual(
                        index[obj_name]["gain_db"],
                        expected,
                        msg=(
                            f"obj={obj_name!r}, rssi={rssi}, baseline_rssi={baseline_rssi}: "
                            f"expected {expected}, got {index[obj_name]['gain_db']}"
                        ),
                    )


# ---------------------------------------------------------------------------
# Task 3.3 — append_reading unit tests
# ---------------------------------------------------------------------------

class TestAppendReadingUnit(unittest.TestCase):
    """Unit tests for append_reading.

    Validates: Requirements 4.1, 4.2, 4.4
    """

    def _tmp_path(self, td: str) -> str:
        return os.path.join(td, "data", "readings.json")

    def test_absent_file_creates_file_with_one_element(self):
        """append_reading to absent file → creates file with one element."""
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            self.assertFalse(os.path.exists(path))
            append_reading(path, "lamp", 1, _make_reading())
            with open(path) as f:
                data = json.load(f)
            self.assertIsInstance(data, list)
            self.assertEqual(len(data), 1)

    def test_twice_produces_two_elements(self):
        """append_reading twice → two elements in array."""
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            append_reading(path, "lamp", 1, _make_reading(rssi=-60))
            append_reading(path, "lamp", 1, _make_reading(rssi=-70))
            with open(path) as f:
                data = json.load(f)
            self.assertEqual(len(data), 2)

    def test_corrupt_json_overwrites_with_single_element_array(self):
        """append_reading with corrupt JSON → overwrites with single-element array."""
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write("{{{not valid json!!!")
            append_reading(path, "lamp", 1, _make_reading())
            with open(path) as f:
                data = json.load(f)
            self.assertIsInstance(data, list)
            self.assertEqual(len(data), 1)


# ---------------------------------------------------------------------------
# Task 3.3 — update_results unit tests
# ---------------------------------------------------------------------------

def _make_readings(rssi: int = -60, signal: int = 70, n: int = 1) -> list:
    return [
        Reading(
            timestamp="2024-10-31T22:00:00Z",
            rssi=rssi,
            signal=signal,
            band="5 GHz",
            channel=36,
            rx_rate=300.0,
            tx_rate=300.0,
        )
        for _ in range(n)
    ]


class TestUpdateResults(unittest.TestCase):
    """Unit tests for update_results.

    Validates: Requirements 4.6, 5.1, 5.2, 5.3, 5.4, 5.7
    """

    def _tmp_path(self, td: str) -> str:
        return os.path.join(td, "results", "results.json")

    def test_upsert_second_call_replaces_first_entry_length_unchanged(self):
        """update_results upsert: second call replaces first entry, length unchanged."""
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            update_results(path, "shelf", _make_readings(rssi=-70), None, 0)
            update_results(path, "shelf", _make_readings(rssi=-55), None, 0)
            with open(path) as f:
                results = json.load(f)
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0]["avg_rssi"], -55.0)

    def test_gain_db_is_none_when_baseline_object_not_in_results(self):
        """gain_db is None when baseline object not in results."""
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            update_results(path, "shelf", _make_readings(rssi=-60), "wok", 0)
            with open(path) as f:
                results = json.load(f)
            entry = next(e for e in results if e["object"] == "shelf")
            self.assertIsNone(entry["gain_db"])

    def test_gain_db_correct_when_baseline_object_present(self):
        """gain_db correct when baseline object present."""
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            # baseline: avg_rssi = -50
            update_results(path, "wok", _make_readings(rssi=-50), "wok", 0)
            # non-baseline: avg_rssi = -60; gain = -60 - (-50) = -10
            update_results(path, "shelf", _make_readings(rssi=-60), "wok", 0)
            with open(path) as f:
                results = json.load(f)
            shelf = next(e for e in results if e["object"] == "shelf")
            self.assertAlmostEqual(shelf["gain_db"], -10.0)

    def test_two_non_baseline_objects_all_get_correct_gain_db_after_baseline_added(self):
        """update_results with two non-baseline objects: after adding baseline entry,
        both get correct non-null gain_db; baseline entry gets gain_db = 0.0."""
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            # Add two non-baseline objects first (baseline "wok" not yet in results).
            update_results(path, "shelf", _make_readings(rssi=-65), "wok", 0)
            update_results(path, "book",  _make_readings(rssi=-55), "wok", 0)
            # Both should have gain_db = None since baseline absent.
            with open(path) as f:
                results = json.load(f)
            for entry in results:
                self.assertIsNone(entry["gain_db"])

            # Now add the baseline; avg_rssi = -50.
            update_results(path, "wok", _make_readings(rssi=-50), "wok", 0)
            with open(path) as f:
                results = json.load(f)

            by_obj = {e["object"]: e for e in results}
            self.assertEqual(by_obj["wok"]["gain_db"], 0.0)
            self.assertAlmostEqual(by_obj["shelf"]["gain_db"], -15.0)
            self.assertAlmostEqual(by_obj["book"]["gain_db"],  -5.0)

    def test_stores_dropouts_field_correctly(self):
        """update_results stores dropouts field correctly."""
        with tempfile.TemporaryDirectory() as td:
            path = self._tmp_path(td)
            update_results(path, "shelf", _make_readings(), None, 3)
            with open(path) as f:
                results = json.load(f)
            self.assertEqual(results[0]["dropouts"], 3)


class TestAppendReadingRoundTrip(unittest.TestCase):
    """
    Property 4: readings.json round-trip.

    Generate N Reading instances with varying field values; call append_reading
    N times; reload the file; assert every record matches its input exactly
    (int/str by equality, float within 0.001).

    Uses subTest to exercise different N values and field combinations.
    Uses tempfile.TemporaryDirectory for file isolation.

    **Validates: Requirements 4.1, 8.1, 8.2**
    """

    # Representative field combinations used as the "population" of readings.
    # Each tuple: (rssi, signal, band, channel, rx_rate, tx_rate)
    _FIELD_COMBOS = [
        (-100,   0, "2.4 GHz",   1,    0.0,    0.0),
        ( -80,  25, "2.4 GHz",   6,   54.0,   54.0),
        ( -60,  50,   "5 GHz",  36,  300.0,  150.0),
        ( -40,  75,   "5 GHz", 100,  866.7,  866.7),
        ( -20,  90,   "6 GHz", 149, 1200.0,  600.0),
        (  -1, 100,   "6 GHz", 165,  433.3,  433.3),
        (   0,  10, "2.4 GHz",  11,  130.0,  130.0),
    ]

    # Different N values to exercise: single record, small batch, full combo set.
    _N_VALUES = [1, 3, len(_FIELD_COMBOS)]

    def _make_readings_for_n(self, n: int) -> list:
        """
        Return n Reading instances drawn cyclically from _FIELD_COMBOS,
        each with a distinct timestamp and repeat to aid per-record assertions.
        """
        readings = []
        for i in range(n):
            rssi, signal, band, channel, rx_rate, tx_rate = (
                self._FIELD_COMBOS[i % len(self._FIELD_COMBOS)]
            )
            r = Reading(
                timestamp=f"2024-10-31T22:00:{i:02d}Z",
                rssi=rssi,
                signal=signal,
                band=band,
                channel=channel,
                rx_rate=rx_rate,
                tx_rate=tx_rate,
            )
            readings.append(r)
        return readings

    def test_round_trip_all_records_match(self):
        """
        For each N in _N_VALUES, write N readings and verify every field
        survives the JSON round-trip unchanged.
        """
        obj = "wok"

        for n in self._N_VALUES:
            with self.subTest(n=n):
                with tempfile.TemporaryDirectory() as td:
                    path = os.path.join(td, "data", "readings.json")
                    readings = self._make_readings_for_n(n)

                    # Write all readings.
                    for repeat, reading in enumerate(readings, start=1):
                        append_reading(path, obj, repeat, reading)

                    # Reload the file.
                    with open(path) as f:
                        records = json.load(f)

                    self.assertIsInstance(records, list)
                    self.assertEqual(
                        len(records), n,
                        msg=f"Expected {n} records in file, got {len(records)}",
                    )

                    # Assert each record matches its source Reading.
                    for idx, (record, reading) in enumerate(zip(records, readings)):
                        with self.subTest(record_index=idx):
                            # int fields — exact equality.
                            self.assertEqual(
                                record["rssi"], reading.rssi,
                                msg=f"record[{idx}] rssi mismatch",
                            )
                            self.assertEqual(
                                record["signal"], reading.signal,
                                msg=f"record[{idx}] signal mismatch",
                            )
                            self.assertEqual(
                                record["channel"], reading.channel,
                                msg=f"record[{idx}] channel mismatch",
                            )
                            # str fields — exact equality.
                            self.assertEqual(
                                record["timestamp"], reading.timestamp,
                                msg=f"record[{idx}] timestamp mismatch",
                            )
                            self.assertEqual(
                                record["band"], reading.band,
                                msg=f"record[{idx}] band mismatch",
                            )
                            self.assertEqual(
                                record["object"], obj,
                                msg=f"record[{idx}] object mismatch",
                            )
                            self.assertEqual(
                                record["repeat"], idx + 1,
                                msg=f"record[{idx}] repeat mismatch",
                            )
                            # float fields — within 0.001.
                            # Note: append_reading records only the fields in
                            # the schema; rx_rate and tx_rate are NOT stored,
                            # so we only check fields that are written.
                            # (The schema stores: object, repeat, timestamp,
                            #  rssi, signal, band, channel.)

    def test_round_trip_field_combinations(self):
        """
        Each field combination in _FIELD_COMBOS is written as a single record
        and re-read; all stored fields must match the input.
        """
        for combo in self._FIELD_COMBOS:
            rssi, signal, band, channel, rx_rate, tx_rate = combo
            with self.subTest(rssi=rssi, signal=signal, channel=channel):
                with tempfile.TemporaryDirectory() as td:
                    path = os.path.join(td, "data", "readings.json")
                    reading = Reading(
                        timestamp="2024-10-31T22:00:00Z",
                        rssi=rssi,
                        signal=signal,
                        band=band,
                        channel=channel,
                        rx_rate=rx_rate,
                        tx_rate=tx_rate,
                    )
                    append_reading(path, "shelf", 1, reading)

                    with open(path) as f:
                        records = json.load(f)

                    self.assertEqual(len(records), 1)
                    rec = records[0]

                    # int fields — exact equality.
                    self.assertEqual(rec["rssi"], rssi)
                    self.assertEqual(rec["signal"], signal)
                    self.assertEqual(rec["channel"], channel)
                    # str fields — exact equality.
                    self.assertEqual(rec["band"], band)
                    self.assertEqual(rec["timestamp"], "2024-10-31T22:00:00Z")

    def test_round_trip_accumulation_across_writes(self):
        """
        Writing N readings in a single temp directory must produce exactly N
        records with no data loss or duplication.
        """
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "data", "readings.json")

            for n in self._N_VALUES:
                with self.subTest(n=n):
                    # Fresh file for each N to isolate counts.
                    fresh_path = os.path.join(td, f"readings_{n}.json")
                    readings = self._make_readings_for_n(n)
                    for repeat, reading in enumerate(readings, start=1):
                        append_reading(fresh_path, "counter", repeat, reading)

                    with open(fresh_path) as f:
                        records = json.load(f)

                    self.assertEqual(len(records), n)
                    for idx, (record, reading) in enumerate(zip(records, readings)):
                        with self.subTest(idx=idx):
                            self.assertEqual(record["rssi"], reading.rssi)
                            self.assertEqual(record["signal"], reading.signal)
                            self.assertEqual(record["channel"], reading.channel)
                            self.assertEqual(record["timestamp"], reading.timestamp)
                            self.assertEqual(record["band"], reading.band)


# ---------------------------------------------------------------------------
# Task 6.2 — CLI argument validation unit tests
# ---------------------------------------------------------------------------

class TestMainCLIArgumentValidation(unittest.TestCase):
    """Unit tests for main() CLI argument validation.

    Validates: Requirements 6.2, 7.2
    """

    def _run_main_with_argv(self, argv: list[str]) -> int:
        """
        Invoke main() with the given sys.argv and return the SystemExit code.
        run_test and run_serve are patched to no-ops so only argument parsing
        and validation execute.
        """
        with patch("sys.argv", argv), \
             patch("collector.run_test"), \
             patch("collector.run_serve"):
            from collector import main
            with self.assertRaises(SystemExit) as ctx:
                main()
            return ctx.exception.code

    # ------------------------------------------------------------------
    # test sub-command: --seconds 0 → exit code 2
    # ------------------------------------------------------------------
    def test_seconds_zero_exits_with_code_2(self):
        """--seconds 0 is below the minimum of 1; argparse must exit with code 2."""
        code = self._run_main_with_argv(
            ["collector", "test", "--object", "wok", "--seconds", "0"]
        )
        self.assertEqual(code, 2)

    # ------------------------------------------------------------------
    # test sub-command: --repeat 0 → exit code 2
    # ------------------------------------------------------------------
    def test_repeat_zero_exits_with_code_2(self):
        """--repeat 0 is below the minimum of 1; argparse must exit with code 2."""
        code = self._run_main_with_argv(
            ["collector", "test", "--object", "wok", "--repeat", "0"]
        )
        self.assertEqual(code, 2)

    # ------------------------------------------------------------------
    # serve sub-command: --port 0 → exit code 2
    # ------------------------------------------------------------------
    def test_port_zero_exits_with_code_2(self):
        """--port 0 is outside 1–65535; argparse must exit with code 2."""
        code = self._run_main_with_argv(
            ["collector", "serve", "--port", "0"]
        )
        self.assertEqual(code, 2)

    # ------------------------------------------------------------------
    # serve sub-command: --port 65536 → exit code 2
    # ------------------------------------------------------------------
    def test_port_65536_exits_with_code_2(self):
        """--port 65536 is outside 1–65535; argparse must exit with code 2."""
        code = self._run_main_with_argv(
            ["collector", "serve", "--port", "65536"]
        )
        self.assertEqual(code, 2)


# ---------------------------------------------------------------------------
# Fix 1 — Port-in-use check on Windows (Requirements 1.3, 1.4)
# ---------------------------------------------------------------------------

class TestRunServePortInUse(unittest.TestCase):
    """
    Verify that run_serve prints the port-haunted message and calls sys.exit(1)
    when the socket bind raises OSError.

    Validates: Requirements 1.3, 1.4
    """

    def test_busy_port_prints_message_and_exits_1(self):
        import io
        from collector import run_serve

        # Build a fake socket whose bind() raises OSError.
        fake_sock = MagicMock()
        fake_sock.bind.side_effect = OSError("address already in use")

        with patch("socket.socket", return_value=fake_sock), \
             patch("sys.stdout", new_callable=io.StringIO) as mock_out, \
             self.assertRaises(SystemExit) as cm:
            run_serve("Wi-Fi", 8765, "/tmp/dash")

        self.assertEqual(cm.exception.code, 1)
        self.assertIn("haunted", mock_out.getvalue())


# ---------------------------------------------------------------------------
# Fix 2 — Ctrl+C during test shows traceback (Requirements 2.1, 2.2, 2.3)
# ---------------------------------------------------------------------------

class TestMainKeyboardInterrupt(unittest.TestCase):
    """
    Verify that a KeyboardInterrupt raised inside run_test is caught by main(),
    prints the cancelled message, and does not propagate as a non-zero SystemExit.

    Validates: Requirements 2.1, 2.2, 2.3
    """

    def test_ctrl_c_during_test_prints_cancelled(self):
        import io
        from collector import main

        argv = [
            "collector", "--adapter", "Wi-Fi",
            "test", "--object", "mug", "--seconds", "2", "--repeat", "1",
        ]

        exit_code = None
        with patch("sys.argv", argv), \
             patch("collector.run_test", side_effect=KeyboardInterrupt), \
             patch("sys.stdout", new_callable=io.StringIO) as mock_out:
            try:
                main()
            except SystemExit as exc:
                exit_code = exc.code

        output = mock_out.getvalue()
        self.assertIn("[ghost] run cancelled", output)
        # A clean (None) or zero exit is acceptable; non-zero is not.
        self.assertNotEqual(exit_code, 1)
        self.assertNotEqual(exit_code, 2)


# ---------------------------------------------------------------------------
# Fix 3 — Re-running test for the same object leaves stale readings
#          (Requirements 3.1, 3.2, 3.3)
# ---------------------------------------------------------------------------

class TestRunTestStaleReadingsCleared(unittest.TestCase):
    """
    Verify that run_test removes all pre-existing records for the target object
    from readings.json before writing new ones, while leaving records for other
    objects untouched.

    Validates: Requirements 3.1, 3.3
    Property 1: Stale-record purge preserves unrelated objects
    """

    def _make_reading(self):
        return Reading(
            timestamp="2024-10-31T22:00:00Z",
            rssi=-60,
            signal=70,
            band="5 GHz",
            channel=36,
            rx_rate=300.0,
            tx_rate=300.0,
        )

    def test_stale_records_replaced_unrelated_records_preserved(self):
        from collector import run_test

        with tempfile.TemporaryDirectory() as td:
            readings_path = os.path.join(td, "readings.json")
            results_path = os.path.join(td, "results.json")
            reading = self._make_reading()

            # Pre-populate: two stale "wok" records and one "shelf" record.
            append_reading(readings_path, "wok", 1, reading)
            append_reading(readings_path, "wok", 1, reading)
            append_reading(readings_path, "shelf", 1, reading)

            # Confirm the stale records are present.
            import json
            with open(readings_path) as fh:
                before = json.load(fh)
            self.assertEqual(sum(1 for r in before if r["object"] == "wok"), 2)
            self.assertEqual(sum(1 for r in before if r["object"] == "shelf"), 1)

            # Mock netsh + parse to return exactly one valid reading.
            with patch("collector.run_netsh", return_value="<netsh output>"), \
                 patch("collector.parse_adapter_block", return_value=reading), \
                 patch("collector.countdown"):
                run_test(
                    adapter="Wi-Fi",
                    obj="wok",
                    seconds=2,
                    repeat=1,
                    baseline="baseline",
                    readings_path=readings_path,
                    results_path=results_path,
                )

            with open(readings_path) as fh:
                after = json.load(fh)

            wok_records = [r for r in after if r["object"] == "wok"]
            shelf_records = [r for r in after if r["object"] == "shelf"]

            # Exactly the readings written by this run_test call (one interval of
            # 2 s → max(1, int(2/2)) = 1 poll).
            self.assertEqual(len(wok_records), 1,
                             f"Expected 1 wok record after re-run, got {len(wok_records)}")
            # The unrelated shelf record must be untouched.
            self.assertEqual(len(shelf_records), 1,
                             f"Expected 1 shelf record preserved, got {len(shelf_records)}")

    def test_missing_readings_file_created_before_loop(self):
        """
        Validates: Requirements 3.2
        If readings_path does not exist, run_test must create it before the
        measurement loop.
        """
        from collector import run_test
        import json

        with tempfile.TemporaryDirectory() as td:
            readings_path = os.path.join(td, "readings.json")
            results_path = os.path.join(td, "results.json")
            reading = self._make_reading()

            self.assertFalse(os.path.exists(readings_path))

            with patch("collector.run_netsh", return_value="<netsh output>"), \
                 patch("collector.parse_adapter_block", return_value=reading), \
                 patch("collector.countdown"):
                run_test(
                    adapter="Wi-Fi",
                    obj="new-object",
                    seconds=2,
                    repeat=1,
                    baseline="baseline",
                    readings_path=readings_path,
                    results_path=results_path,
                )

            self.assertTrue(os.path.exists(readings_path))
            with open(readings_path) as fh:
                data = json.load(fh)
            self.assertIsInstance(data, list)


# ---------------------------------------------------------------------------
# Bugfix — run_test creates dashboard/data/ if it doesn't exist yet
# ---------------------------------------------------------------------------

class TestRunTestMissingDataDir(unittest.TestCase):
    """run_test creates dashboard/data/ if it doesn't exist yet."""

    def test_run_test_creates_missing_directory(self):
        from collector import run_test, Reading

        with tempfile.TemporaryDirectory() as td:
            readings_path = os.path.join(td, "data", "readings.json")
            results_path  = os.path.join(td, "data", "results.json")
            # Neither td/data/ nor the files exist yet.

            fake_reading = Reading(
                timestamp="2024-10-31T22:00:00Z",
                rssi=-60, signal=70, band="5 GHz",
                channel=36, rx_rate=300.0, tx_rate=300.0,
            )

            with patch("collector.run_netsh", return_value=""), \
                 patch("collector.parse_adapter_block",
                        return_value=fake_reading), \
                 patch("collector.countdown"):
                run_test(
                    adapter="Wi-Fi",
                    obj="wok",
                    seconds=2,
                    repeat=1,
                    baseline="baseline",
                    readings_path=readings_path,
                    results_path=results_path,
                )

            self.assertTrue(os.path.isfile(readings_path),
                            "readings.json was not created")


class TestUpdateResultsPerObjectBaseline(unittest.TestCase):
    """update_results stores 'baseline' field and computes gain_db per-entry."""

    def test_baseline_field_stored(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "data", "results.json")
            readings_a = [_make_reading(rssi=-50)]
            readings_b = [_make_reading(rssi=-60)]
            # Write "alpha" with baseline "alpha" (self-baseline)
            update_results(path, "alpha", readings_a, "alpha", 0)
            # Write "beta" with baseline "alpha"
            update_results(path, "beta", readings_b, "alpha", 0)
            with open(path) as f:
                results = json.load(f)
            by_obj = {e["object"]: e for e in results}
            self.assertEqual(by_obj["alpha"]["baseline"], "alpha")
            self.assertEqual(by_obj["beta"]["baseline"], "alpha")

    def test_gain_db_per_entry_baseline(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "data", "results.json")
            # Set up: gamma uses "alpha" as baseline, delta uses "gamma"
            readings_a = [_make_reading(rssi=-48)]
            readings_g = [_make_reading(rssi=-45)]
            readings_d = [_make_reading(rssi=-43)]
            update_results(path, "alpha", readings_a, "alpha", 0)
            update_results(path, "gamma", readings_g, "alpha", 0)
            update_results(path, "delta", readings_d, "gamma", 0)
            with open(path) as f:
                results = json.load(f)
            by_obj = {e["object"]: e for e in results}
            # alpha vs itself -> 0.0
            self.assertEqual(by_obj["alpha"]["gain_db"], 0.0)
            # gamma vs alpha: -45 - (-48) = 3.0
            self.assertAlmostEqual(by_obj["gamma"]["gain_db"], 3.0, places=2)
            # delta vs gamma: -43 - (-45) = 2.0
            self.assertAlmostEqual(by_obj["delta"]["gain_db"], 2.0, places=2)

    def test_avg_rssi_not_modified(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "data", "results.json")
            readings = [_make_reading(rssi=-60), _make_reading(rssi=-40)]
            update_results(path, "obj1", readings, "obj1", 0)
            with open(path) as f:
                results = json.load(f)
            self.assertAlmostEqual(results[0]["avg_rssi"], -50.0, places=2)


class TestRunRebaseline(unittest.TestCase):
    """run_rebaseline changes baseline for one object and recomputes all gain_db."""

    # Real avg_rssi values from the live results.json
    _ENTRIES = [
        {"object": "baseline",     "avg_rssi": -48.29, "baseline": "baseline"},
        {"object": "wok",          "avg_rssi": -45.13, "baseline": "baseline"},
        {"object": "strainer",     "avg_rssi": -43.02, "baseline": "baseline"},
        {"object": "tin",          "avg_rssi": -39.44, "baseline": "baseline"},
        {"object": "baseline-end", "avg_rssi": -42.07, "baseline": "baseline-end"},
    ]

    def _write_results(self, path: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        entries = []
        for e in self._ENTRIES:
            entry = dict(e)
            # Compute initial gain_db vs "baseline"
            baseline_rssi = -48.29
            if entry["object"] == "baseline":
                entry["gain_db"] = 0.0
            elif entry["object"] == "baseline-end":
                entry["gain_db"] = 0.0  # self-baseline
            else:
                entry["gain_db"] = round(entry["avg_rssi"] - baseline_rssi, 2)
            entry["band"] = "5 GHz"
            entry["samples"] = 45
            entry["min_rssi"] = entry["avg_rssi"] - 5
            entry["max_rssi"] = entry["avg_rssi"] + 5
            entry["avg_signal"] = 99.0
            entry["dropouts"] = 0
            entries.append(entry)
        with open(path, "w") as f:
            json.dump(entries, f, indent=2)

    def test_rebaseline_tin_to_baseline_end(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "data", "results.json")
            self._write_results(path)
            run_rebaseline(path, obj="tin", new_baseline="baseline-end")
            with open(path) as f:
                results = json.load(f)
            by_obj = {e["object"]: e for e in results}
            # tin -> baseline-end: -39.44 - (-42.07) = 2.63
            self.assertAlmostEqual(by_obj["tin"]["gain_db"], 2.63, places=2)
            # wok still uses "baseline": -45.13 - (-48.29) = 3.16
            self.assertAlmostEqual(by_obj["wok"]["gain_db"], 3.16, places=2)
            # strainer still uses "baseline": -43.02 - (-48.29) = 5.27
            self.assertAlmostEqual(by_obj["strainer"]["gain_db"], 5.27, places=2)
            # avg_rssi values unchanged
            self.assertAlmostEqual(by_obj["tin"]["avg_rssi"], -39.44, places=2)
            self.assertAlmostEqual(by_obj["baseline"]["avg_rssi"], -48.29, places=2)

    def test_avg_rssi_not_modified(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "data", "results.json")
            self._write_results(path)
            run_rebaseline(path, obj="tin", new_baseline="baseline-end")
            with open(path) as f:
                results = json.load(f)
            by_obj = {e["object"]: e for e in results}
            for entry_def in self._ENTRIES:
                self.assertAlmostEqual(
                    by_obj[entry_def["object"]]["avg_rssi"],
                    entry_def["avg_rssi"], places=2,
                    msg=f"avg_rssi changed for {entry_def['object']}"
                )


class TestRebaselineErrors(unittest.TestCase):
    """run_rebaseline exits 1 when object, baseline, or file is missing."""

    _ENTRIES = [
        {"object": "alpha", "avg_rssi": -50.0, "baseline": "alpha",
         "band": "5 GHz", "samples": 10, "min_rssi": -55, "max_rssi": -45,
         "avg_signal": 90.0, "gain_db": 0.0, "dropouts": 0},
        {"object": "beta", "avg_rssi": -45.0, "baseline": "alpha",
         "band": "5 GHz", "samples": 10, "min_rssi": -50, "max_rssi": -40,
         "avg_signal": 92.0, "gain_db": 5.0, "dropouts": 0},
    ]

    def _write(self, path: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump(self._ENTRIES, f)

    def test_missing_object_exits_1(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "data", "results.json")
            self._write(path)
            with self.assertRaises(SystemExit) as ctx:
                run_rebaseline(path, obj="nonexistent", new_baseline="alpha")
            self.assertEqual(ctx.exception.code, 1)

    def test_missing_baseline_exits_1(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "data", "results.json")
            self._write(path)
            with self.assertRaises(SystemExit) as ctx:
                run_rebaseline(path, obj="beta", new_baseline="nonexistent")
            self.assertEqual(ctx.exception.code, 1)

    def test_missing_file_exits_1(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "data", "results.json")
            # Do NOT create the file
            with self.assertRaises(SystemExit) as ctx:
                run_rebaseline(path, obj="beta", new_baseline="alpha")
            self.assertEqual(ctx.exception.code, 1)
