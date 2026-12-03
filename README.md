# 🎃 Haunted Signal Lab

Can a wok summon better WiFi? Haunted Signal Lab tests household metal objects as DIY WiFi signal boosters and shows the results on a spooky "ghost meter" dashboard.

**Live demo:** https://haunted-signal-lab.vercel.app/

## What it does

- **Collector** (`collector/`): a Python command-line tool that reads WiFi signal strength from Windows every 2 seconds and saves it as JSON.
- **Dashboard** (`dashboard/`): a static web page with a leaderboard, an animated ghost meter and a short science section.

The ghost meter has two modes:

| Mode | When | What it shows |
| --- | --- | --- |
| 🔁 REPLAY | No collector running, such as on the hosted site | Recorded readings for the object you pick, compared with that night's baseline |
| 👻 LIVE | Served by the collector on your own PC | Your WiFi adapter's signal right now |

## Results

Each object was placed at a USB WiFi adapter on 5 GHz and measured in three 30-second rounds (45 samples). Gain is the object's average signal minus the average for the empty setup on the same night.

| Object | Average RSSI | Same-night baseline | Gain |
| --- | --- | --- | --- |
| Strainer | −43.02 dBm | −48.29 dBm | +5.27 dB |
| Wok | −45.13 dBm | −48.29 dBm | +3.16 dB |
| Metal tin | −39.44 dBm | −42.07 dBm | +2.63 dB |

**There is no confident winner.** The empty setup itself shifted by 6.2 dB between the two nights, which is more than any gain we measured. The strainer and wok were tested on the first night and the metal tin on the second. Reflection off the metal is a likely explanation for the gains, but this experiment doesn't prove it.

## Run it

You need Windows and Python 3.11 or newer. There is nothing to install with pip.

```powershell
git clone https://github.com/Paavan06/haunted-signal-lab.git
cd haunted-signal-lab
py collector/collector.py serve
```

Open http://127.0.0.1:8765/. Press Ctrl+C to stop the server.

The collector looks for an adapter called `Wi-Fi 3`. If yours has a different name, find it with `netsh wlan show interfaces` and pass it before the command:

```powershell
py collector/collector.py --adapter "Wi-Fi" serve
```

### Measure your own objects

Measure the empty setup first, then each object. This updates the JSON files in `dashboard/data/`, and re-running an object replaces its earlier readings.

```powershell
py collector/collector.py test --object baseline --seconds 30 --repeat 3
py collector/collector.py test --object wok --seconds 30 --repeat 3
```

If you measure on another day, record a new baseline under a different name and compare against it with `--baseline <name>`.

### Run the tests

```powershell
py -m unittest discover -s collector
```

## Deploy

The dashboard is plain HTML, CSS and JavaScript with no build step. Import the repo into Vercel and keep the default settings; `vercel.json` points it at `dashboard/`.

## Privacy

The collector never saves or displays your network name (SSID), BSSID or MAC address. The dashboard also strips those fields from any data it loads.

## Built with Kiro

The project was built from specs in [Kiro](https://kiro.dev). Each one has requirements, a design and a task list:

- [`wifi-signal-collector`](.kiro/specs/wifi-signal-collector/): the collector
- [`wifi-signal-collector-fixes`](.kiro/specs/wifi-signal-collector-fixes/): follow-up bug fixes, each with a test
- [`dashboard`](.kiro/specs/dashboard/): this dashboard

The [steering file](.kiro/steering/product.md) holds the project-wide rules, including the privacy rule and "spooky tone, accurate science". Claude Code was used for browser testing, small dashboard fixes and this README.

## License

[MIT](LICENSE)
