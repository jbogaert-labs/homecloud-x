//! Het eigen venster van de app (0.5.0): Overzicht, Bestanden, Media, Meldingen en Instellingen
//! in ui/index.html, met de API van het platform via deze commando's. De login blijft in Rust:
//! het venster ziet nooit een token. Alleen paden onder /api/v1/ (geen "..", geen ander adres),
//! zodat het venster niets anders kan vragen dan de app zelf.

use crate::{config, log, taal, Shared};
use base64::Engine;
use reqwest::Method;
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use tauri::{AppHandle, State, Url};

/// Mag het venster dit pad vragen? (puur, getest)
pub fn allowed(path: &str) -> bool {
    path.starts_with("/api/v1/")
        && !path.contains("..")
        && !path.contains("//")
        && !path.contains('\\')
        && !path.chars().any(|c| c.is_control())
}

/// Een pagina van het platform die het venster mag openen (de speler, een map in de web-app).
pub fn page_allowed(path: &str) -> bool {
    path.starts_with('/') && !path.starts_with("//") && !path.contains('\\') && !path.contains("..")
}

fn check(path: &str) -> Result<(), String> {
    if allowed(path) {
        Ok(())
    } else {
        Err(taal::t(
            "Dit adres mag het venster niet vragen",
            "The window may not request this address",
        )
        .into())
    }
}

