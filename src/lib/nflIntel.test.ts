import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { intelColumns } from "./nflIntel.ts";

const sec = (title: string, n: number) => ({ title, lines: Array.from({ length: n }, (_, i) => i) });

test("intelColumns: sections keep their order, down the first column and then the second", () => {
  const all = [sec("a", 7), sec("b", 2), sec("c", 4), sec("d", 2), sec("e", 6), sec("f", 7), sec("g", 2)];
  const [left, right] = intelColumns(all);
  assert.deepEqual([...left, ...right].map((x) => x.title), ["a", "b", "c", "d", "e", "f", "g"]);
  assert.deepEqual(left.map((x) => x.title), ["a", "b", "c", "d"]);
});

test("intelColumns: one section, or none, stays in the first column", () => {
  assert.deepEqual(intelColumns([sec("a", 3)]).map((c) => c.length), [1, 0]);
  assert.deepEqual(intelColumns([]).map((c) => c.length), [0, 0]);
});

test("the intel sheet in the repository splits into two columns of about the same length", () => {
  const doc = JSON.parse(readFileSync(new URL("../../model/output/nfl_intel.json", import.meta.url), "utf8")) as { games: { sections: { title: string; lines: unknown[] }[] }[] };
  for (const g of doc.games) {
    const [left, right] = intelColumns(g.sections);
    const n = (c: { lines: unknown[] }[]) => c.reduce((s, x) => s + x.lines.length, 0);
    assert.ok(left.length > 0 && right.length > 0);
    assert.ok(Math.abs(n(left) - n(right)) <= 8, `${n(left)} against ${n(right)}`);
  }
});
