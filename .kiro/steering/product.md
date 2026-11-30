# Haunted Signal Lab
A Halloween-themed app that tests household objects (wok, strainer, can
reflector, foil pumpkin, sealed tin) as DIY WiFi signal boosters, and
shows the results on a spooky "ghost meter" dashboard.

Stack:
- collector/: Python 3.11, standard library only (no pip installs), Windows 11.
- dashboard/: plain HTML, CSS and JavaScript, no build step, deployable to Vercel as static files.

Rules:
- Never store, print or display MAC address, BSSID or SSID.
- Keep code simple and readable; this is a hackathon project due in 4 days.
- Tone: spooky and playful in UI text, but explanations must be scientifically accurate.