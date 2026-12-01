// Tire pressure flags (tires.js).
import { test } from "node:test";
import assert from "node:assert/strict";

import { at20, driveReading, tireStatus, LOW_BAR } from "../src/tires.js";

const B = (n, f) => `DSC_RDC_MESSDATENBLOCK_${n}.${f}`;

test("a pressure is brought to 20 °C by the gas law", () => {
  assert.ok(Math.abs(at20(2.6, 20) - 2.6) < 1e-9);
  assert.ok(at20(2.6, 40) < 2.6 && at20(2.6, 40) > 2.3);     // warm reads high
  assert.ok(at20(2.6, 0) > 2.6);                             // cold reads low
  assert.equal(at20(2.6, null), 2.6);
});

test("a drive's reading: the first pressure, the temperature beside it, the target and wheel", () => {
  const r = driveReading({
    [B(1, "LETZTER_REIFENDRUCKWERT")]: [[100, 0], [110, 2.51], [200, 2.6]],
    [B(1, "LETZTER_REIFENTEMPERATURWERT")]: [[50, 10], [112, 14], [400, 30]],
    [B(1, "SOLLDRUCK")]: [[110, 2.6]],
    [B(1, "RAD_POSITION_NR")]: [[110, 0]],
    [B(3, "LETZTER_REIFENDRUCKWERT")]: [[110, 2.8]],
  });
  assert.deepEqual(r[1], { bar: 2.51, c: 14, target: 2.6, pos: 0 });
  assert.deepEqual(r[3], { bar: 2.8, c: null, target: null, pos: null });
  assert.equal(r[2], undefined);
});

// Days of drives: `p(day)` gives each sensor's pressure at 20 °C.
function days(n, p, { second = false } = {}) {
  const out = [];
  for (let d = 1; d <= n; d++) {
    const day = "2026-11-" + String(d).padStart(2, "0");
    const sensors = {};
    for (const s of [1, 2, 3, 4]) {
      sensors[s] = { bar: p(s, d), c: 20, target: s <= 2 ? 2.6 : 2.9, pos: s - 1 };
    }
    out.push({ drive: `logger/${day}_08-00-00.csv`, start: `${day} 08:00:00`, sensors });
    // A later, warm drive the same day doesn't count.
    if (second) {
      out.push({ drive: `logger/${day}_17-00-00.csv`, start: `${day} 17:00:00`,
        sensors: Object.fromEntries(Object.entries(sensors).map(([k, v]) => [k, { ...v, bar: 1.0 }])) });
    }
  }
  return out;
}

test("all four at their pressures: no flags", () => {
  const st = tireStatus(days(14, (s) => (s <= 2 ? 2.6 : 2.9), { second: true }));
  assert.equal(st.days, 14);
  assert.deepEqual(st.tires.map((t) => t.flags), [[], [], [], []]);
  assert.deepEqual(st.tires.map((t) => t.wheel), ["front left", "front right", "rear left", "rear right"]);
  assert.equal(st.tires[0].latest.bar20, 2.6);                // the morning's, not the evening's
});

test("a tire 3 psi under what the car wants is low", () => {
  const st = tireStatus(days(3, (s) => (s === 4 ? 2.9 - LOW_BAR - 0.01 : s <= 2 ? 2.6 : 2.9)));
  assert.deepEqual(st.tires.map((t) => t.flags), [[], [], [], ["low"]]);
});

test("one tire falling faster than the other three is losing; all falling together isn't", () => {
  // All lose 0.01 bar a day (the weather); the front right 0.03.
  const st = tireStatus(days(14, (s, d) => (s <= 2 ? 2.6 : 2.9) - 0.01 * d - (s === 2 ? 0.02 * d : 0)));
  assert.deepEqual(st.tires.map((t) => t.flags), [[], ["low", "losing"], [], []]);
  assert.ok(Math.abs(st.tires[1].loss_bar_week + 0.21) < 0.01);
  assert.ok(Math.abs(st.tires[1].others_bar_week + 0.07) < 0.01);
  const together = tireStatus(days(14, (s, d) => (s <= 2 ? 2.6 : 2.9) - 0.01 * d));
  assert.ok(together.tires.every((t) => !t.flags.includes("losing")));
});

test("pumping a tire up starts its loss again; too few days says nothing", () => {
  // The front right fell fast, then was pumped up four days ago.
  const st = tireStatus(days(14, (s, d) => (s === 2 ? (d <= 10 ? 2.6 - 0.03 * d : 2.6) : s <= 2 ? 2.6 : 2.9)));
  assert.equal(st.tires[1].loss_bar_week, null);              // 4 days since: not enough span
  assert.deepEqual(st.tires[1].flags, []);
});

test("no wanted pressure from the car: the door sticker's by wheel; no wheel, no low flag", () => {
  const drives = days(2, () => 2.3).map((d) => ({ ...d, sensors: Object.fromEntries(
    Object.entries(d.sensors).map(([k, v]) => [k, { ...v, target: null, pos: k === "4" ? null : v.pos }])) }));
  const st = tireStatus(drives);
  assert.equal(st.tires[0].target_bar, 2.62);
  assert.equal(st.tires[0].target_from, "default");
  assert.deepEqual(st.tires[0].flags, ["low"]);               // 0.32 under 38 psi
  assert.equal(st.tires[3].target_bar, null);
  assert.deepEqual(st.tires[3].flags, []);
});
