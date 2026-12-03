'use strict';

// Plain (non-module) script: all functions live in global script scope.
// Never use innerHTML for dynamic data; set styles via element.style / SVG attributes only (CSP).

var PRIVACY_KEYS = ['ssid', 'bssid', 'mac', 'physical_address'];

function isPlainObject(value) {
  if (value === null || typeof value !== 'object') return false;
  var proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

// Returns a new object without privacy keys (case-insensitive exact match).
// Recurses into nested plain objects and arrays; never mutates the input.
function sanitise(obj) {
  if (Array.isArray(obj)) {
    return obj.map(sanitise);
  }
  if (!isPlainObject(obj)) {
    return obj;
  }
  var out = {};
  Object.keys(obj).forEach(function (key) {
    if (PRIVACY_KEYS.indexOf(key.toLowerCase()) !== -1) return;
    // defineProperty so an own "__proto__" key from JSON.parse stays a plain property
    Object.defineProperty(out, key, {
      value: sanitise(obj[key]),
      enumerable: true,
      writable: true,
      configurable: true
    });
  });
  return out;
}

// Fetches one JSON array file; throws an Error naming the file on any failure.
async function fetchArray(url) {
  var response;
  try {
    response = await fetch(url);
  } catch (err) {
    throw new Error('Failed to load ' + url + ': network error');
  }
  if (response.status !== 200) {
    throw new Error('Failed to load ' + url + ': HTTP ' + response.status);
  }
  var body;
  try {
    body = await response.json();
  } catch (err) {
    throw new Error('Failed to load ' + url + ': invalid JSON');
  }
  if (!Array.isArray(body)) {
    throw new Error('Failed to load ' + url + ': expected a JSON array');
  }
  return body;
}

// Loads results and readings in parallel; every element is passed through sanitise().
async function loadAll() {
  var loaded = await Promise.all([
    fetchArray('data/results.json'),
    fetchArray('data/readings.json')
  ]);
  return {
    results: loaded[0].map(sanitise),
    readings: loaded[1].map(sanitise)
  };
}

function isFiniteNumber(value) {
  return typeof value === 'number' && isFinite(value);
}

// Returns a new array of non-baseline entries sorted by gain_db descending.
// Null / non-numeric gain_db sorts last. Does not mutate the input.
function rankObjects(results) {
  return results
    .filter(function (entry) {
      return !(typeof entry.object === 'string' && entry.object.startsWith('baseline'));
    })
    .map(function (entry, index) {
      return { entry: entry, index: index };
    })
    .sort(function (a, b) {
      var aOk = isFiniteNumber(a.entry.gain_db);
      var bOk = isFiniteNumber(b.entry.gain_db);
      if (aOk && bOk) {
        if (a.entry.gain_db !== b.entry.gain_db) return b.entry.gain_db - a.entry.gain_db;
        return a.index - b.index;
      }
      if (aOk) return -1;
      if (bOk) return 1;
      return a.index - b.index;
    })
    .map(function (wrapper) {
      return wrapper.entry;
    });
}

// Display-only name mapping; data files keep the original name.
function displayName(name) {
  return name === 'tin' ? 'metal tin' : name;
}

// "+3.16 dB" / "−2.63 dB" (U+2212) / "0.00 dB"; "n/a" when not a finite number.
function formatGain(value) {
  if (!isFiniteNumber(value)) return 'n/a';
  var fixed = Math.abs(value).toFixed(2);
  if (value > 0 && fixed !== '0.00') return '+' + fixed + ' dB';
  if (value < 0 && fixed !== '0.00') return '\u2212' + fixed + ' dB';
  return fixed + ' dB';
}

function formatRssi(value) {
  return isFiniteNumber(value) ? value.toFixed(2) : 'n/a';
}

function makeEl(tag, className, text) {
  var el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}

// Renders ranked non-baseline entries into container using DOM APIs only (no innerHTML).
function renderLeaderboard(results, container) {
  while (container.firstChild) {
    container.removeChild(container.firstChild);
  }

  var ranked = rankObjects(results);
  if (ranked.length === 0) {
    container.appendChild(makeEl('p', 'leaderboard-empty', 'No contestants found'));
    return;
  }

  var list = makeEl('ol', 'leaderboard-list');
  ranked.forEach(function (entry) {
    var baselineName = typeof entry.baseline === 'string' && entry.baseline ? entry.baseline : 'baseline';
    var baselineEntry = null;
    for (var i = 0; i < results.length; i++) {
      if (results[i].object === baselineName) {
        baselineEntry = results[i];
        break;
      }
    }
    var baselineRssi = baselineEntry ? baselineEntry.avg_rssi : undefined;

    var row = makeEl('li', 'leaderboard-row');
    row.appendChild(makeEl('span', 'lb-name', displayName(entry.object)));
    row.appendChild(makeEl('span', 'lb-gain', formatGain(entry.gain_db)));
    row.appendChild(makeEl('span', 'lb-rssi', 'Avg RSSI: ' + formatRssi(entry.avg_rssi)));
    row.appendChild(makeEl('span', 'lb-baseline-rssi', 'Baseline Avg RSSI: ' + formatRssi(baselineRssi)));
    row.appendChild(makeEl('span', 'lb-baseline-name', 'Baseline: ' + displayName(baselineName)));
    if (entry.baseline === 'baseline-end') {
      row.appendChild(makeEl('span', 'lb-alt-baseline', 'alt baseline'));
    }
    list.appendChild(row);
  });
  container.appendChild(list);
}

// Ghost meter geometry (SVG viewBox is about "0 0 200 125").
var METER_CX = 100;
var METER_CY = 100;
var METER_RADIUS = 80;

// Returns an SVG path for a semicircular arc starting at the left end (cx - r, cy)
// and sweeping clockwise over the top by fraction * 180 degrees.
// fraction is clamped to [0, 1] (non-finite -> 0). fraction 0 gives a zero-length path.
function buildMeterPath(fraction, radiusPx) {
  var f = isFiniteNumber(fraction) ? Math.max(0, Math.min(1, fraction)) : 0;
  var r = radiusPx;
  var startX = METER_CX - r;
  var startY = METER_CY;
  var start = 'M ' + startX.toFixed(2) + ' ' + startY.toFixed(2);
  if (f === 0) return start;
  var theta = f * Math.PI;
  var endX = METER_CX - r * Math.cos(theta);
  var endY = METER_CY - r * Math.sin(theta);
  return start + ' A ' + r.toFixed(2) + ' ' + r.toFixed(2) + ' 0 0 1 ' +
    endX.toFixed(2) + ' ' + endY.toFixed(2);
}

// Ghost meter element references, filled by mountGhostMeter.
var meterEls = {};

var SVG_NS = 'http://www.w3.org/2000/svg';

function makeSvgEl(tag, attrs) {
  var el = document.createElementNS(SVG_NS, tag);
  Object.keys(attrs || {}).forEach(function (key) {
    el.setAttribute(key, attrs[key]);
  });
  return el;
}

// Sets the three scale labels: 'replay' (dB gain) or 'live' (dBm RSSI).
function setMeterScale(mode) {
  if (!meterEls.scaleLeft) return;
  if (mode === 'live') {
    meterEls.scaleLeft.textContent = '\u221280 dBm';
    meterEls.scaleMid.textContent = '';
    meterEls.scaleRight.textContent = '\u221230 dBm';
  } else {
    meterEls.scaleLeft.textContent = '\u221210 dB';
    meterEls.scaleMid.textContent = '0';
    meterEls.scaleRight.textContent = '+10 dB';
  }
}

// Shows/hides the "No signal data" placeholder (and hides the readouts while shown).
function showNoSignal(show) {
  if (!meterEls.noSignal) return;
  meterEls.noSignal.hidden = !show;
  meterEls.readouts.hidden = !!show;
}

function setSelectEnabled(enabled) {
  if (meterEls.select) meterEls.select.disabled = !enabled;
  if (meterEls.liveHint) meterEls.liveHint.hidden = !!enabled;
}

// Builds the ghost meter UI inside container. onSelect(name) is called with the
// data name of the chosen object on select change.
function mountGhostMeter(container, results, onSelect) {
  while (container.firstChild) {
    container.removeChild(container.firstChild);
  }

  var wrap = makeEl('div', 'ghost-meter');

  var label = makeEl('label', 'ghost-meter-label', 'Object');
  var select = makeEl('select', 'ghost-meter-select');
  select.id = 'ghost-meter-object';
  label.htmlFor = select.id;
  rankObjects(results).forEach(function (entry) {
    var option = document.createElement('option');
    option.value = entry.object;
    option.textContent = displayName(entry.object);
    select.appendChild(option);
  });
  select.addEventListener('change', function () {
    if (typeof onSelect === 'function') onSelect(select.value);
  });
  wrap.appendChild(label);
  wrap.appendChild(select);

  var liveHint = makeEl('p', 'ghost-meter-hint',
    'Live mode: showing the WiFi adapter’s signal right now. Recorded objects can be picked in replay mode.');
  liveHint.hidden = true;
  wrap.appendChild(liveHint);

  var svg = makeSvgEl('svg', { viewBox: '0 0 200 125', 'class': 'ghost-meter-svg' });
  var track = makeSvgEl('path', {
    d: buildMeterPath(1, METER_RADIUS),
    fill: 'none',
    stroke: '#2a2a3a',
    'stroke-width': '12',
    'stroke-linecap': 'round',
    'class': 'ghost-meter-track'
  });
  var arc = makeSvgEl('path', {
    d: buildMeterPath(0, METER_RADIUS),
    fill: 'none',
    stroke: '#7CFC9A',
    'stroke-width': '12',
    'stroke-linecap': 'round',
    'class': 'ghost-meter-arc'
  });
  svg.appendChild(track);
  svg.appendChild(arc);

  function scaleText(x, y, cls) {
    var t = makeSvgEl('text', {
      x: String(x),
      y: String(y),
      'text-anchor': 'middle',
      'font-size': '10',
      fill: '#9a9ab0',
      'class': cls
    });
    svg.appendChild(t);
    return t;
  }
  var scaleLeft = scaleText(METER_CX - METER_RADIUS, METER_CY + 15, 'ghost-meter-scale');
  var scaleMid = scaleText(METER_CX, METER_CY - METER_RADIUS - 10, 'ghost-meter-scale');
  var scaleRight = scaleText(METER_CX + METER_RADIUS, METER_CY + 15, 'ghost-meter-scale');
  wrap.appendChild(svg);

  var readouts = makeEl('div', 'ghost-meter-readouts');
  var rssi = makeEl('span', 'meter-rssi', 'n/a');
  var relative = makeEl('span', 'meter-relative', '');
  var band = makeEl('span', 'meter-band', '');
  var channel = makeEl('span', 'meter-channel', '');
  readouts.appendChild(rssi);
  readouts.appendChild(relative);
  readouts.appendChild(band);
  readouts.appendChild(channel);
  wrap.appendChild(readouts);

  var noSignal = makeEl('p', 'ghost-meter-no-signal', 'No signal data');
  noSignal.hidden = true;
  wrap.appendChild(noSignal);

  container.appendChild(wrap);

  meterEls = {
    select: select,
    liveHint: liveHint,
    svg: svg,
    track: track,
    arc: arc,
    scaleLeft: scaleLeft,
    scaleMid: scaleMid,
    scaleRight: scaleRight,
    readouts: readouts,
    rssi: rssi,
    relative: relative,
    band: band,
    channel: channel,
    noSignal: noSignal
  };
  setMeterScale('replay');
  return meterEls;
}

function clamp(value, lo, hi) {
  return Math.max(lo, Math.min(hi, value));
}

// Replay: relative dB vs baseline, -10..+10 dB maps to 0..1.
function replayFraction(relDb) {
  return clamp((relDb + 10) / 20, 0, 1);
}

// Live: raw RSSI, -80..-30 dBm maps to 0..1.
function liveFraction(rssi) {
  return clamp((rssi + 80) / 50, 0, 1);
}

function meterColour(fraction) {
  return 'hsl(' + (10 + fraction * 110) + ', 90%, 55%)';
}

function formatRssiReadout(rssi) {
  return isFiniteNumber(rssi) ? Math.round(rssi) + ' dBm' : 'n/a';
}

function formatChannel(reading) {
  return reading && isFiniteNumber(reading.channel) ? 'Ch ' + reading.channel : '';
}

function setReadoutText(el, value) {
  if (el) el.textContent = value === null || value === undefined ? '' : String(value);
}

function drawMeterArc(fraction) {
  if (!meterEls.arc) return;
  meterEls.arc.setAttribute('d', buildMeterPath(fraction, METER_RADIUS));
  meterEls.arc.setAttribute('stroke', meterColour(fraction));
}

// Replay mode: arc shows RSSI relative to the baseline average (never signal%).
function updateDisplay(reading, baselineAvgRssi) {
  var rssi = reading ? reading.rssi : undefined;
  var haveBaseline = isFiniteNumber(baselineAvgRssi) && isFiniteNumber(rssi);
  var fraction = 0.5;
  if (haveBaseline) {
    var relDb = rssi - baselineAvgRssi;
    fraction = replayFraction(relDb);
    var fixed = Math.abs(relDb).toFixed(1);
    var sign = '';
    if (fixed !== '0.0') sign = relDb < 0 ? '\u2212' : '+';
    setReadoutText(meterEls.relative, sign + fixed + ' dB');
    if (meterEls.relative) meterEls.relative.hidden = false;
  } else if (meterEls.relative) {
    meterEls.relative.textContent = '';
    meterEls.relative.hidden = true;
  }
  drawMeterArc(fraction);
  setReadoutText(meterEls.rssi, formatRssiReadout(rssi));
  setReadoutText(meterEls.band, reading ? reading.band : '');
  setReadoutText(meterEls.channel, formatChannel(reading));
}

// Live mode: arc driven by raw RSSI; no relative readout.
function updateDisplayLive(reading) {
  var rssi = reading ? reading.rssi : undefined;
  var fraction = isFiniteNumber(rssi) ? liveFraction(rssi) : 0;
  setMeterScale('live');
  drawMeterArc(fraction);
  if (meterEls.relative) {
    meterEls.relative.textContent = '';
    meterEls.relative.hidden = true;
  }
  setReadoutText(meterEls.rssi, formatRssiReadout(rssi));
  setReadoutText(meterEls.band, reading ? reading.band : '');
  setReadoutText(meterEls.channel, formatChannel(reading));
}

// Replay / live loop state. startLive sets liveStopped = false when it begins.
var replayTimer = null;
var replayIndex = 0;
var liveStopped = false;

// Stops replay interval and signals the live loop to exit.
function stopMeter() {
  if (replayTimer !== null) {
    clearInterval(replayTimer);
    replayTimer = null;
  }
  liveStopped = true;
}

// Returns readings whose object equals objectName.
function readingsFor(readings, objectName) {
  if (!Array.isArray(readings)) return [];
  return readings.filter(function (r) {
    return r && r.object === objectName;
  });
}

// Returns avg_rssi of the baseline entry named by the object's `baseline` field
// (default "baseline"), or null if the entry is missing.
function baselineAvgFor(results, objectName) {
  if (!Array.isArray(results)) return null;
  var obj = null;
  for (var i = 0; i < results.length; i++) {
    if (results[i] && results[i].object === objectName) {
      obj = results[i];
      break;
    }
  }
  var baselineName = obj && typeof obj.baseline === 'string' && obj.baseline ? obj.baseline : 'baseline';
  for (var j = 0; j < results.length; j++) {
    if (results[j] && results[j].object === baselineName) {
      return isFiniteNumber(results[j].avg_rssi) ? results[j].avg_rssi : null;
    }
  }
  return null;
}

// Cycles through readings every 500 ms, driving updateDisplay (task 6.3).
function startReplay(readings, baselineAvgRssi) {
  stopMeter();
  setMeterScale('replay');
  if (!Array.isArray(readings) || readings.length === 0) {
    showNoSignal(true);
    return;
  }
  showNoSignal(false);
  replayIndex = 0;
  if (typeof updateDisplay === 'function') {
    updateDisplay(readings[0], baselineAvgRssi);
  }
  replayTimer = setInterval(function () {
    replayIndex = (replayIndex + 1) % readings.length;
    if (typeof updateDisplay === 'function') {
      updateDisplay(readings[replayIndex], baselineAvgRssi);
    }
  }, 500);
}

// True when data is an object with rssi (finite number), signal (number),
// band (string) and channel (number).
function isValidLiveReading(data) {
  return data !== null && typeof data === 'object' && !Array.isArray(data) &&
    isFiniteNumber(data.rssi) &&
    isFiniteNumber(data.signal) &&
    typeof data.band === 'string' &&
    isFiniteNumber(data.channel);
}

// Same-origin GET /api/live. Resolves to { rssi, signal, band, channel } or null.
// Never throws or rejects; the whole request (including body) is bounded by timeoutMs.
function fetchLiveReading(timeoutMs) {
  return new Promise(function (resolve) {
    var settled = false;
    var timer = null;
    var controller = null;
    function finish(value) {
      if (settled) return;
      settled = true;
      if (timer !== null) clearTimeout(timer);
      resolve(value);
    }
    try {
      controller = typeof AbortController === 'function' ? new AbortController() : null;
      var ms = isFiniteNumber(timeoutMs) && timeoutMs > 0 ? timeoutMs : 2000;
      timer = setTimeout(function () {
        try {
          if (controller) controller.abort();
        } catch (e) { /* ignore */ }
        finish(null);
      }, ms);
      var options = { method: 'GET', cache: 'no-store' };
      if (controller) options.signal = controller.signal;
      Promise.resolve(fetch('/api/live', options))
        .then(function (response) {
          if (!response || response.status !== 200) return null;
          return response.json();
        })
        .then(function (data) {
          if (!isValidLiveReading(data)) return null;
          var clean = sanitise(data);
          return {
            rssi: clean.rssi,
            signal: clean.signal,
            band: clean.band,
            channel: clean.channel
          };
        })
        .then(finish, function () { finish(null); });
    } catch (err) {
      finish(null);
    }
  });
}

// Returns a LiveReading or null; never rejects.
function probeLive(timeoutMs) {
  return fetchLiveReading(timeoutMs);
}

function sleep(ms) {
  return new Promise(function (resolve) {
    setTimeout(resolve, ms);
  });
}

var LIVE_MAX_FAILURES = 3;
var LIVE_POLL_GAP_MS = 1000;
var liveRunToken = 0;

// Live mode: sequential async loop (no setInterval, no concurrent requests).
// pollFn() resolves a LiveReading or null and never throws. After 3 consecutive
// failures the loop stops, re-enables the selector and calls onFallback().
// stopMeter() (liveStopped) or a newer startLive call (stale token) ends the loop.
async function startLive(pollFn, onFallback) {
  stopMeter();
  liveStopped = false;
  liveRunToken += 1;
  var token = liveRunToken;
  setMeterScale('live');
  setSelectEnabled(false);

  var failCount = 0;
  function active() {
    return !liveStopped && token === liveRunToken;
  }

  // Wait first: the startup probe has only just finished.
  while (active()) {
    await sleep(LIVE_POLL_GAP_MS);
    if (!active()) return;

    var reading = null;
    try {
      reading = await pollFn();
    } catch (err) {
      reading = null;
    }
    if (!active()) return;

    if (isValidLiveReading(reading)) {
      updateDisplayLive(reading);
      failCount = 0;
    } else {
      failCount += 1;
      if (failCount >= LIVE_MAX_FAILURES) {
        liveStopped = true;
        setSelectEnabled(true);
        if (typeof onFallback === 'function') onFallback();
        return;
      }
    }
  }
}

// Current display mode: 'live' | 'replay'. setMode is the only writer.
var currentMode = 'replay';

// Single place that sets the mode and the badge text, so exactly one mode is active.
function setMode(mode) {
  currentMode = mode === 'live' ? 'live' : 'replay';
  var badge = document.getElementById('mode-badge');
  if (badge) {
    badge.textContent = currentMode === 'live' ? '\uD83D\uDC7B LIVE' : '\uD83D\uDD01 REPLAY';
  }
}

async function initPage() {
  var results;
  var readings;
  try {
    var loaded = await loadAll();
    results = loaded.results;
    readings = loaded.readings;
  } catch (err) {
    var banner = document.getElementById('error-banner');
    if (banner) {
      banner.textContent = 'The spirits have swallowed our data... the signal lab could not be loaded. ' +
        (err && err.message ? err.message : '');
      banner.classList.remove('hidden');
    }
    var main = document.getElementById('main-content');
    if (main) main.classList.add('hidden');
    return;
  }

  renderLeaderboard(results, document.getElementById('leaderboard-container'));

  var ranked = rankObjects(results);
  var defaultName = ranked.length > 0 ? ranked[0].object : null;

  function showReplayFor(name) {
    startReplay(readingsFor(readings, name), baselineAvgFor(results, name));
  }
  function selectedName() {
    return meterEls.select && meterEls.select.value ? meterEls.select.value : defaultName;
  }
  function onSelect(name) {
    if (currentMode === 'live') return;
    showReplayFor(name);
  }

  mountGhostMeter(document.getElementById('ghost-meter-container'), results, onSelect);

  var live = await probeLive(2000);
  if (live) {
    setMode('live');
    updateDisplayLive(live);
    startLive(function () { return fetchLiveReading(2000); }, function () {
      setMode('replay');
      showReplayFor(selectedName());
    });
  } else {
    setMode('replay');
    if (defaultName === null) {
      stopMeter();
      showNoSignal(true);
    } else {
      showReplayFor(defaultName);
    }
  }
}

document.addEventListener('DOMContentLoaded', function () {
  initPage();
});
