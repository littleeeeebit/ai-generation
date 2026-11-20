//! The shell starts the Python backend, hands its URL to the webview, and stops it on exit.
//!
//! "Sidecar" means the U1 decision (the app owns the backend's lifetime), not Tauri's
//! `Command.sidecar`: that only runs `bundle.externalBin` binaries, which a conda env's
//! python.exe is not. Spawning from Rust also keeps process spawning out of the webview.
//!
//! A backend that exits with RESTART_EXIT (POST /restart, after a settings change) is started
//! again with the same environment; any other exit stops it, as before.

use std::io::{BufRead, BufReader, Read};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Condvar, Mutex};
use std::thread;
use std::time::Duration;

use tauri::{Manager, RunEvent};

/// Overridden by `{"python": "..."}` in `<app config dir>/backend.json`.
const DEFAULT_PYTHON: &str = r"C:\Users\dasdk\anaconda3\envs\ai-generation\python.exe";
const READY_TIMEOUT: Duration = Duration::from_secs(60);
const STDERR_KEEP: usize = 32 * 1024;
/// studio.api.app.RESTART_EXIT.
/// Only POST /restart exits with it, so a respawn follows a user's press and cannot loop.
const RESTART_EXIT: i32 = 75;

/// One backend start: its number, and Ok(base url) on STUDIO_READY or Err(reason) if it never
/// gets there (None while starting).
#[derive(Default)]
struct Ready {
    generation: u32,
    result: Option<Result<String, String>>,
}

#[derive(Default)]
struct Backend {
    child: Mutex<Option<Child>>,
    ready: Mutex<Ready>,
    ready_cv: Condvar,
    /// Tail of the backend's stderr, shown on the error screen.
    stderr: Mutex<String>,
}

impl Backend {
    /// Settles start `generation` once; a later start's news is not overwritten by an older one.
    fn settle(&self, generation: u32, result: Result<String, String>) {
        let mut ready = self.ready.lock().unwrap();
        if ready.generation == generation && ready.result.is_none() {
            ready.result = Some(result);
            self.ready_cv.notify_all();
        }
    }

    /// A new start: those waiting for one past the last see it.
    fn next(&self) -> u32 {
        let mut ready = self.ready.lock().unwrap();
        ready.generation += 1;
        ready.result = None;
        self.ready_cv.notify_all();
        ready.generation
    }

    fn with_stderr(&self, reason: &str) -> String {
        format!("{reason}\n\n{}", self.stderr.lock().unwrap())
    }
}

#[derive(serde::Serialize)]
struct BackendUrl {
    url: String,
    generation: u32,
}

/// Called by the webview at boot, and after POST /restart with the generation it had (`after`):
/// waits for a backend started later than that (or its failure).
#[tauri::command]
async fn backend_url(state: tauri::State<'_, Arc<Backend>>, after: Option<u32>) -> Result<BackendUrl, String> {
    let backend = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let ready = backend.ready.lock().unwrap();
        let (ready, _) = backend
            .ready_cv
            .wait_timeout_while(ready, READY_TIMEOUT, |r| {
                r.result.is_none() || after.is_some_and(|a| r.generation <= a)
            })
            .unwrap();
        match (&ready.result, after.is_some_and(|a| ready.generation <= a)) {
            (Some(Ok(url)), false) => Ok(BackendUrl { url: url.clone(), generation: ready.generation }),
            (Some(Err(reason)), false) => Err(backend.with_stderr(reason)),
            _ => Err(backend.with_stderr("the backend did not report STUDIO_READY within 60 s")),
        }
    })
    .await
    .map_err(|e| e.to_string())?
}

fn python_path(app: &tauri::AppHandle) -> String {
    app.path()
        .app_config_dir()
        .ok()
        .and_then(|dir| std::fs::read_to_string(dir.join("backend.json")).ok())
        .and_then(|text| serde_json::from_str::<serde_json::Value>(&text).ok())
        .and_then(|v| v["python"].as_str().map(String::from))
        .unwrap_or_else(|| DEFAULT_PYTHON.to_string())
}

