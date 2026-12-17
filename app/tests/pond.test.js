import { pondStatusText } from '../js/model.js';
import { DEFAULT_CONFIG } from '../js/defaults.js';

const th = DEFAULT_CONFIG.thresholds;
const pond = { hMin: 0.5 };
const eq = (got, want) => { if (got !== want) throw new Error(`"${got}" ≠ "${want}"`); };

export const the_pond_badge_says_why_it_warns = () => {
  eq(pondStatusText('ok', { level: 2, usable: 900, capacity: 1000, daysLeft: Infinity }, pond, th), 'Gott om vatten');
  eq(pondStatusText('warn', { level: 2, usable: 500, capacity: 1000, daysLeft: 11.6 }, pond, th), 'Räcker ca 11 dygn');
  eq(pondStatusText('warn', { level: 2, usable: 250, capacity: 1000, daysLeft: 40 }, pond, th), 'Under en tredjedel kvar');
};

export const the_pond_badge_says_why_action_is_needed = () => {
  eq(pondStatusText('bad', { level: 0.6, usable: 400, capacity: 1000, daysLeft: 30 }, pond, th), 'Nära pumpens lägsta nivå');
  eq(pondStatusText('bad', { level: 2, usable: 400, capacity: 1000, daysLeft: 3.2 }, pond, th), 'Räcker ca 3 dygn');
  eq(pondStatusText('bad', { level: 2, usable: 400, capacity: 1000, daysLeft: 0.4 }, pond, th), 'Räcker mindre än ett dygn');
  eq(pondStatusText('bad', { level: 2, usable: 100, capacity: 1000, daysLeft: 30 }, pond, th), 'Nästan tomt');
};
