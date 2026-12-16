// A field's soil: which class it is, how sure we are, and where that came from.
//
// The idea: the map guesses, the farmer confirms, measurements overrule.
// Every value is kept with its source:
//
//   lab      soil sampling (markkartering): clay, humus, pH per sample point     sure
//   scan     sensor scan on a quad (SoilOptix, SOYL)                               sure on clay
//   dsm      Digitala åkermarkskartan (SLU/SGU), topsoil 0–20 cm, 20 m raster      fair
//   farmer   the farmer's own choice                                               fair on the main class
//   sgu      SGU's geological soil map, about 0.5 m down, not the topsoil          a fallback only
//   default  nothing known: lättlera, so the advice is neither the driest nor the wettest
//
// A field's soil looks like:
//   { class: 'lattlera', source: 'sgu', clayPct?, sandPct?, organicPct?, sampledYear?,
//     samples?, mix?: { lattlera: 0.7, mellanlera: 0.3 }, mapName?, history?: [...] }
// `class` is always a key in SOILS. The water model only reads it through
// soilHydraulics(), so finer numbers can take over later without touching it.

import { SOILS } from './crops.js';
import { projector } from './map.js';

export const DEFAULT_SOIL = 'lattlera';

export const SOURCES = {
  lab: { rank: 5, text: 'enligt markkartering' },
  scan: { rank: 4, text: 'enligt markskanning' },
  dsm: { rank: 3, text: 'enligt åkermarkskartan' },
  farmer: { rank: 2, text: 'din bedömning' },
  sgu: { rank: 1, text: 'kartans gissning' },
  default: { rank: 0, text: 'antagen, byt när du vet' },
};

const rank = (soil) => SOURCES[soil?.source]?.rank ?? -1;
const today = () => new Date().toISOString().slice(0, 10);

/** Any stored soil, old string or new object, as a soil object. Old strings were the farmer's choice. */
export function normalizeSoil(soil) {
  if (typeof soil === 'string') return { class: SOILS[soil] ? soil : DEFAULT_SOIL, source: SOILS[soil] ? 'farmer' : 'default' };
  if (soil && SOILS[soil.class]) return { ...soil, source: SOURCES[soil.source] ? soil.source : 'farmer' };
  return { class: DEFAULT_SOIL, source: 'default' };
}

/** What a soil looked like, for history. */
const snapshot = ({ history, ...rest }) => ({ ...rest, at: rest.at ?? today() });

/**
 * A new soil value arrives. The one from the better source wins; the other is
 * kept in history, so the app can show what the measurements say beside the
 * farmer's choice.
 */
export function mergeSoil(current, incoming) {
  const cur = normalizeSoil(current);
  const history = [...(cur.history ?? [])];
  const same = incoming.source === cur.source && incoming.class === cur.class;
  if (rank(incoming) >= rank(cur) && cur.source !== 'default' && !same) history.push(snapshot(cur));
  if (rank(incoming) >= rank(cur)) return { ...incoming, history };
  history.push(snapshot(incoming));
  return { ...cur, history };
}

/** The farmer picks a class. That always wins, and what was there goes to history. */
export function chooseSoil(current, cls) {
  const cur = normalizeSoil(current);
  const history = [...(cur.history ?? [])];
  if (cur.source !== 'default' && !(cur.source === 'farmer' && cur.class === cls)) history.push(snapshot(cur));
  return { class: cls, source: 'farmer', history };
}

/** "Vet inte": the middle class, marked so the app can remind about it. */
export function unknownSoil(current) {
  const cur = normalizeSoil(current);
  const history = [...(cur.history ?? [])];
  if (current && cur.source !== 'default') history.push(snapshot(cur));
  return { class: DEFAULT_SOIL, source: 'default', history };
}

/** Field capacity and wilting point for the water balance. Clay, sand and humus will refine this later (Saxton & Rawls 2006). */
export function soilHydraulics(soil) {
  return SOILS[normalizeSoil(soil).class];
}

/** "Lättlera · din bedömning" */
export function soilText(soil) {
  const s = normalizeSoil(soil);
  const year = s.sampledYear && (s.source === 'lab' || s.source === 'scan') ? ` ${s.sampledYear}` : '';
  return `${SOILS[s.class].name} · ${SOURCES[s.source].text}${year}`;
}

