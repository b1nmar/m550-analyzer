/**
 * Tire pressure flags (GET /api/health/tires, the Health tab's Tires card,
 * MCP tire_status), from the tire pressure monitor's readings in the
 * logger's drives (DSC_RDC_MESSDATENBLOCK_1-4: each sensor's last pressure
 * and temperature, the pressure the car wants for it, SOLLDRUCK, and its
 * wheel, RAD_POSITION_NR).
 *
 * Each day's first drive is the cold reading: its first pressure, brought
 * to 20 °C (the temperature the car's wanted pressure is for) by the gas
 * law, so a warm afternoon doesn't hide a slow leak. Two flags:
 *  - low: the latest such reading at least LOW_BAR (3 psi) under what the
 *    car wants for that wheel (2.6 bar front, 2.9 rear on this car; 38 and
 *    42 psi when the car hasn't said);
 *  - losing: over the last WINDOW_DAYS since it was last pumped up, the
 *    tire's pressure falling LOSS_GAP_BAR_WEEK a week faster than the other
 *    three's (their median), which fall together with the weather.
 */

const BLOCK = (n) => `DSC_RDC_MESSDATENBLOCK_${n}.`;
const PRESSURE = "LETZTER_REIFENDRUCKWERT", TEMP = "LETZTER_REIFENTEMPERATURWERT";
const TARGET = "SOLLDRUCK", POSITION = "RAD_POSITION_NR";
export const SENSORS = [1, 2, 3, 4];
export const TIRE_CHANNELS = SENSORS.flatMap((n) =>
  [PRESSURE, TEMP, TARGET, POSITION].map((f) => BLOCK(n) + f));

export const LOW_BAR = 0.207;              // 3 psi
export const LOSS_GAP_BAR_WEEK = 0.05;     // 0.7 psi a week faster than the others
export const WINDOW_DAYS = 42;
const MIN_POINTS = 4, MIN_SPAN_DAYS = 7;
const REFILL_BAR = 0.1;                    // a rise this big from one day to the next: pumped up
const PAIR_S = 120;                        // a temperature this close to the pressure goes with it
const ATM = 1.01325;
// The car's wheel numbers (0 front left ... 3 rear right) and, when it
// hasn't said what it wants, the door sticker's 38 and 42 psi.
export const WHEELS = ["front left", "front right", "rear left", "rear right"];
const DEFAULT_TARGET = [2.62, 2.62, 2.9, 2.9];

/** A gauge pressure (bar) at `c` °C as it would read at 20 °C. */
export function at20(bar, c) {
  if (!Number.isFinite(c)) return bar;
  return (bar + ATM) * 293.15 / (c + 273.15) - ATM;
}

const r3 = (v) => (Number.isFinite(v) ? Math.round(v * 1000) / 1000 : null);
const dayOf = (start) => String(start || "").slice(0, 10);
const dayNumber = (day) => Date.parse(day + "T00:00:00Z") / 86400000;
const median = (a) => {
  const s = [...a].sort((x, y) => x - y);
  return s.length ? (s.length % 2 ? s[(s.length - 1) / 2] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2) : null;
};

/** Least-squares slope of [x, y] points, or null. */
function slope(points) {
  if (points.length < 2) return null;
  const mx = points.reduce((s, p) => s + p[0], 0) / points.length;
  const my = points.reduce((s, p) => s + p[1], 0) / points.length;
  let num = 0, den = 0;
  for (const [x, y] of points) { num += (x - mx) * (y - my); den += (x - mx) ** 2; }
  return den ? num / den : null;
}

/** One drive's reading per sensor from its points ({channel: [[t, v], ...]}
 * in time order): {sensor: {bar, c, target, pos}} for the sensors it read. */
export function driveReading(points) {
  const out = {};
  for (const n of SENSORS) {
    const p = (points[BLOCK(n) + PRESSURE] || []).find(([, v]) => Number.isFinite(v) && v > 0);
    if (!p) continue;
    let c = null, best = Infinity;
    for (const [t, v] of points[BLOCK(n) + TEMP] || []) {
      if (Number.isFinite(v) && Math.abs(t - p[0]) < best && Math.abs(t - p[0]) <= PAIR_S) {
        best = Math.abs(t - p[0]);
        c = v;
      }
    }
    const first = (f) => ((points[BLOCK(n) + f] || []).find(([, v]) => Number.isFinite(v)) || [])[1];
    const target = first(TARGET), pos = first(POSITION);
    out[n] = { bar: p[1], c, target: target > 0 ? target : null,
      pos: Number.isInteger(pos) && pos >= 0 && pos < WHEELS.length ? pos : null };
  }
  return out;
}

