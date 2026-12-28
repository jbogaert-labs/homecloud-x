import { beforeEach, describe, expect, it } from "vitest";
import { ApiError } from "../api";
import { volume, type WSet } from "./api";
import { homeBlocks, homeChoices, moved } from "./home";
import { draftIds, dropDraft, editing, flushDrafts, isOffline, keepDraft, readDraft, sessionBody, type Draft } from "./offline";
import { columnsOf, unitOf } from "./sets";
import { average, DAY_MS, moment, moving, trend } from "./trend";

function set(patch: Partial<WSet>): WSet {
  return { exercise_id: "e1", reps: null, weight: null, seconds: null, distance: null, rir: null, done: true, note: "", ...patch };
}

describe("Workouts: the columns of an exercise", () => {
  it("shows those of its kind", () => {
    expect(columnsOf("weight", [])).toEqual({ weight: true, reps: true, seconds: false, distance: false });
    expect(columnsOf("reps", [])).toEqual({ weight: false, reps: true, seconds: false, distance: false });
    expect(columnsOf("time", [])).toEqual({ weight: false, reps: false, seconds: true, distance: false });
    expect(columnsOf("distance", [])).toEqual({ weight: false, reps: false, seconds: false, distance: true });
  });

  it("shows every value a set holds, and what the user added", () => {
    // Extra weight on a pull-up, the speed of a treadmill
    expect(columnsOf("reps", [set({ reps: 8, weight: 10 })]).weight).toBe(true);
    expect(columnsOf("distance", [set({ distance: 3000, weight: 10, weight_unit: "kmh" })])).toEqual({
      weight: true,
      reps: false,
      seconds: false,
      distance: true,
    });
    expect(columnsOf("distance", [], ["seconds"]).seconds).toBe(true);
    expect(columnsOf("time", [set({ seconds: 30, weight: 0 })]).weight).toBe(true);
  });

  it("takes the unit of the first set", () => {
    expect(unitOf([])).toBe("");
    expect(unitOf([set({ weight_unit: "plates" }), set({})])).toBe("plates");
  });
});

describe("Workouts: volume", () => {
  it("leaves out warm-up sets, plates and speeds, and sets that are not done", () => {
    expect(
      volume([
        set({ reps: 5, weight: 100 }),
        set({ reps: 10, weight: 40, set_type: "warmup" }),
        set({ reps: 10, weight: 4, weight_unit: "plates" }),
        set({ reps: 5, weight: 100, done: false }),
        set({ reps: 8, weight: 60, set_type: "dropset" }),
      ]),
    ).toBe(980);
  });
});

describe("Workouts: the start screen", () => {
  it("gives the default when nothing is saved or nothing known is left", () => {
    expect(homeBlocks(undefined)).toEqual(["numbers", "weeks", "start", "recent"]);
    expect(homeBlocks([])).toEqual(["numbers", "weeks", "start", "recent"]);
    expect(homeBlocks(["gone"])).toEqual(["numbers", "weeks", "start", "recent"]);
  });

  it("keeps the saved order, each block once", () => {
    expect(homeBlocks(["weight", "recent", "weight", "gone"])).toEqual(["weight", "recent"]);
    expect(homeChoices(["weight"]).map((c) => `${c.id}:${c.on}`)).toEqual([
      "weight:true",
      "numbers:false",
      "goal:false",
      "weeks:false",
      "start:false",
      "recent:false",
      "measures:false",
    ]);
  });

  it("moves a block up or down", () => {
    expect(moved(["a", "b", "c"], 1, -1)).toEqual(["b", "a", "c"]);
    expect(moved(["a", "b", "c"], 1, 1)).toEqual(["a", "c", "b"]);
    expect(moved(["a", "b", "c"], 0, -1)).toEqual(["a", "b", "c"]);
    expect(moved(["a", "b", "c"], 2, 1)).toEqual(["a", "b", "c"]);
  });
});

describe("Workouts: the weight chart", () => {
  const at = (day: number, y: number) => ({ x: day * DAY_MS, y });

  it("averages the last days", () => {
    const points = [at(1, 80), at(5, 82), at(8, 84)];
    expect(average(points, 8 * DAY_MS, 7)).toBe(83);
    expect(average(points, 8 * DAY_MS, 30)).toBe(82);
    expect(average(points, 40 * DAY_MS, 7)).toBeNull();
  });

  it("gives the moving average at every weigh-in", () => {
    const points = [at(1, 80), at(2, 82), at(3, 84), at(9, 90)];
    expect(moving(points, 7).map((p) => p.y)).toEqual([80, 81, 82, 87]);
    expect(moving([], 7)).toEqual([]);
  });

  it("fits a straight line", () => {
    const line = trend([at(0, 80), at(7, 79), at(14, 78)]);
    expect(line?.perDay).toBeCloseTo(-1 / 7, 6);
    expect(line?.at(21 * DAY_MS)).toBeCloseTo(77, 6);
    expect(trend([at(0, 80)])).toBeNull();
    expect(trend([at(3, 80), at(3, 81)])).toBeNull();
  });

  it("places a value at noon, or at its own time", () => {
    expect(moment("2026-12-01", "07:30") - moment("2026-12-01", "")).toBe(-4.5 * 3_600_000);
  });
});