/** The best measured or mapped value in history that disagrees with the farmer's choice, if any. */
export function otherOpinion(soil) {
  const s = normalizeSoil(soil);
  if (s.source !== 'farmer') return null;
  const best = (s.history ?? []).filter((h) => h.source !== 'farmer' && h.source !== 'default' && h.class !== s.class)
    .sort((a, b) => rank(b) - rank(a))[0];
  return best ? { ...best, text: `${SOILS[best.class].name} (${SOURCES[best.source].text})` } : null;
}

// --- SGU's soil map --------------------------------------------------------
//
// SGU's jordartskarta 1:25 000–1:100 000, grundlager. Open (CC0) and answers
// the browser directly (CORS). It describes the deposit about half a metre
// down, by how it formed, so it is only a first guess at the topsoil.

const SGU_URL = 'https://maps3.sgu.se/geoserver/jord/ows';
const SGU_LAYER = 'SE.GOV.SGU.JORD.GRUNDLAGER.25K';
export const SGU_CREDIT = 'SGU, jordartskartan (CC0)';

/** SGU's name of a deposit -> the nearest topsoil class. Rough on purpose; null when it does not say. */
export function classFromSguName(name) {
  const n = String(name || '').toLowerCase();
  if (!n) return null;
  if (/torv|gyttja|kärr|mosse|organisk/.test(n)) return 'mull';
  // Which SGU clay names match which arable class is a first guess and should be
  // checked against SGU's classification: "grov" read as the lighter clays,
  // everything else called lera as the middle class.
  if (/grovlera|lerig/.test(n)) return 'lattlera';
  if (/lera/.test(n)) return 'mellanlera';
  if (/silt|mo\b|finsand|mjäla/.test(n)) return 'mo';
  if (/sand|grus|isälv/.test(n)) return 'sand';
  if (/morän/.test(n)) return 'mo';                 // sandy-silty till, the common kind in the south
  return null;
}

async function sguAt(lat, lon) {
  const d = 0.0004;
  const params = new URLSearchParams({
    SERVICE: 'WMS', VERSION: '1.1.1', REQUEST: 'GetFeatureInfo', LAYERS: SGU_LAYER, QUERY_LAYERS: SGU_LAYER,
    SRS: 'EPSG:4326', BBOX: [lon - d, lat - d, lon + d, lat + d].map((v) => v.toFixed(6)).join(','),
    WIDTH: '101', HEIGHT: '101', X: '50', Y: '50', INFO_FORMAT: 'application/json', STYLES: '',
  });
  const res = await fetch(`${SGU_URL}?${params}`);
  if (!res.ok) throw new Error(String(res.status));
  const data = await res.json();
  return data.features?.[0]?.properties?.Jordart ?? null;
}

/** A handful of points spread inside a field: the centre and halfway out to the corners. */
function samplePoints(polygon, max = 5) {
  const pr = projector(polygon[0][0], polygon[0][1]);
  const pts = polygon.map(pr.toXY);
  const c = pts.reduce((a, p) => [a[0] + p[0] / pts.length, a[1] + p[1] / pts.length], [0, 0]);
  const step = Math.max(1, Math.floor(pts.length / (max - 1)));
  const out = [c];
  for (let i = 0; i < pts.length && out.length < max; i += step) out.push([(c[0] + pts[i][0]) / 2, (c[1] + pts[i][1]) / 2]);
  return out.map(pr.toLatLon);
}

/**
 * SGU's guess for a field, as a soil value with source 'sgu', or null.
 * A few points are asked so a field across two deposits gets a mix.
 */
export async function soilFromSgu(polygon) {
  if (!Array.isArray(polygon) || polygon.length < 3) return null;
  const names = await Promise.all(samplePoints(polygon).map(([lat, lon]) => sguAt(lat, lon).catch(() => null)));
  const classes = names.map(classFromSguName).filter(Boolean);
  if (!classes.length) return null;
  const mix = {};
  for (const c of classes) mix[c] = (mix[c] || 0) + 1 / classes.length;
  const top = Object.entries(mix).sort((a, b) => b[1] - a[1])[0][0];
  const mapNames = [...new Set(names.filter(Boolean))];
  return {
    class: top, source: 'sgu', samples: classes.length, at: today(), mapName: mapNames.join(', '),
    ...(Object.keys(mix).length > 1 ? { mix: Object.fromEntries(Object.entries(mix).map(([k, v]) => [k, Math.round(v * 100) / 100])) } : {}),
  };
}
