// ==UserScript==
// @name         Click'n'Load for the downloader
// @namespace    media-platform
// @version      1.0
// @description  Sends the links of a Click'n'Load button to the downloader of your platform
// @match        *://*/*
// @run-at       document-start
// @grant        none
// ==/UserScript==
(() => {
  "use strict";
  const base = __BASE__;
  if (location.origin === base) return;
  const LOCAL = /^https?:\/\/(127\.0\.0\.1|localhost):9666(\/.*)?$/i;
  const FIELDS = ["crypted", "jk", "urls", "passwords", "package"];

  function hand(fields) {
    const out = {};
    for (const name of FIELDS) if (typeof fields[name] === "string" && fields[name]) out[name] = fields[name];
    if (!out.crypted && !out.urls) return;
    // After the #, so the links do not reach the server until you start them yourself
    const bytes = new TextEncoder().encode(JSON.stringify(out));
    let text = "";
    for (const b of bytes) text += String.fromCharCode(b);
    const url = base + "/downloader#cnl=" + encodeURIComponent(btoa(text));
    if (window.open(url, "_blank")) return;
    // The browser blocked the new tab: a link to click instead
    const a = document.createElement("a");
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener";
    a.textContent = "Click'n'Load →";
    a.style.cssText =
      "position:fixed;right:16px;bottom:16px;z-index:2147483647;padding:12px 16px;" +
      "background:#1a56db;color:#fff;font:16px sans-serif;border-radius:8px";
    a.addEventListener("click", () => a.remove());
    document.body.append(a);
  }

  const read = (body) => {
    if (typeof body === "string") body = new URLSearchParams(body);
    if (!(body instanceof URLSearchParams || body instanceof FormData)) return {};
    return Object.fromEntries([...body].filter(([, v]) => typeof v === "string"));
  };
  const target = (url) => {
    try {
      const full = new URL(url, location.href).href;
      return LOCAL.test(full) ? full : null;
    } catch {
      return null;
    }
  };

  // Websites look for this before they show the button
  window.jdownloader = true;

  // A form, sent by a button or by the page itself
  const form = (f, submitter) => {
    const own = submitter?.getAttribute("formaction");
    if (!target(own || f.getAttribute("action") || "")) return false;
    hand(read(new FormData(f)));
    return true;
  };
  document.addEventListener(
    "submit",
    (e) => {
      if (e.target instanceof HTMLFormElement && form(e.target, e.submitter)) {
        e.preventDefault();
        e.stopImmediatePropagation();
      }
    },
    true,
  );
  const submit = HTMLFormElement.prototype.submit;
  HTMLFormElement.prototype.submit = function () {
    if (!form(this)) submit.call(this);
  };

  // fetch and XMLHttpRequest
  const answer = (url) => (url.endsWith("/jdcheck.js") ? "jdownloader=true;" : url.includes("/flash/add") ? "success" : "JDownloader");
  const realFetch = window.fetch;
  window.fetch = function (input, init) {
    const url = target(input instanceof Request ? input.url : String(input));
    if (!url) return realFetch.apply(this, arguments);
    if (init?.body) hand(read(init.body));
    return Promise.resolve(new Response(answer(url), { status: 200 }));
  };
  const open = XMLHttpRequest.prototype.open;
  const send = XMLHttpRequest.prototype.send;
  const caught = new WeakMap();
  XMLHttpRequest.prototype.open = function (_method, url) {
    const hit = target(String(url));
    if (hit) caught.set(this, hit);
    else caught.delete(this);
    return open.apply(this, arguments);
  };
  XMLHttpRequest.prototype.send = function (body) {
    const url = caught.get(this);
    if (!url) return send.apply(this, arguments);
    if (body) hand(read(body));
    const text = answer(url);
    for (const [name, value] of Object.entries({ readyState: 4, status: 200, responseText: text, response: text })) {
      Object.defineProperty(this, name, { configurable: true, value });
    }
    setTimeout(() => {
      for (const name of ["readystatechange", "load", "loadend"]) this.dispatchEvent(new Event(name));
    });
  };
})();
