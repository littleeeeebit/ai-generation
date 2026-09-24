//! The shell starts the Python backend, hands its URL to the webview, and stops it on exit.
//!
//! "Sidecar" means the U1 decision (the app owns the backend's lifetime), not Tauri's
//! `Command.sidecar`: that only runs `bundle.externalBin` binaries, which a conda env's
//! python.exe is not. Spawning from Rust also keeps process spawning out of the webview.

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

#[derive(Default)]
struct Backend {
    child: Mutex<Option<Child>>,
    /// Set once: Ok(base url) on STUDIO_READY, Err(reason) if the backend never gets there.
    ready: Mutex<Option<Result<String, String>>>,
    ready_cv: Condvar,
    /// Tail of the backend's stderr, shown on the error screen.
    stderr: Mutex<String>,
}

impl Backend {
    fn settle(&self, result: Result<String, String>) {
        let mut ready = self.ready.lock().unwrap();
        if ready.is_none() {
            *ready = Some(result);
            self.ready_cv.notify_all();
        }
    }

    fn with_stderr(&self, reason: &str) -> String {
        format!("{reason}\n\n{}", self.stderr.lock().unwrap())
    }
}

/// Called once by the webview at boot; waits for the backend (or its failure).
#[tauri::command]
async fn backend_url(state: tauri::State<'_, Arc<Backend>>) -> Result<String, String> {
    let backend = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let ready = backend.ready.lock().unwrap();
        let (ready, _) = backend
            .ready_cv
            .wait_timeout_while(ready, READY_TIMEOUT, |r| r.is_none())
            .unwrap();
        match ready.clone() {
            Some(Ok(url)) => Ok(url),
            Some(Err(reason)) => Err(backend.with_stderr(&reason)),
            None => Err(backend.with_stderr("the backend did not report STUDIO_READY within 60 s")),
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
        Err(e) => return backend.settle(Err(format!("could not start {python}: {e}"))),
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
    thread::spawn(move || {
        for_each_line(stdout, |line| {
            if let Some(port) = line.strip_prefix("STUDIO_READY port=") {
                b.settle(Ok(format!("http://127.0.0.1:{}", port.trim())));
            }
        });
        b.settle(Err("the backend exited before it was ready".into()));
    });

    *backend.child.lock().unwrap() = Some(child);
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let backend = Arc::new(Backend::default());
    tauri::Builder::default()
        .manage(backend.clone())
        .invoke_handler(tauri::generate_handler![backend_url])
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
