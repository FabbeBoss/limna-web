import { classFromTexture } from '../js/crops.js';
import {
  normalizeSoil, mergeSoil, chooseSoil, unknownSoil, soilHydraulics, soilText, otherOpinion, classFromSguName,
} from '../js/soil.js';

const eq = (a, b) => {
  const [x, y] = [JSON.stringify(a), JSON.stringify(b)];
  if (x !== y) throw new Error(`${x} != ${y}`);
};
const noHistoryAt = (s) => ({ ...s, history: (s.history ?? []).map(({ at, ...h }) => h) });

export const texture_follows_the_swedish_classes = () => {
  eq(classFromTexture({ clayPct: 3, sandPct: 80 }), 'sand');
  eq(classFromTexture({ clayPct: 3, sandPct: 30 }), 'mo');
  eq(classFromTexture({ clayPct: 3 }), 'sand');
  eq(classFromTexture({ clayPct: 10 }), 'mo');          // lerig mo/sand: no class yet
  eq(classFromTexture({ clayPct: 15 }), 'lattlera');
  eq(classFromTexture({ clayPct: 24.9 }), 'lattlera');
  eq(classFromTexture({ clayPct: 25 }), 'mellanlera');
  eq(classFromTexture({ clayPct: 40 }), 'styvlera');
  eq(classFromTexture({ clayPct: 65 }), 'styvlera');    // mycket styv lera counts as styv lera for now
  eq(classFromTexture({ clayPct: 30, organicPct: 25 }), 'mull');
  eq(classFromTexture({}), null);
};

export const old_saved_soil_strings_still_load = () => {
  eq(normalizeSoil('mo'), { class: 'mo', source: 'farmer' });
  eq(normalizeSoil('okänd'), { class: 'lattlera', source: 'default' });
  eq(normalizeSoil(undefined), { class: 'lattlera', source: 'default' });
  eq(normalizeSoil({ class: 'sand', source: 'lab', clayPct: 3 }), { class: 'sand', source: 'lab', clayPct: 3 });
};

export const the_better_source_wins_and_the_other_is_kept = () => {
  const guess = { class: 'mellanlera', source: 'sgu', at: 'x' };
  // The map's guess replaces "don't know".
  eq(noHistoryAt(mergeSoil(unknownSoil(), guess)), { class: 'mellanlera', source: 'sgu', at: 'x', history: [] });
  // The farmer's choice is not replaced by the map, but the map is remembered.
  const farmer = chooseSoil('lattlera', 'lattlera');
  const merged = mergeSoil(farmer, guess);
  eq(merged.class, 'lattlera');
  eq(merged.history.map((h) => h.source), ['sgu']);
  eq(otherOpinion(merged).class, 'mellanlera');
  // Soil sampling overrules the farmer.
  const lab = mergeSoil(merged, { class: 'mellanlera', source: 'lab', clayPct: 27, sampledYear: 2023 });
  eq([lab.class, lab.source], ['mellanlera', 'lab']);
  eq(soilText(lab), 'Mellanlera · enligt markkartering 2023');
};

export const asking_the_map_again_does_not_pile_up_history = () => {
  const g = { class: 'mo', source: 'sgu' };
  eq(mergeSoil(mergeSoil(g, g), g).history.length, 0);
};

export const the_water_model_reads_the_class = () => {
  eq(soilHydraulics({ class: 'sand', source: 'farmer' }).fc, 0.12);
  eq(soilHydraulics('mellanlera').wp, 0.20);
  eq(soilText(unknownSoil()), 'Lättlera · antagen, byt när du vet');
};

export const sgu_names_map_to_a_topsoil_class = () => {
  eq(classFromSguName('Morängrovlera'), 'lattlera');
  eq(classFromSguName('Postglacial lera'), 'mellanlera');
  eq(classFromSguName('Glacial lera'), 'mellanlera');
  eq(classFromSguName('Kärrtorv'), 'mull');
  eq(classFromSguName('Postglacial sand'), 'sand');
  eq(classFromSguName('Isälvssediment, grus'), 'sand');
  eq(classFromSguName('Glacial silt'), 'mo');
  eq(classFromSguName('Sandig morän'), 'sand');
  eq(classFromSguName('Morän'), 'mo');
  eq(classFromSguName('Urberg'), null);
  eq(classFromSguName(''), null);
};

export const dont_know_keeps_what_the_map_said = () => {
  const u = unknownSoil({ class: 'mo', source: 'sgu' });
  eq([u.class, u.source, u.history.map((h) => h.source)], ['lattlera', 'default', ['sgu']]);
  eq(unknownSoil().history, []);
};