/** The flags from the drives' readings: [{drive, start (local), sensors:
 * driveReading's}], any order. */
export function tireStatus(drives) {
  drives = [...drives].filter((d) => d.sensors && Object.keys(d.sensors).length)
    .sort((a, b) => String(a.start).localeCompare(String(b.start)));
  // Each sensor's wheel and wanted pressure: the newest it said.
  const pos = {}, target = {};
  for (const d of drives) {
    for (const [n, s] of Object.entries(d.sensors)) {
      if (s.pos !== null) pos[n] = s.pos;
      if (s.target !== null) target[n] = s.target;
    }
  }
  // Each day's first drive.
  const firsts = [];
  for (const d of drives) {
    if (!firsts.length || dayOf(firsts[firsts.length - 1].start) !== dayOf(d.start)) firsts.push(d);
  }
  const lastDay = firsts.length ? dayNumber(dayOf(firsts[firsts.length - 1].start)) : null;
  const tires = SENSORS.map((n) => {
    const wheel = pos[n] ?? null;
    const want = target[n] ?? (wheel !== null ? DEFAULT_TARGET[wheel] : null);
    const history = firsts.filter((d) => d.sensors[n]).map((d) => {
      const s = d.sensors[n];
      return { day: dayOf(d.start), drive: d.drive, bar: s.bar, c: s.c, bar20: r3(at20(s.bar, s.c)) };
    });
    // Since it was last pumped up, within the window.
    let from = 0;
    for (let i = 1; i < history.length; i++) {
      if (history[i].bar20 - history[i - 1].bar20 >= REFILL_BAR) from = i;
    }
    const recent = history.slice(from).filter((h) => lastDay - dayNumber(h.day) <= WINDOW_DAYS);
    const span = recent.length ? dayNumber(recent[recent.length - 1].day) - dayNumber(recent[0].day) : 0;
    const perDay = recent.length >= MIN_POINTS && span >= MIN_SPAN_DAYS
      ? slope(recent.map((h) => [dayNumber(h.day), h.bar20])) : null;
    const latest = history[history.length - 1] || null;
    return { sensor: n, pos: wheel, wheel: wheel !== null ? WHEELS[wheel] : null,
      target_bar: want, target_from: target[n] !== undefined ? "car" : want !== null ? "default" : null,
      latest, under_bar: latest && want !== null ? r3(want - latest.bar20) : null,
      loss_bar_week: perDay !== null ? r3(perDay * 7) : null, points: recent.length,
      history: history.map((h) => [h.day, h.bar20]) };
  });
  for (const t of tires) {
    const others = tires.filter((o) => o !== t && o.loss_bar_week !== null).map((o) => o.loss_bar_week);
    t.others_bar_week = others.length >= 2 ? r3(median(others)) : null;
    t.flags = [];
    if (t.under_bar !== null && t.under_bar >= LOW_BAR) t.flags.push("low");
    if (t.loss_bar_week !== null && t.others_bar_week !== null && t.loss_bar_week < 0 &&
        t.loss_bar_week <= t.others_bar_week - LOSS_GAP_BAR_WEEK) t.flags.push("losing");
  }
  return { tires, days: firsts.length,
    settings: { low_bar: LOW_BAR, loss_gap_bar_week: LOSS_GAP_BAR_WEEK, window_days: WINDOW_DAYS,
      min_points: MIN_POINTS, min_span_days: MIN_SPAN_DAYS, refill_bar: REFILL_BAR } };
}

/** tireStatus from the stored series of the logger's drives. */
export async function loadTires(env) {
  const r = await env.DB.prepare(`SELECT s.drive, s.channel, s.t0, s.data, d.start FROM series s
    JOIN drives d ON d.source = 'logger' AND d.file = s.drive
    WHERE s.channel IN (SELECT value FROM json_each(?)) ORDER BY s.drive, s.channel, s.t0`)
    .bind(JSON.stringify(TIRE_CHANNELS)).all();
  const byDrive = new Map();
  for (const row of r.results || []) {
    let d = byDrive.get(row.drive);
    if (!d) byDrive.set(row.drive, d = { drive: row.drive, start: row.start, points: {} });
    const list = d.points[row.channel] || (d.points[row.channel] = []);
    for (const [dt, v] of JSON.parse(row.data)) list.push([row.t0 + dt, v]);
  }
  return tireStatus([...byDrive.values()].map((d) =>
    ({ drive: d.drive, start: d.start, sensors: driveReading(d.points) })));
}
