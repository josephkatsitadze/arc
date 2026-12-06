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

/// How to start the engine: (python, working dir, models dir).
/// A downloaded ARC.app carries its own Python, engine and models in
/// Contents/Resources/engine (put there by scripts/build-macos.sh); a development build
/// uses $DJINT_ENGINE_DIR, else <repo>/engine and its .venv.
fn engine_cmd(resources: Option<PathBuf>) -> Option<(PathBuf, PathBuf, Option<PathBuf>)> {
    if let Some(res) = resources {
        let root = res.join("engine");
        let python = root.join("python/bin/python3.12");
        if python.exists() {
            let models = root.join("models");
            return Some((python, root, models.exists().then_some(models)));
        }
    }
    // development: the repository's engine folder, found next to the build output
    // (<repo>/ui/src-tauri/target/...), so no path of the build machine is compiled in
    let dev = std::env::var_os("DJINT_ENGINE_DIR").map(PathBuf::from).or_else(|| {
        let exe = std::env::current_exe().ok()?;
        exe.ancestors()
            .map(|a| a.join("engine"))
            .find(|e| e.join(".venv/bin/python").exists())
    });
    if let Some(dir) = dev {
        let python = dir.join(".venv/bin/python");
        if python.exists() {
            return Some((python, dir, None));
        }
    }
    eprintln!("[arc] engine not found: no bundled Python and no engine/.venv. Run `uv sync` in the engine folder.");
    None
}

fn spawn_engine(resources: Option<PathBuf>) -> Option<Child> {
    if engine_running() {
        eprintln!("[arc] engine already running on {ENGINE_ADDR}; reusing it");
        return None;
    }
    let (python, dir, models) = engine_cmd(resources)?;
    let mut cmd = Command::new(&python);
    cmd.args(["-m", "djint", "serve"])
        .current_dir(&dir)
        .env("DJINT_PARENT_PID", std::process::id().to_string())
        // the app bundle is read-only and signed: never write .pyc files into it
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .env_remove("PYTHONHOME")
        .env_remove("PYTHONPATH");
    if let Some(m) = models {
        if std::env::var_os("DJINT_MODELS").is_none() {
            cmd.env("DJINT_MODELS", m);
        }
    }
    match cmd.spawn() {
        Ok(child) => {
            eprintln!("[arc] engine started (pid {}) from {}", child.id(), python.display());
            Some(child)
        }
        Err(e) => {
            eprintln!("[arc] could not start engine: {e}");
            None
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .setup(|app| {
            let resources = app.path().resource_dir().ok();
            app.manage(Engine(Mutex::new(spawn_engine(resources))));
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building ARC");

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