#[tauri::command]
pub async fn api_get(app: State<'_, Shared>, path: String) -> Result<serde_json::Value, String> {
    check(&path)?;
    app.api
        .json(Method::GET, &path, None)
        .await
        .map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn api_send(
    app: State<'_, Shared>,
    method: String,
    path: String,
    body: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    check(&path)?;
    let method = match method.as_str() {
        "POST" => Method::POST,
        "PUT" => Method::PUT,
        "PATCH" => Method::PATCH,
        "DELETE" => Method::DELETE,
        _ => return Err("method".into()),
    };
    app.api
        .json(method, &path, body)
        .await
        .map_err(|e| e.to_string())
}

/// Posters en voorbeelden, als data-URL (het venster kan geen token meesturen). Een kleine cache
/// in het geheugen: een rij posters vraagt niet elke keer opnieuw.
static IMAGES: Mutex<Option<HashMap<String, String>>> = Mutex::new(None);
const IMAGE_CACHE: usize = 300;

#[tauri::command]
pub async fn api_image(app: State<'_, Shared>, path: String) -> Result<String, String> {
    check(&path)?;
    if let Some(hit) = IMAGES
        .lock()
        .ok()
        .and_then(|c| c.as_ref()?.get(&path).cloned())
    {
        return Ok(hit);
    }
    let (kind, bytes) = app.api.image(&path).await.map_err(|e| e.to_string())?;
    let url = format!(
        "data:{kind};base64,{}",
        base64::engine::general_purpose::STANDARD.encode(bytes)
    );
    if let Ok(mut cache) = IMAGES.lock() {
        let map = cache.get_or_insert_with(HashMap::new);
        if map.len() >= IMAGE_CACHE {
            map.clear();
        }
        map.insert(path, url.clone());
    }
    Ok(url)
}

/// Een vrije naam in `dir`: "foto.jpg", anders "foto (2).jpg" ... (puur, getest via `free_name`).
pub fn free_name(dir: &Path, name: &str, exists: impl Fn(&Path) -> bool) -> PathBuf {
    let clean: String = name
        .chars()
        .map(|c| {
            if "/\\:*?\"<>|".contains(c) || c.is_control() {
                '_'
            } else {
                c
            }
        })
        .collect();
    let clean = if clean.trim().is_empty() {
        "download".to_owned()
    } else {
        clean
    };
    let first = dir.join(&clean);
    if !exists(&first) {
        return first;
    }
    let (stem, ext) = match clean.rfind('.') {
        Some(i) if i > 0 => (&clean[..i], &clean[i..]),
        _ => (clean.as_str(), ""),
    };
    (2..10_000)
        .map(|n| dir.join(format!("{stem} ({n}){ext}")))
        .find(|p| !exists(p))
        .unwrap_or(first)
}

/// Een bestand van het platform naar Downloads, en meteen openen (`open`) of tonen in de map.
#[tauri::command]
pub async fn download_file(
    app: State<'_, Shared>,
    id: String,
    name: String,
    open: bool,
) -> Result<String, String> {
    if !id.chars().all(|c| c.is_ascii_hexdigit() || c == '-') {
        return Err("id".into());
    }
    let dir = dirs::download_dir().unwrap_or_else(std::env::temp_dir);
    let target = free_name(&dir, &name, |p| p.exists());
    app.api
        .download(&id, &target)
        .await
        .map_err(|e| e.to_string())?;
    crate::api::transfer_done();
    if open {
        open_path(&target).map_err(|e| e.to_string())?;
    } else if let Some(parent) = target.parent() {
        let _ = open_path(parent);
    }
    Ok(target.display().to_string())
}

/// Bestanden van deze computer kiezen en uploaden naar map `folder`; geeft het aantal terug.
#[tauri::command]
pub async fn upload_files(
    handle: AppHandle,
    app: State<'_, Shared>,
    folder: String,
) -> Result<usize, String> {
    use tauri_plugin_dialog::DialogExt;
    if !folder.chars().all(|c| c.is_ascii_hexdigit() || c == '-') {
        return Err("folder".into());
    }
    let Some(picked) = handle.dialog().file().blocking_pick_files() else {
        return Ok(0);
    };
    let mut done = 0;
    for p in picked {
        let Ok(path) = p.into_path() else { continue };
        let Some(name) = path.file_name().and_then(|n| n.to_str()).map(str::to_owned) else {
            continue;
        };
        match app.api.upload(&folder, &name, &path, "rename", None).await {
            Ok(_) => done += 1,
            Err(e) => {
                log::line(&format!("uploaden {name}: {e:#}"));
                crate::api::transfer_done();
                return Err(e.to_string());
            }
        }
    }
    crate::api::transfer_done();
    Ok(done)
}

/// Een pagina van het platform in het venster (de speler, Gesprekken ...). Terug naar de app:
/// het systeemvak (Overzicht) of de knop van de web-app.
#[tauri::command]
pub fn open_web(window: tauri::WebviewWindow, path: String) -> Result<(), String> {
    if !page_allowed(&path) {
        return Err("path".into());
    }
    let server = config::load()
        .server
        .ok_or(taal::t("Geen platform gekozen", "No platform chosen"))?;
    let url = Url::parse(&format!("{}{}", server.trim_end_matches('/'), path))
        .map_err(|e| e.to_string())?;
    window.navigate(url).map_err(|e| e.to_string())
}

/// Een bestand of map openen met het standaardprogramma van het systeem.
pub fn open_path(path: &Path) -> std::io::Result<()> {
    let mut cmd = if cfg!(target_os = "windows") {
        let mut c = std::process::Command::new("explorer");
        c.arg(path);
        c
    } else if cfg!(target_os = "macos") {
        let mut c = std::process::Command::new("open");
        c.arg(path);
        c
    } else {
        let mut c = std::process::Command::new("xdg-open");
        c.arg(path);
        c
    };
    cmd.spawn().map(|_| ())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn paden_voor_het_venster() {
        assert!(allowed("/api/v1/files/root"));
        assert!(allowed("/api/v1/search?q=foto&limit=50"));
        assert!(!allowed("/api/v1/../admin"));
        assert!(!allowed("https://elders.example/api/v1/x"));
        assert!(!allowed("/beheer"));
        assert!(!allowed("/api/v1//x"));
        assert!(page_allowed("/kijken/abc"));
        assert!(!page_allowed("//elders.example"));
        assert!(!page_allowed("https://elders.example"));
    }

    #[test]
    fn vrije_naam() {
        let dir = Path::new("/d");
        let taken = ["/d/foto.jpg", "/d/foto (2).jpg"];
        let exists = |p: &Path| taken.iter().any(|t| Path::new(t) == p);
        assert_eq!(
            free_name(dir, "foto.jpg", exists),
            Path::new("/d/foto (3).jpg")
        );
        assert_eq!(
            free_name(dir, "a/b.txt", |_| false),
            Path::new("/d/a_b.txt")
        );
        assert_eq!(free_name(dir, "", |_| false), Path::new("/d/download"));
    }
}
