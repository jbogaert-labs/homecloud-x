//! Meldingen op de computer (0.5.0): het belletje van het platform (GET /api/v1/notifications) als
//! meldingen van Windows, macOS of Linux. Iemand deelde iets, een bericht of oproep in
//! Gesprekken, een herinnering, een download die klaar is ... De tekst maakt het platform in de
//! taal van de computer (Accept-Language, notify_text op de server).
//!
//! Meteen: de app houdt de live stroom open (SSE, /api/v1/events) en haalt de lijst op bij de
//! gebeurtenis "notification". Valt de stroom weg, dan opnieuw na 5 s, 10 s ... tot 5 minuten,
//! en om de 15 minuten toch een ronde. Wat al getoond is, onthoudt de app (het tijdstip van de
//! nieuwste, in de config): na een herstart geen oude meldingen opnieuw.
//!
//! Telefoon koppelen (0.6.0, plugin telefoon): een melding van je gekoppelde telefoon (gebeurtenis
//! "telefoon_melding") komt ook als melding van de computer, zolang het venster niet vooraan staat
//! (anders toont de web-app ze zelf rechtsonder).

use crate::{api, config, log, taal};
use anyhow::Result;
use serde::Deserialize;
use std::time::Duration;
use tauri::{AppHandle, Manager};
use tauri_plugin_notification::NotificationExt;

#[derive(Clone, Debug, Default, Deserialize, PartialEq)]
#[allow(dead_code)] // id en link: voor later (openen bij een klik), en de tests
pub struct Item {
    pub id: String,
    #[serde(default)]
    pub at: String,
    #[serde(default)]
    pub kind: String,
    #[serde(default)]
    pub link: Option<String>,
    #[serde(default)]
    pub read: bool,
    #[serde(default)]
    pub text: String,
    #[serde(default = "three")]
    pub priority: i64,
    #[serde(default = "yes")]
    pub push: bool,
}

fn three() -> i64 {
    3
}

fn yes() -> bool {
    true
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct List {
    #[serde(default)]
    pub items: Vec<Item>,
    #[serde(default)]
    pub unread: u64,
}

/// Een tijdstip van de server als sleutel om te vergelijken: "…:05Z" en "…:05.25Z" (de server laat
/// een fractie van nul weg) krijgen dezelfde vorm, "…:05.000000" en "…:05.250000".
pub fn at_key(at: &str) -> String {
    let at = at.trim_end_matches('Z');
    let at = at.strip_suffix("+00:00").unwrap_or(at);
    match at.split_once('.') {
        Some((head, frac)) => format!("{head}.{frac:0<6}"),
        None => format!("{at}.000000"),
    }
}

/// Welke meldingen nu op het scherm horen (puur, getest): ongelezen, mag buiten het belletje,
/// prioriteit 2 of hoger en nieuwer dan `seen` (de tijdstippen zijn ISO 8601 in UTC van de
/// server, dus als tekst te vergelijken). Oudste eerst.
pub fn fresh<'a>(items: &'a [Item], seen: Option<&str>) -> Vec<&'a Item> {
    let mut out: Vec<&Item> = items
        .iter()
        .filter(|n| !n.read && n.push && n.priority >= 2)
        .filter(|n| seen.is_none_or(|s| at_key(&n.at) > at_key(s)))
        .collect();
    out.sort_by_key(|n| at_key(&n.at));
    out
}

/// De titel van een melding per soort (de soorten van app/notify.py).
pub fn title(kind: &str) -> &'static str {
    match kind {
        "chat" => taal::t("Bericht", "Message"),
        "call" => taal::t("Oproep", "Call"),
        "share" => taal::t("Gedeeld met je", "Shared with you"),
        "comment" | "mention" => taal::t("Opmerking", "Comment"),
        "reminder" | "thuis" => taal::t("Herinnering", "Reminder"),
        "weer" => taal::t("Weer", "Weather"),
        "download" | "request" | "task" => taal::t("Media", "Media"),
        "new_device" | "virus" => taal::t("Beveiliging", "Security"),
        "todo" => taal::t("Taak", "Task"),
        _ => "HomeCloud-X",
    }
}

/// De tekst van het systeemvak-item: "Meldingen (3)".
pub fn menu_text(unread: u64) -> String {
    let word = taal::t("Meldingen", "Notifications");
    if unread == 0 {
        word.to_owned()
    } else if unread > 99 {
        format!("{word} (99+)")
    } else {
        format!("{word} ({unread})")
    }
}

