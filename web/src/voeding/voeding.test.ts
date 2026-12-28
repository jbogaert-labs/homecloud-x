import { describe, expect, it } from "vitest";
import { convertGoal, energyShare, filtering, filterQuery, goalForm, goalGrams, goalsBody, NO_FILTERS, passes, scoreOf, typed } from "./api";

describe("filters of a list of foods", () => {
  const oats = { nutriscore: "a", vegan: true, vegetarian: true };
  const cheese = { nutriscore: "D", vegan: false, vegetarian: true };
  const unknown = { nutriscore: "", vegan: null, vegetarian: null };

  it("lets everything pass without a filter", () => {
    expect(filtering(NO_FILTERS)).toBe(false);
    for (const item of [oats, cheese, unknown, {}]) expect(passes(item, NO_FILTERS)).toBe(true);
  });

  it("does not let pass what is unknown", () => {
    expect(passes(unknown, { ...NO_FILTERS, vegan: true })).toBe(false);
    expect(passes(unknown, { ...NO_FILTERS, vegetarian: true })).toBe(false);
    expect(passes(unknown, { ...NO_FILTERS, score: "d" })).toBe(false);
  });

  it("counts what is vegan as vegetarian too", () => {
    expect(passes({ vegan: true, vegetarian: null }, { ...NO_FILTERS, vegetarian: true })).toBe(true);
    expect(passes(cheese, { ...NO_FILTERS, vegetarian: true })).toBe(true);
    expect(passes(cheese, { ...NO_FILTERS, vegan: true })).toBe(false);
  });

  it("takes a Nutri-Score up to the one asked", () => {
    expect(passes(oats, { ...NO_FILTERS, score: "a" })).toBe(true);
    expect(passes(cheese, { ...NO_FILTERS, score: "c" })).toBe(false);
    expect(passes(cheese, { ...NO_FILTERS, score: "d" })).toBe(true);
    expect(scoreOf(" B ")).toBe("b");
    expect(scoreOf("unknown")).toBe("");
    expect(scoreOf(null)).toBe("");
  });

  it("asks the server the same", () => {
    expect(filterQuery(NO_FILTERS)).toBe("");
    expect(filterQuery({ vegan: true, vegetarian: false, score: "b" })).toBe("&vegan=true&nutriscore=b");
    expect(filterQuery({ vegan: false, vegetarian: true, score: "" })).toBe("&vegetarian=true");
  });
});

describe("goals of a plan in grams, percent of the energy or grams per kg", () => {
  const plan = {
    goals: { kcal: 2400, protein: 164, carbs: 300, fat: 80, fiber: null },
    goal_units: { protein: { unit: "gkg" as const, value: 2 }, fat: { unit: "pct" as const, value: 30 } },
  };

  it("reads a number as it is typed", () => {
    expect(typed("2,5")).toBe(2.5);
    expect(typed(" 80 ")).toBe(80);
    expect(typed("")).toBeNull();
    expect(typed("-1")).toBeNull();
    expect(typed("veel")).toBeNull();
  });

  it("shows a goal in another unit as it was asked, not as its grams", () => {
    const form = goalForm(plan);
    expect(form.protein).toEqual({ value: "2", unit: "gkg" });
    expect(form.fat).toEqual({ value: "30", unit: "pct" });
    expect(form.carbs).toEqual({ value: "300", unit: "g" });
    expect(form.fiber).toEqual({ value: "", unit: "g" });
    expect(goalForm(null).kcal).toEqual({ value: "", unit: "g" });
  });

  it("sends grams as grams and another unit apart", () => {
    expect(goalsBody(goalForm(plan))).toEqual({
      goal_kcal: 2400,
      goal_protein: null,
      goal_carbs: 300,
      goal_fat: null,
      goal_fiber: null,
      goal_units: { protein: { unit: "gkg", value: 2 }, fat: { unit: "pct", value: 30 } },
    });
    const plain = goalsBody(goalForm({ goals: { kcal: 2000, protein: 150, carbs: null, fat: null, fiber: 30 } }));
    expect(plain).toEqual({ goal_kcal: 2000, goal_protein: 150, goal_carbs: null, goal_fat: null, goal_fiber: 30, goal_units: null });
    // An empty goal in another unit is no goal, and a share of the energy is 100 % at most
    const form = goalForm(null);
    form.protein = { value: "", unit: "gkg" };
    form.fat = { value: "250", unit: "pct" };
    expect(goalsBody(form).goal_units).toEqual({ fat: { unit: "pct", value: 100 } });
  });

  it("works out the grams as the server does", () => {
    expect(goalGrams("fat", "pct", 30, 2400, null)).toBe(80);
    expect(goalGrams("protein", "pct", 25, 2400, null)).toBe(150);
    expect(goalGrams("protein", "gkg", 2, null, 81.5)).toBe(163);
    expect(goalGrams("protein", "g", 140, null, null)).toBe(140);
    // What it depends on is not known
    expect(goalGrams("fat", "pct", 30, null, 80)).toBeNull();
    expect(goalGrams("carbs", "gkg", 4, 2400, null)).toBeNull();
    expect(goalGrams("carbs", "gkg", null, 2400, 80)).toBeNull();
  });

  it("keeps the amount when the unit changes", () => {
    expect(convertGoal("protein", { value: "150", unit: "g" }, "pct", 2400, 80)).toEqual({ value: "25", unit: "pct" });
    expect(convertGoal("protein", { value: "160", unit: "g" }, "gkg", 2400, 80)).toEqual({ value: "2", unit: "gkg" });
    expect(convertGoal("fat", { value: "30", unit: "pct" }, "g", 2400, null)).toEqual({ value: "80", unit: "g" });
    // Not to be worked out: the field is emptied instead of keeping a number of another unit
    expect(convertGoal("protein", { value: "150", unit: "g" }, "gkg", 2400, null)).toEqual({ value: "", unit: "gkg" });
    expect(convertGoal("protein", { value: "", unit: "g" }, "pct", 2400, 80)).toEqual({ value: "", unit: "pct" });
  });

  it("adds up the share of the energy", () => {
    const form = goalForm(plan);
    // 2 g/kg at 82 kg = 164 g protein, 300 g carbohydrates, 30 % fat: (656 + 1200 + 720) / 2400
    expect(energyShare(form, 82)).toBe(107);
    // Never weighed: the goal per kg does not count
    expect(energyShare(form, null)).toBe(80);
    expect(energyShare(goalForm(null), 82)).toBeNull();
    expect(energyShare(goalForm({ goals: { kcal: 2000, protein: null, carbs: null, fat: null, fiber: null } }), 82)).toBeNull();
  });
});
