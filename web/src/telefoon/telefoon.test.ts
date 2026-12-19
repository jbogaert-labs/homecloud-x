import { describe, expect, it } from "vitest";
import { browserName, type MediaFacts, playerKind, playerState, signature } from "./remote";
import { clock } from "./TelefoonPage";

const CHROME_WIN =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
const EDGE =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0";
const FIREFOX_LINUX = "Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0";
const SAFARI_IPHONE =
  "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1";
const WEBOS = "Mozilla/5.0 (Web0S; Linux/SmartTV) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/94.0 Safari/537.36";
const ANDROID =
  "Mozilla/5.0 (Linux; Android 15; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36";

const none: MediaFacts = { playbackState: null, title: "", artist: "", album: "", position: null, element: null, handlers: [] };

describe("browserName", () => {
  it("geeft browser en systeem", () => {
    expect(browserName(CHROME_WIN)).toBe("Chrome op Windows");
    expect(browserName(EDGE, true)).toBe("Edge on Windows");
    expect(browserName(FIREFOX_LINUX)).toBe("Firefox op Linux");
    expect(browserName(SAFARI_IPHONE)).toBe("Safari op iOS");
    expect(browserName(ANDROID)).toBe("Chrome op Android");
    expect(browserName(WEBOS)).toBe("TV op Linux");
    expect(browserName("iets")).toBe("Browser");
  });
});

describe("playerKind", () => {
  it("tv, app of browser", () => {
    expect(playerKind(WEBOS, false)).toBe("tv");
    expect(playerKind(CHROME_WIN, true)).toBe("tv");
    expect(playerKind("Mozilla/5.0 Tauri/2.0", false)).toBe("app");
    expect(playerKind(CHROME_WIN, false)).toBe("browser");
  });
});

describe("playerState", () => {
  it("niets: idle, alleen openen", () => {
    expect(playerState(none, 0)).toMatchObject({ status: "idle", title: "", position: null, can: ["open"] });
  });

  it("muziek die speelt: de positie loopt door, met de knoppen van de speler", () => {
    const s = playerState(
      {
        ...none,
        playbackState: "playing",
        title: "Song",
        artist: "Artiest",
        album: "Album",
        position: { duration: 200, position: 10, playbackRate: 1, at: 1000 },
        element: { paused: false, currentTime: 10, duration: 200, volume: 0.5 },
        handlers: ["play", "pause", "nexttrack", "previoustrack", "seekto"],
      },
      6000,
    );
    expect(s.status).toBe("playing");
    expect(s.subtitle).toBe("Artiest · Album");
    expect(s.position).toBe(15);
    expect(s.duration).toBe(200);
    expect(s.volume).toBe(0.5);
    expect(s.can).toEqual(["next", "open", "previous", "seek", "toggle", "volume"]);
  });

  it("gepauzeerd: de positie blijft staan en niet voorbij het einde", () => {
    const s = playerState(
      { ...none, playbackState: "paused", title: "Film", position: { duration: 100, position: 99, playbackRate: 1, at: 0 } },
      60_000,
    );
    expect(s.status).toBe("paused");
    expect(s.position).toBe(99);
  });

  it("zonder Media Session: het element", () => {
    const s = playerState({ ...none, element: { paused: true, currentTime: 42, duration: 300, volume: 1 } }, 0);
    expect(s.status).toBe("paused");
    expect(s.position).toBe(42);
  });
});

describe("signature", () => {
  it("de positie telt niet mee", () => {
    const a = { status: "playing" as const, title: "x", subtitle: "", page: "p", can: ["open"] };
    expect(signature(a)).toBe(signature({ ...a }));
    expect(signature(a)).not.toBe(signature({ ...a, status: "paused" }));
  });
});

describe("clock", () => {
  it("minuten en uren", () => {
    expect(clock(83)).toBe("1:23");
    expect(clock(4000)).toBe("1:06:40");
    expect(clock(null)).toBe("–");
  });
});
