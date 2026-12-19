import { describe, expect, it } from "vitest";
import { type Crash, crashText, issueUrl, type SystemInfo } from "./CrashreporterTab";
import { describe as describeCrash } from "./listen";

const system: SystemInfo = {
  version: "0.10.0",
  commit: "abcdef1234567",
  build_date: "",
  mode: "standalone",
  node: "local",
  python: "3.12.1",
  os: "Linux 6.1 (x86_64)",
  repo: "jbogaert-labs/media",
  install: "install.sh (single server)",
  issues_url: "https://github.com/jbogaert-labs/media/issues/new",
};

const crash: Crash = {
  id: "abc",
  time: "2026-12-19T05:00:00+00:00",
  kind: "server",
  level: "ERROR",
  node: "local",
  version: "0.10.0",
  source: "platform (main.py:12)",
  message: "Iets ging mis\nmeer",
  detail: "Traceback\n  File x\nValueError: kapot\n",
  repeats: 0,
};

describe("crashreporter", () => {
  it("vult het formulier bug_report.yml in", () => {
    const url = new URL(issueUrl(system));
    expect(url.origin + url.pathname).toBe("https://github.com/jbogaert-labs/media/issues/new");
    expect(url.searchParams.get("template")).toBe("bug_report.yml");
    expect(url.searchParams.get("version")).toBe("0.10.0 (abcdef1)");
    expect(url.searchParams.get("install")).toBe("install.sh (single server)");
    expect(url.searchParams.get("title")).toBeNull();
  });

  it("met een crash: titel en logs, en een lange log ingekort tot onder de grens van GitHub", () => {
    const url = new URL(issueUrl({ ...system, install: "" }, crash));
    expect(url.searchParams.get("title")).toBe("[crash] Iets ging mis");
    expect(url.searchParams.get("logs")).toContain("ValueError: kapot");
    expect(url.searchParams.has("install")).toBe(false);
    const long = new URL(issueUrl(system, { ...crash, detail: "x".repeat(50000) + "\nEINDE" }));
    expect(long.searchParams.get("logs")).toContain("EINDE");
    expect(long.toString().length).toBeLessThan(8000 * 2);
    expect(crashText(crash)).toContain("platform (main.py:12)");
  });

  it("browserfouten: Error, tekst, en niets voor AbortError of Script error.", () => {
    const e = describeCrash(new TypeError("x is undefined"), "unhandledrejection", "https://h/fotos?q=geheim#a");
    expect(e?.message).toBe("TypeError: x is undefined");
    expect(e?.url).toBe("https://h/fotos");
    expect(describeCrash(new DOMException("weg", "AbortError"), "s", "/")).toBeNull();
    expect(describeCrash("Script error.", "s", "/")).toBeNull();
    expect(describeCrash(undefined, "s", "/")).toBeNull();
  });
});