describe("Workouts: a training without a connection", () => {
  const detail = { started_at: "2026-12-01T09:00:00.000Z" } as Draft["detail"];
  const form = (patch: Partial<Draft["form"]> = {}): Draft["form"] => ({
    name: "Push",
    day: "Dag 1",
    started: "",
    ended: "",
    notes: "",
    impression: null,
    sets: [set({ reps: 5, weight: 80 })],
    ...patch,
  });

  beforeEach(() => {
    const data = new Map<string, string>();
    // A small localStorage: vitest runs without a browser
    (globalThis as { localStorage?: unknown }).localStorage = {
      get length() {
        return data.size;
      },
      key: (i: number) => [...data.keys()][i] ?? null,
      getItem: (k: string) => data.get(k) ?? null,
      setItem: (k: string, v: string) => void data.set(k, v),
      removeItem: (k: string) => void data.delete(k),
    };
    editing(null);
  });

  it("keeps the body within what the server takes", () => {
    const body = sessionBody(form({ sets: [set({ reps: 20000.4, weight: 5000, rir: 12, seconds: 99999.6, note: "x".repeat(300) })] }), detail);
    expect(body.started_at).toBe(detail.started_at);
    expect(body.ended_at).toBeNull();
    expect((body.sets as WSet[])[0]).toMatchObject({ reps: 10000, weight: 2000, rir: 10, seconds: 86400 });
    expect((body.sets as WSet[])[0]?.note).toHaveLength(200);
  });

  it("tells a lost connection from a refusal", () => {
    expect(isOffline(new ApiError(0, "x", "network"))).toBe(true);
    expect(isOffline(new ApiError(503, "x"))).toBe(true);
    expect(isOffline(new ApiError(422, "x"))).toBe(false);
    expect(isOffline(new Error("x"))).toBe(false);
  });

  it("keeps a form per user and training, and sends it when the connection is back", async () => {
    keepDraft("u1", "s1", { form: form(), detail });
    keepDraft("u1", "s2", { form: form({ name: "Pull" }), detail });
    keepDraft("u2", "s3", { form: form(), detail });
    expect(draftIds("u1").sort()).toEqual(["s1", "s2"]);
    expect(readDraft("u1", "s2")?.form.name).toBe("Pull");

    // Still no connection: everything stays
    const down = await flushDrafts("u1", () => Promise.reject(new ApiError(0, "x", "network")));
    expect(down).toEqual({ sent: 0, refused: [] });
    expect(draftIds("u1")).toHaveLength(2);

    // Back: both go, the one of the other user stays
    const sent: string[] = [];
    const up = await flushDrafts("u1", (id) => {
      sent.push(id);
      return Promise.resolve();
    });
    expect(up.sent).toBe(2);
    expect(sent.sort()).toEqual(["s1", "s2"]);
    expect(draftIds("u1")).toEqual([]);
    expect(draftIds("u2")).toEqual(["s3"]);
  });

  it("leaves the open training to the editor, drops one that is gone and keeps a refused one", async () => {
    keepDraft("u1", "open", { form: form(), detail });
    keepDraft("u1", "gone", { form: form(), detail });
    keepDraft("u1", "bad", { form: form(), detail });
    editing("open");
    const tried: string[] = [];
    const out = await flushDrafts("u1", (id) => {
      tried.push(id);
      return Promise.reject(new ApiError(id === "gone" ? 404 : 422, "x"));
    });
    expect(tried.sort()).toEqual(["bad", "gone"]);
    expect(out).toEqual({ sent: 0, refused: ["bad"] });
    expect(draftIds("u1").sort()).toEqual(["bad", "open"]);
    expect(readDraft("u1", "bad")?.refused).toBe(true);

    // A refused one is not sent again until the user opened it
    const again = await flushDrafts("u1", () => Promise.reject(new Error("should not be called")));
    expect(again).toEqual({ sent: 0, refused: [] });
    dropDraft("u1", "bad");
    expect(readDraft("u1", "bad")).toBeNull();
  });
});
