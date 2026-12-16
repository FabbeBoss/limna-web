// The link to LIMNA's API (api/ in this repo): the buoy's real readings and the
// farm's irrigation log on a server instead of only in this browser.
//
// Everything here is optional. When no API answers, the app works exactly as the
// demo always has: readings from the simulator, the log in the browser.
//
// Address: http://localhost:8000 when the app itself runs on localhost and
// https://api.limna.se on limna.se. Settings can change it; the choice is kept in
// this browser.
//
// Anyone may read the buoy. The farm and its log need a key, typed in under
// Settings. Without one the log stays in this browser, so visitors to the demo
// never see or change each other's.

const URL_KEY = 'limna.api.url';
const KEY_KEY = 'limna.api.key';
const TIMEOUT_MS = 5000;
const BUOY_EVERY_MS = 60000;   // the buoy sends about once a minute
const RETRY_MS = 30000;        // without an answer, try again at most this often
export const HISTORY_HOURS = 24;
const HISTORY_EVERY = '5m';       // means over 5 minutes: smooth, but a new point shows within minutes

const isLocal = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);

const isPublic = ['limna.se', 'www.limna.se'].includes(location.hostname);

let base = readUrl();
let key = readKey();
let status = base ? 'unknown' : 'off';   // off | unknown | online | offline
let lastError = '';
let buoy = null;                         // { buoyId, reading, history, fetchedAt }
let buoyTimer = null;
let buoyFor = null;                      // { id, onChange }: what the polling was last started for
let reported = null;                     // the status the app was last told about
let lastTry = 0;
let queue = Promise.resolve();           // writes go out one at a time, in order

function readUrl() {
  try {
    const saved = localStorage.getItem(URL_KEY);
    if (saved !== null) return saved;
  } catch {
    // Blocked storage: use the default.
  }
  if (isPublic) return 'https://api.limna.se';
  return isLocal ? 'http://localhost:8000' : '';
}

function readKey() {
  try {
    return localStorage.getItem(KEY_KEY) || '';
  } catch {
    return '';
  }
}

/** Change the key to the farm ('' = look only). */
export function setApiKey(value) {
  key = value.trim();
  lastError = '';
  try {
    localStorage.setItem(KEY_KEY, key);
  } catch {
    // Kept for this visit only.
  }
}

export function apiState() {
  return { url: base, status, error: lastError, buoy, hasKey: Boolean(key) };
}

/** Change the address ('' turns the API off). */
export function setApiUrl(url, onChange) {
  base = url.trim().replace(/\/+$/, '');
  try {
    localStorage.setItem(URL_KEY, base);
  } catch {
    // Kept for this visit only.
  }
  status = base ? 'unknown' : 'off';
  lastError = '';
  buoy = null;
  lastTry = 0;
  if (buoyFor) startBuoy(buoyFor.id, onChange, { now: true });
  onChange();
}

