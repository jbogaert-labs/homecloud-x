import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api";
import { startRun } from "./api";

afterEach(() => vi.restoreAllMocks());

describe("startRun", () => {
  it("accepts a job that the scheduler already started", async () => {
    const request = vi.spyOn(api, "request").mockRejectedValue(new ApiError(409, "Deze opdracht is al bezig", "webscraper_running"));
    await expect(startRun("j1")).resolves.toBeUndefined();
    expect(request).toHaveBeenCalledWith("POST", "/api/v1/webscraper/jobs/j1/run");
  });

  it("still reports any other error", async () => {
    vi.spyOn(api, "request").mockRejectedValue(new ApiError(404, "Niet gevonden", "not_found"));
    await expect(startRun("j1")).rejects.toThrow("Niet gevonden");
  });
});