/// Eén ronde: de lijst halen, nieuwe meldingen tonen, het aantal ongelezen teruggeven.
pub async fn check(handle: &AppHandle, api: &api::Api) -> Result<u64> {
    let list = api.notifications().await?;
    let cfg = config::load();
    if cfg.notifications_off {
        return Ok(list.unread);
    }
    let newest = list.items.iter().map(|n| at_key(&n.at)).max();
    match cfg.notify_seen.as_deref() {
        // De eerste keer (of na het inloggen): alleen onthouden tot waar, geen stortvloed
        None => {}
        Some(seen) => {
            for n in fresh(&list.items, Some(seen)) {
                let body = if n.text.is_empty() {
                    taal::t(
                        "Nieuwe melding op het platform",
                        "New notification on the platform",
                    )
                    .to_owned()
                } else {
                    n.text.clone()
                };
                let _ = handle
                    .notification()
                    .builder()
                    .title(title(&n.kind))
                    .body(body)
                    .show();
            }
        }
    }
    if let Some(newest) = newest {
        if cfg
            .notify_seen
            .as_deref()
            .is_none_or(|s| newest > at_key(s))
        {
            config::update(|c| c.notify_seen = Some(newest.clone()))?;
        }
    } else if cfg.notify_seen.is_none() {
        // Nog geen enkele melding: vanaf nu
        config::update(|c| c.notify_seen = Some(String::new()))?;
    }
    Ok(list.unread)
}

/// Een melding van de gekoppelde telefoon (de data van "telefoon_melding"): (titel, tekst), of None.
/// Puur, getest.
pub fn phone_note(data: &str) -> Option<(String, String)> {
    let v: serde_json::Value = serde_json::from_str(data).ok()?;
    let note = v.get("note")?;
    let text_of = |k: &str| {
        note.get(k)
            .and_then(|x| x.as_str())
            .unwrap_or("")
            .trim()
            .to_owned()
    };
    let app = {
        let name = text_of("app_name");
        if name.is_empty() {
            text_of("app")
        } else {
            name
        }
    };
    let device = v
        .get("device")
        .and_then(|x| x.as_str())
        .unwrap_or("")
        .trim();
    let title = text_of("title");
    let text = text_of("text");
    if title.is_empty() && text.is_empty() {
        return None;
    }
    let head = match (app.is_empty(), device.is_empty()) {
        (false, false) => format!("{app} · {device}"),
        (false, true) => app,
        (true, false) => device.to_owned(),
        (true, true) => taal::t("Telefoon", "Phone").to_owned(),
    };
    let body = match (title.is_empty(), text.is_empty()) {
        (false, false) => format!("{title}\n{text}"),
        (false, true) => title,
        _ => text,
    };
    Some((head, body.chars().take(400).collect()))
}

/// Een melding van de telefoon tonen, als de meldingen aan staan en het venster niet vooraan staat.
fn show_phone_note(handle: &AppHandle, data: &str) {
    if config::load().notifications_off {
        return;
    }
    let in_front = handle
        .get_webview_window("main")
        .map(|w| w.is_visible().unwrap_or(false) && w.is_focused().unwrap_or(false))
        .unwrap_or(false);
    if in_front {
        return;
    }
    if let Some((title, body)) = phone_note(data) {
        let _ = handle
            .notification()
            .builder()
            .title(title)
            .body(body)
            .show();
    }
}

/// Het aantal ongelezen in het systeemvak zetten (menu-item en tooltip blijven van de sync).
fn show_unread(handle: &AppHandle, unread: u64) {
    if let Some(item) = handle.try_state::<NotifyItem>() {
        let _ = item.0.set_text(menu_text(unread));
    }
}

/// Het menu-item "Meldingen (n)" van het systeemvak, om bij te werken.
pub struct NotifyItem(pub tauri::menu::MenuItem<tauri::Wry>);

/// De lus van de app: zolang ze draait, live verbonden als er iemand is ingelogd.
pub async fn run(handle: AppHandle, app: crate::Shared) {
    let api = &app.api;
    let mut backoff = Duration::from_secs(5);
    loop {
        if config::load().refresh_token.is_none() {
            tokio::time::sleep(Duration::from_secs(30)).await;
            continue;
        }
        match check(&handle, api).await {
            Ok(n) => show_unread(&handle, n),
            Err(e) => log::line(&format!("meldingen: {e:#}")),
        }
        let started = std::time::Instant::now();
        let ended = stream(&handle, api).await;
        if let Err(e) = &ended {
            log::line(&format!("meldingen, live stroom: {e:#}"));
        }
        if started.elapsed() > Duration::from_secs(60) {
            backoff = Duration::from_secs(5);
        }
        let wait = if ended.is_ok() {
            Duration::from_secs(1)
        } else {
            let w = backoff;
            backoff = (backoff * 2).min(Duration::from_secs(300));
            w
        };
        tokio::time::sleep(wait).await;
    }
}

