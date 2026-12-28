import { describe, expect, it } from "vitest";
import { addText, type FormField, MAX_TEXTS, setValue } from "./PdfExtras";
import { fitSize } from "./SignaturePad";

describe("fill in a form", () => {
  const name: FormField = { name: "naam", type: "text", value: "Jan", label: "", read_only: false, required: false };
  const agree: FormField = { name: "akkoord", type: "checkbox", value: false, label: "", read_only: false, required: false };

  it("keeps only what was changed", () => {
    let values = setValue({}, name, "Jonas");
    values = setValue(values, agree, true);
    expect(values).toEqual({ naam: "Jonas", akkoord: true });
    // Back at the value of the PDF: nothing to fill in for that field
    expect(setValue(values, name, "Jan")).toEqual({ akkoord: true });
    expect(setValue(values, agree, false)).toEqual({ naam: "Jonas" });
  });
});

describe("text on a page", () => {
  it("puts a new, empty text inside the page", () => {
    expect(addText([], 2, 0.25, 0.5)).toEqual([{ page: 2, x: 0.25, y: 0.5, text: "" }]);
    expect(addText([], 1, 1.4, -0.2)).toEqual([{ page: 1, x: 0.99, y: 0, text: "" }]);
  });

  it("stops at the number the server takes", () => {
    const many = Array.from({ length: MAX_TEXTS }, () => ({ page: 1, x: 0, y: 0, text: "x" }));
    expect(addText(many, 1, 0.5, 0.5)).toBe(many);
  });
});

describe("a typed signature", () => {
  it("takes the biggest letter that fits", () => {
    const wide = (size: number) => size * 10; // ten letters, each as wide as the size
    expect(fitSize(wide, 1000)).toBe(72);
    expect(fitSize(wide, 500)).toBe(48);
    expect(fitSize(wide, 10)).toBe(16);
  });
});