async function call(path, options = {}) {
  if (!base) throw new Error('no api');
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const res = await fetch(`${base}${path}`, {
      ...options,
      headers: {
        ...(options.body ? { 'Content-Type': 'application/json' } : {}),
        ...(path.startsWith('/api/farms/') ? { Authorization: `Bearer ${key}` } : {}),
      },
      signal: controller.signal,
    });
    if (res.status >= 500) throw new Error(`Servern svarade ${res.status}.`);
    status = 'online';
    if (path.startsWith('/api/farms/')) lastError = '';   // a buoy reading must not hide a wrong key
    if (res.status === 404) return { notFound: true };
    if (!res.ok) {
      // The server is there but refused this one (bad data): not an outage.
      const err = new Error(res.status === 401 ? 'Nyckeln är fel.' : `Servern tog inte emot det (${res.status}).`);
      err.refused = true;
      lastError = err.message;
      throw err;
    }
    return res.status === 204 ? null : await res.json();
  } catch (err) {
    if (!err.refused) {
      status = 'offline';
      lastError = err.name === 'AbortError' || err instanceof TypeError ? 'Ingen kontakt med servern.' : err.message;
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

// --- Field blocks ------------------------------------------------------------

/** Jordbruksverket's field blocks around a point, through the server (the source has no CORS). */
export function fetchBlocks(lat, lon, radius) {
  return call(`/api/blocks?lat=${lat.toFixed(5)}&lon=${lon.toFixed(5)}&radius=${Math.round(radius)}`);
}

// --- The buoy --------------------------------------------------------------

/** Fetch the buoy's latest reading now and then every minute. Calls onChange when it changes. */
export function startBuoy(buoyId, onChange, { now = false } = {}) {
  buoyFor = { id: buoyId, onChange };
  clearInterval(buoyTimer);
  if (!base || !buoyId) return;
  const tick = async () => {
    if (status === 'offline' && Date.now() - lastTry < RETRY_MS) return;
    lastTry = Date.now();
    const before = JSON.stringify(buoy);
    try {
      const id = encodeURIComponent(buoyId);
      const r = await call(`/api/buoys/${id}/latest`);
      const h = await call(`/api/buoys/${id}/readings?hours=${HISTORY_HOURS}&every=${HISTORY_EVERY}`);
      buoy = {
        buoyId,
        reading: r.notFound ? null : r.reading,
        history: h.notFound ? [] : h.readings,
        fetchedAt: Date.now(),
      };
    } catch {
      // Keep the last reading we had; status says it is old.
    }
    // Compare with what the app was last told, not with the status before this tick:
    // a failed save in between may already have marked the server as away.
    if (JSON.stringify(buoy) !== before || status !== reported) {
      reported = status;
      onChange();
    }
  };
  buoyTimer = setInterval(tick, BUOY_EVERY_MS);
  if (now || !buoy) tick();
}

// --- The irrigation log ---------------------------------------------------------

/**
 * Bring this browser's log and the server's together: entries only on the server
 * are added here, entries only here are sent up (logged while offline).
 * Returns the merged log, or null when the server could not be reached.
 */
export async function syncLog(config, log) {
  if (!base || !key) return null;
  const farmId = encodeURIComponent(config.farm.id);
  try {
    // The farm as set up in this browser goes first, so the server knows every field
    // an irrigation can be logged on (fields added before the server was there too).
    await call(`/api/farms/${farmId}`, { method: 'PUT', body: JSON.stringify(config) });
    // Undos made while the server was away go before anything is read back.
    await sendUndos(farmId);
    const r = await call(`/api/farms/${farmId}/irrigations`);
    const undone = readUndone();
    const server = new Map(r.irrigations.map((e) => [e.id, e]));
    const here = new Set(log.map((e) => e.id));
    const merged = [...log, ...r.irrigations.filter((e) => !here.has(e.id) && !undone.has(e.id))];
    // Pretend the server's entries were already sent, so only the missing ones go up.
    if (log.some((e) => !server.has(e.id))) pushChanges(config, log.filter((e) => server.has(e.id)), log, false);
    return merged;
  } catch {
    return null;
  }
}

/**
 * Send what changed between two versions of the log: new entries are posted,
 * removed ones deleted. The farm goes first when it changed, so a new field is
 * known before an irrigation on it arrives. Fire and forget: the app never waits.
 */
export function pushChanges(config, oldLog, newLog, configChanged) {
  if (!base || !key) return;
  const farmId = encodeURIComponent(config.farm.id);
  const before = new Set(oldLog.map((e) => e.id));
  const after = new Set(newLog.map((e) => e.id));
  const added = newLog.filter((e) => !before.has(e.id));
  const removed = oldLog.filter((e) => !after.has(e.id));
  if (!added.length && !removed.length && !configChanged) return;
  // Remember undos at once: if the server is away, they must not come back with the next sync.
  if (removed.length) writeUndone(new Set([...readUndone(), ...removed.map((e) => e.id)]));
  const farm = JSON.stringify(config);
  queue = queue.then(async () => {
    try {
      if (configChanged) await call(`/api/farms/${farmId}`, { method: 'PUT', body: farm });
      for (const e of added) {
        try {
          await call(`/api/farms/${farmId}/irrigations`, { method: 'POST', body: JSON.stringify(toApi(e)) });
        } catch (err) {
          if (!err.refused) throw err;   // one bad entry must not hold back the rest
        }
      }
      await sendUndos(farmId);
    } catch {
      // Offline: the browser still has the log, and syncLog sends it next time.
    }
  });
}

/** Undos the server has not confirmed yet, kept in this browser. */
const UNDONE_KEY = 'limna.api.undone';

function readUndone() {
  try {
    return new Set(JSON.parse(localStorage.getItem(UNDONE_KEY) || '[]'));
  } catch {
    return new Set();
  }
}

function writeUndone(ids) {
  try {
    localStorage.setItem(UNDONE_KEY, JSON.stringify([...ids]));
  } catch {
    // Kept only until the page closes.
  }
}

async function sendUndos(farmId) {
  for (const id of readUndone()) {
    // 404 means it was never there or is already gone: done either way.
    await call(`/api/farms/${farmId}/irrigations/${encodeURIComponent(id)}`, { method: 'DELETE' });
    const left = readUndone();
    left.delete(id);
    writeUndone(left);
  }
}

function toApi(e) {
  return {
    id: e.id, key: e.key, fieldId: e.fieldId, date: e.date, mm: e.mm,
    volumeM3: e.volumeM3, ts: e.ts, source: e.source === 'pump' ? 'pump' : 'manual',
  };
}
