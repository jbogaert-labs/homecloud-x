import { describe, expect, it } from "vitest";
import en from "../i18n/areas/tools.en";
import { TOOLS } from "./registry";

// docs/tools.md as text (Vite reads it in tests; it does not end up in the app)
const files = import.meta.glob("../../../docs/tools.md", {
  query: "?raw",
  import: "default",
  eager: true,
});
const doc = Object.values(files)[0] as string | undefined;

// Skip instead of failing when docs/tools.md is missing
describe.skipIf(doc === undefined)("docs/tools.md", () => {
  it("lists every tool under All tools, with its English name from the app", () => {
    expect(doc).toContain("## All tools");
    const table = doc!.split("## All tools")[1].split("\n## ")[0];
    const items = en.items as Record<string, { name: string }>;
    const missing = TOOLS.filter(
      (tool) => !table.includes(`| \`${tool.id}\` | ${items[tool.id]?.name} |`),
    ).map((tool) => tool.id);
    expect(missing).toEqual([]);
  });
});
