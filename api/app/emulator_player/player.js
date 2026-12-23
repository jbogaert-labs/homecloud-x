// De spelerpagina van de plugin emulators (app/routers/emulators.py, docs/emulators.md).
//
// Het speelticket staat in de # (de web-app opent /emulator/#<ticket>): het gaat zo nooit mee in
// een verzoek naar deze pagina zelf. We bewaren het in sessionStorage (herladen werkt) en halen
// het uit de adresbalk. Daarna: de gegevens van het spel ophalen, EmulatorJS instellen en
// loader.js laden. Saves (het batterijgeheugen) en savestates gaan naar de bibliotheek Games.
"use strict";

(function () {
  const nl = (navigator.language || "nl").toLowerCase().startsWith("nl");
  const T = nl
    ? {
        back: "Games",
        noTicket: "Open een spel vanaf de pagina Games.",
        failed: "Dit spel kan niet starten",
        inLibrary: "Saves: in de bibliotheek",
        inOwn: "Saves: in je eigen Bestanden (Games/Saves)",
        nowhere: "Saves: alleen in deze browser",
        saving: "Save bewaren…",
        saved: "Save bewaard",
        saveFailed: "Save niet bewaard",
        stateSaved: "Savestate bewaard in de bibliotheek",
        stateOwn: "Savestate bewaard in je Bestanden",
        stateFailed: "Savestate niet bewaard",
        noState: "Nog geen savestate",
        noSave: "Nog geen save",
        loaded: "Save geladen",
        isolation:
          "Deze browser geeft de emulator geen SharedArrayBuffer (nodig voor PSP). Herlaad de pagina of gebruik een recente Chrome, Edge of Firefox.",
      }
    : {
        back: "Games",
        noTicket: "Open a game from the Games page.",
        failed: "This game cannot start",
        inLibrary: "Saves: in the library",
        inOwn: "Saves: in your own Files (Games/Saves)",
        nowhere: "Saves: only in this browser",
        saving: "Saving…",
        saved: "Save stored",
        saveFailed: "Save not stored",
        stateSaved: "Save state stored in the library",
        stateOwn: "Save state stored in your Files",
        stateFailed: "Save state not stored",
        noState: "No save state yet",
        noSave: "No save yet",
        loaded: "Save loaded",
        isolation:
          "This browser does not give the emulator SharedArrayBuffer (needed for PSP). Reload the page or use a recent Chrome, Edge or Firefox.",
      };

  const $ = (id) => document.getElementById(id);
  const KEY = "emulator-ticket";

  function fail(text) {
    const el = $("status");
    el.textContent = text;
    el.hidden = false;
  }

  function note(text) {
    $("saves").textContent = text;
  }

  let ticket = location.hash.slice(1);
  if (ticket) {
    try {
      sessionStorage.setItem(KEY, ticket);
    } catch {
      /* privémodus: dan werkt herladen niet, spelen wel */
    }
    history.replaceState(null, "", location.pathname + location.search);
  } else {
    try {
      ticket = sessionStorage.getItem(KEY) || "";
    } catch {
      ticket = "";
    }
  }
  $("back-label").textContent = T.back;
  if (!ticket) {
    fail(T.noTicket);
    return;
  }
  const base = "/api/v1/emulators/session/" + encodeURIComponent(ticket);

  async function errorText(res) {
    try {
      const body = await res.json();
      const d = body && body.detail;
      if (d && typeof d === "object" && d.message) return d.message;
      if (typeof d === "string") return d;
    } catch {
      /* geen json */
    }
    return "HTTP " + res.status;
  }

  // -- Saves ----------------------------------------------------------------------------------

  let info = null;
  let lastSrm = null; // wat er het laatst in de bibliotheek staat (of geladen werd)

  function same(a, b) {
    if (!a || !b || a.length !== b.length) return false;
    for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
    return true;
  }

  async function put(kind, bytes, keepalive) {
    const res = await fetch(base + "/save/" + kind, {
      method: "PUT",
      body: bytes,
      headers: { "Content-Type": "application/octet-stream" },
      credentials: "omit",
      // keepalive mag hoogstens 64 KiB: genoeg voor bijna elke save, niet voor een savestate
      keepalive: Boolean(keepalive) && bytes.length < 60000,
    });
    if (!res.ok) throw new Error(await errorText(res));
    return res.json();
  }

  async function get(kind) {
    const res = await fetch(base + "/save/" + kind, { credentials: "omit", cache: "no-store" });
    if (res.status === 404) return null;
    if (!res.ok) throw new Error(await errorText(res));
    return new Uint8Array(await res.arrayBuffer());
  }

  let pending = Promise.resolve();
  function uploadSrm(data, keepalive) {
    if (!info || !info.saves_in || !data || !data.length) return;
    const bytes = new Uint8Array(data);
    if (same(bytes, lastSrm)) return;
    pending = pending.then(async () => {
      if (same(bytes, lastSrm)) return;
      note(T.saving);
      try {
        await put("srm", bytes, keepalive);
        lastSrm = bytes;
        note(T.saved + " · " + new Date().toLocaleTimeString());
      } catch (e) {
        note(T.saveFailed + ": " + e.message);
      }
    });
  }

  function writeSrm(bytes) {
    const emu = window.EJS_emulator;
    const gm = emu && emu.gameManager;
    if (!gm) return;
    const path = gm.getSaveFilePath();
    const parts = path.split("/");
    let dir = "";
    for (let i = 0; i < parts.length - 1; i++) {
      if (!parts[i]) continue;
      dir += "/" + parts[i];
      if (!gm.FS.analyzePath(dir).exists) gm.FS.mkdir(dir);
    }
    if (gm.FS.analyzePath(path).exists) gm.FS.unlink(path);
    gm.FS.writeFile(path, bytes);
    gm.loadSaveFiles();
  }

  async function restoreSrm() {
    if (!info || !info.has_srm) return;
    try {
      const bytes = await get("srm");
      if (bytes) {
        writeSrm(bytes);
        lastSrm = bytes;
        message(T.loaded);
      }
    } catch (e) {
      note(T.saveFailed + ": " + e.message);
    }
  }

  function message(text) {
    const emu = window.EJS_emulator;
    if (emu && typeof emu.displayMessage === "function") emu.displayMessage(text);
  }

  // Bij weggaan of naar de achtergrond: het batterijgeheugen nog eens wegschrijven
  function flush() {
    const emu = window.EJS_emulator;
    if (!emu || !emu.started || !emu.gameManager) return;
    try {
      uploadSrm(emu.gameManager.getSaveFile(), true);
    } catch {
      /* de core is al weg */
    }
  }
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") flush();
  });
  window.addEventListener("pagehide", flush);

  // -- Starten ---------------------------------------------------------------------------------

  async function start() {
    const res = await fetch(base, { credentials: "omit", cache: "no-store" });
    if (!res.ok) {
      fail(T.failed + ":\n" + (await errorText(res)));
      return;
    }
    info = await res.json();
    document.title = info.name + " · " + info.system_name;
    $("title").textContent = info.name;
    $("system").textContent = info.system_name;
    note(info.saves_in === "library" ? T.inLibrary : info.saves_in === "own" ? T.inOwn : T.nowhere);
    if (info.threads && typeof window.SharedArrayBuffer !== "function") {
      fail(T.isolation);
      return;
    }

    const options = {
      // Elke minuut het batterijgeheugen wegschrijven (event saveSaveFiles → de bibliotheek)
      "save-save-interval": "60",
      webgl2Enabled: info.webgl2 || info.threads ? "enabled" : "disabled",
    };
    if (info.shader) options.shader = info.shader;

    window.EJS_player = "#game";
    window.EJS_core = info.core;
    window.EJS_gameName = info.name;
    window.EJS_gameUrl = info.rom.url;
    window.EJS_pathtodata = "/emulator/data/";
    window.EJS_threads = Boolean(info.threads);
    window.EJS_color = "#3b82f6";
    window.EJS_backgroundColor = "#000";
    window.EJS_defaultOptions = options;
    window.EJS_disableAutoLang = true;
    if (info.bios) window.EJS_biosUrl = info.bios.url;
    if (info.extra && info.extra.length) {
      const files = {};
      for (const f of info.extra) files["/" + f.name] = f.url;
      window.EJS_externalFiles = files;
    }
    // Geen netplay, geen advertenties, geen CDN: alles komt van deze server
    window.EJS_Buttons = { netplay: false };

    window.EJS_onGameStart = () => {
      void restoreSrm();
      const emu = window.EJS_emulator;
      emu.on("saveSaveFiles", (data) => uploadSrm(data, false));
    };
    if (info.saves_in) {
      window.EJS_onSaveState = async ({ state }) => {
        try {
          await put("state", new Uint8Array(state));
          info.has_state = true;
          message(info.saves_in === "library" ? T.stateSaved : T.stateOwn);
        } catch (e) {
          message(T.stateFailed + ": " + e.message);
        }
      };
      window.EJS_onLoadState = async () => {
        try {
          const bytes = await get("state");
          if (!bytes) {
            message(T.noState);
            return;
          }
          window.EJS_emulator.gameManager.loadState(bytes);
          message(T.loaded);
        } catch (e) {
          message(T.stateFailed + ": " + e.message);
        }
      };
      window.EJS_onSaveSave = ({ save }) => {
        if (save) uploadSrm(save, false);
      };
      window.EJS_onLoadSave = async () => {
        try {
          const bytes = await get("srm");
          if (!bytes) {
            message(T.noSave);
            return;
          }
          writeSrm(bytes);
          lastSrm = bytes;
          message(T.loaded);
        } catch (e) {
          message(T.saveFailed + ": " + e.message);
        }
      };
    }

    const script = document.createElement("script");
    script.src = "/emulator/data/loader.js";
    document.body.appendChild(script);
  }

  start().catch((e) => fail(T.failed + ":\n" + e.message));
})();