#[tauri::command]
async fn panorama_preview(window: tauri::WebviewWindow, channel: String) -> Result<(), String> {
    if window.label() != "main" || channel.len() != 36 || !channel.bytes().all(|c| c.is_ascii_hexdigit() || c == b'-') {
        return Err("Invalid preview channel".into());
    }
    let app = window.app_handle();
    if let Some(old) = app.get_webview_window("panorama-preview") {
        old.destroy().map_err(|e| e.to_string())?;
    }
    tauri::WebviewWindowBuilder::new(app, "panorama-preview",
        tauri::WebviewUrl::App(format!("index.html?panorama-preview={channel}").into()))
        .parent(&window).map_err(|e| e.to_string())?
        .title("파노라마 미리보기").inner_size(800.0, 600.0)
        .build().map(|_| ()).map_err(|e| e.to_string())
}

/// Lines as lossy UTF-8, so a stray byte never stops the drain (a full pipe would block Python).
fn for_each_line(reader: impl Read, mut f: impl FnMut(String)) {
    let mut reader = BufReader::new(reader);
    let mut buf = Vec::new();
    while matches!(reader.read_until(b'\n', &mut buf), Ok(n) if n > 0) {
        f(String::from_utf8_lossy(&buf).trim_end().to_string());
        buf.clear();
    }
}

fn spawn_backend(app: &tauri::AppHandle, backend: Arc<Backend>) {
    let generation = backend.next();
    let python = python_path(app);
    let mut cmd = Command::new(&python);
    // --exit-on-stdin-eof: we hold stdin, so if this process dies the backend follows.
    cmd.args(["-m", "studio.server", "--exit-on-stdin-eof"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    let mut child = match cmd.spawn() {
        Ok(child) => child,
        Err(e) => return backend.settle(generation, Err(format!("could not start {python}: {e}"))),
    };

    let stderr = child.stderr.take().unwrap();
    let b = backend.clone();
    thread::spawn(move || {
        for_each_line(stderr, |line| {
            let mut tail = b.stderr.lock().unwrap();
            tail.push_str(&line);
            tail.push('\n');
            if tail.len() > 2 * STDERR_KEEP {
                let mut cut = tail.len() - STDERR_KEEP;
                while !tail.is_char_boundary(cut) {
                    cut += 1;
                }
                tail.drain(..cut);
            }
        })
    });

    let stdout = child.stdout.take().unwrap();
    let b = backend.clone();
    let app = app.clone();
    thread::spawn(move || {
        for_each_line(stdout, |line| {
            if let Some(port) = line.strip_prefix("STUDIO_READY port=") {
                b.settle(generation, Ok(format!("http://127.0.0.1:{}", port.trim())));
            }
        });
        b.settle(generation, Err("the backend exited before it was ready".into()));
        // stdout closed: the process is ending. Out of the mutex before waiting, so the exit
        // handler never blocks on it.
        let child = b.child.lock().unwrap().take();
        let code = child.and_then(|mut c| c.wait().ok()).and_then(|s| s.code());
        if code == Some(RESTART_EXIT) {
            spawn_backend(&app, b);
        }
    });

    *backend.child.lock().unwrap() = Some(child);
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let backend = Arc::new(Backend::default());
    tauri::Builder::default()
        .manage(backend.clone())
        .invoke_handler(tauri::generate_handler![backend_url, panorama_preview])
        .setup(move |app| {
            spawn_backend(app.handle(), backend);
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building the app")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                // Phase 1 has no grandchildren; phase 5 (SeedVR2 subprocess) must kill the tree.
                let state = app.state::<Arc<Backend>>();
                let child = state.child.lock().unwrap().take();
                if let Some(mut child) = child {
                    let _ = child.kill();
                    let _ = child.wait();
                }
            }
        });
}
