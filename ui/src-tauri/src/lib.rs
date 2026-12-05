//! Desktop shell. Owns the window, the native folder dialog and the lifecycle of the
//! local Python analysis engine (127.0.0.1:47815).

use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command};
use std::sync::Mutex;
use std::time::Duration;

use tauri::{Manager, RunEvent};

const ENGINE_ADDR: &str = "127.0.0.1:47815";

struct Engine(Mutex<Option<Child>>);

fn engine_running() -> bool {
    let addr: SocketAddr = ENGINE_ADDR.parse().unwrap();
    TcpStream::connect_timeout(&addr, Duration::from_millis(150)).is_ok()
}

/// Engine directory: $DJINT_ENGINE_DIR, else <repo>/engine (development layout).
fn engine_dir() -> PathBuf {
    std::env::var_os("DJINT_ENGINE_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(concat!(env!("CARGO_MANIFEST_DIR"), "/../../engine")))
}

fn spawn_engine() -> Option<Child> {
    if engine_running() {
        eprintln!("[dj-intelligence] engine already running on {ENGINE_ADDR}; reusing it");
        return None;
    }
    let dir = engine_dir();
    let python = dir.join(".venv/bin/python");
    if !python.exists() {
        eprintln!(
            "[dj-intelligence] engine venv missing at {}. Run `uv sync` in the engine folder.",
            python.display()
        );
        return None;
    }
    match Command::new(&python)
        .args(["-m", "djint", "serve"])
        .current_dir(&dir)
        .env("DJINT_PARENT_PID", std::process::id().to_string())
        .spawn() {
        Ok(child) => {
            eprintln!("[dj-intelligence] engine started (pid {})", child.id());
            Some(child)
        }
        Err(e) => {
            eprintln!("[dj-intelligence] could not start engine: {e}");
            None
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .setup(|app| {
            app.manage(Engine(Mutex::new(spawn_engine())));
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building DJ Intelligence");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            if let Some(state) = handle.try_state::<Engine>() {
                if let Some(mut child) = state.0.lock().unwrap().take() {
                    let _ = child.kill();
                    let _ = child.wait();
                }
            }
        }
    });
}