/// De live stroom lezen tot de server ze sluit (token verlopen) of ze wegvalt. De server stuurt
/// om de 20 s een ping: valt er 60 s niets binnen, dan is de verbinding dood. Om de 15 minuten
/// stopt de app ze zelf, voor een ronde zonder stroom (een gemiste gebeurtenis).
async fn stream(handle: &AppHandle, api: &api::Api) -> Result<()> {
    let mut res = api.events().await?;
    let mut buf = String::new();
    let mut kind = String::new();
    let mut data = String::new();
    let until = tokio::time::Instant::now() + Duration::from_secs(15 * 60);
    loop {
        let chunk = tokio::select! {
            c = tokio::time::timeout(Duration::from_secs(60), res.chunk()) => c,
            _ = tokio::time::sleep_until(until) => return Ok(()),
        };
        let Some(bytes) = chunk.map_err(|_| anyhow::anyhow!("geen ping in 60 s"))?? else {
            return Ok(());
        };
        buf.push_str(&String::from_utf8_lossy(&bytes));
        while let Some(end) = buf.find('\n') {
            let line: String = buf.drain(..=end).collect();
            let line = line.trim_end_matches(['\r', '\n']);
            if line.is_empty() {
                if kind == "notification" {
                    match check(handle, api).await {
                        Ok(n) => show_unread(handle, n),
                        Err(e) => log::line(&format!("meldingen: {e:#}")),
                    }
                } else if kind == "telefoon_melding" {
                    show_phone_note(handle, &data);
                }
                kind.clear();
                data.clear();
            } else if let Some(v) = line.strip_prefix("event:") {
                kind = v.trim().to_owned();
            } else if let Some(v) = line.strip_prefix("data:") {
                if !data.is_empty() {
                    data.push('\n');
                }
                data.push_str(v.strip_prefix(' ').unwrap_or(v));
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn item(id: &str, at: &str) -> Item {
        Item {
            id: id.into(),
            at: at.into(),
            priority: 3,
            push: true,
            ..Default::default()
        }
    }

    #[test]
    fn nieuwe_meldingen() {
        let mut gelezen = item("b", "2026-12-18T10:02:00Z");
        gelezen.read = true;
        let mut stil = item("c", "2026-12-18T10:03:00Z");
        stil.push = false;
        let mut ruis = item("d", "2026-12-18T10:04:00Z");
        ruis.priority = 1;
        let items = vec![
            item("e", "2026-12-18T10:05:00Z"),
            ruis,
            stil,
            gelezen,
            item("a", "2026-12-18T10:01:00Z"),
            item("oud", "2026-12-18T09:00:00Z"),
        ];
        let ids: Vec<&str> = fresh(&items, Some("2026-12-18T09:30:00Z"))
            .iter()
            .map(|n| n.id.as_str())
            .collect();
        assert_eq!(ids, vec!["a", "e"]);
    }

    #[test]
    fn tijdstippen_vergelijken() {
        assert!(at_key("2026-12-18T10:00:00.5Z") > at_key("2026-12-18T10:00:00Z"));
        assert_eq!(at_key("2026-12-18T10:00:00Z"), "2026-12-18T10:00:00.000000");
        assert_eq!(
            at_key("2026-12-18T10:00:00.25+00:00"),
            "2026-12-18T10:00:00.250000"
        );
    }

    #[test]
    fn titels_en_menu() {
        assert_eq!(title("chat"), "Bericht");
        assert_eq!(title("iets"), "HomeCloud-X");
        assert_eq!(menu_text(0), "Meldingen");
        assert_eq!(menu_text(3), "Meldingen (3)");
        assert_eq!(menu_text(120), "Meldingen (99+)");
    }

    #[test]
    fn melding_van_de_telefoon() {
        let (t, b) = phone_note(
            r#"{"device_id":"x","device":"Pixel","note":{"key":"k","app":"org.w","app_name":"WhatsApp","title":"Mama","text":"Eten!"}}"#,
        )
        .unwrap();
        assert_eq!(t, "WhatsApp · Pixel");
        assert_eq!(b, "Mama\nEten!");
        let (t, b) = phone_note(r#"{"note":{"key":"k","app":"org.w","text":"Hoi"}}"#).unwrap();
        assert_eq!(t, "org.w");
        assert_eq!(b, "Hoi");
        assert!(phone_note(r#"{"note":{"key":"k","app":"x"}}"#).is_none());
        assert!(phone_note("geen json").is_none());
    }

    #[test]
    fn lijst_lezen() {
        let l: List = serde_json::from_str(
            r#"{"items":[{"id":"x","at":"2026-12-18T10:00:00Z","kind":"share","params":{},"link":null,"read":false}],"unread":1}"#,
        )
        .unwrap();
        assert_eq!(l.unread, 1);
        assert_eq!(l.items[0].priority, 3);
        assert!(l.items[0].push);
    }
}
