import { describe, expect, it } from "vitest";
import { fromLocalInput, MAX_SHIFT, shiftMinutes, toLocalInput } from "./dates";

describe("shiftMinutes", () => {
  it("telt dagen, uren en minuten op", () => {
    expect(shiftMinutes("1", "2", "3", true)).toBe(1440 + 120 + 3);
    expect(shiftMinutes("0", "1", "0", false)).toBe(-60);
  });
  it("negeert onzin, negatief en leeg", () => {
    expect(shiftMinutes("", "-3", "x", true)).toBe(0);
    expect(shiftMinutes("1.7", "0", "0", true)).toBe(1440);
  });
  it("houdt het bij de grens van de server", () => {
    expect(shiftMinutes("999999", "0", "0", false)).toBe(-MAX_SHIFT);
  });
});

describe("toLocalInput en fromLocalInput", () => {
  it("maakt een veld datetime-local van de kloktijd", () => {
    expect(toLocalInput("2024-06-01T12:30:00Z")).toBe("2024-06-01T12:30");
    expect(toLocalInput("2024-06-01T12:30:15Z")).toBe("2024-06-01T12:30:15");
    expect(toLocalInput(null)).toBe("");
    expect(toLocalInput("onzin")).toBe("");
  });
  it("zet altijd seconden erbij voor de server", () => {
    expect(fromLocalInput("2024-06-01T12:30")).toBe("2024-06-01T12:30:00");
    expect(fromLocalInput("2024-06-01T12:30:15")).toBe("2024-06-01T12:30:15");
  });
});
