import { describe, expect, it } from "vitest";
import { withPatience } from "./patience";

const never = new Promise<string>(() => {});
const after = (ms: number, value: string) => new Promise<string>((resolve) => setTimeout(() => resolve(value), ms));

describe("withPatience", () => {
  it("uses the network when it answers in time", async () => {
    expect(await withPatience(after(1, "net"), 1000, async () => "cache")).toBe("net");
  });

  it("falls back when the network stays silent", async () => {
    expect(await withPatience(never, 5, async () => "cache")).toBe("cache");
  });

  it("keeps waiting when there is nothing to fall back to", async () => {
    expect(await withPatience(after(20, "net"), 5, async () => undefined)).toBe("net");
  });

  it("passes on a failure", async () => {
    await expect(withPatience(Promise.reject(new Error("off")), 1000, async () => "cache")).rejects.toThrow("off");
  });
});
