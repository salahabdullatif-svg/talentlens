use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine as _};
use rand::RngCore;
use serde::{Deserialize, Serialize};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

#[derive(Clone, Serialize)]
pub struct EngineInfo {
    pub url: String,
    pub token: String,
}

#[derive(Default)]
enum Status {
    #[default]
    Starting,
    Ready(EngineInfo),
    Failed(String),
}

#[derive(Default)]
pub struct EngineState {
    status: Mutex<Status>,
    child: Mutex<Option<Child>>,
    stdin: Mutex<Option<ChildStdin>>,
}

#[derive(Serialize)]
struct Handshake<'a> {
    token: &'a str,
    data_dir: &'a Path,
    keyring: &'a str,
    allowed_origins: Vec<&'a str>,
}

#[derive(Deserialize)]
struct ReadyLine {
    event: String,
    port: Option<u16>,
    message: Option<String>,
}

fn new_token() -> String {
    let mut bytes = [0u8; 32];
    rand::rng().fill_bytes(&mut bytes);
    URL_SAFE_NO_PAD.encode(bytes)
}

/// How to launch the engine.
/// Release: the bundled `talentlens-engine` binary next to the app executable.
/// Debug: `TALENTLENS_ENGINE_CMD` if set, else the repository's engine virtualenv.
fn engine_command() -> Result<Command, String> {
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    let dir = exe.parent().ok_or("no executable directory")?;
    let bundled = dir.join(if cfg!(windows) {
        "talentlens-engine.exe"
    } else {
        "talentlens-engine"
    });
    if bundled.exists() {
        return Ok(Command::new(bundled));
    }
    if cfg!(debug_assertions) {
        if let Ok(cmd) = std::env::var("TALENTLENS_ENGINE_CMD") {
            let mut parts = cmd.split_whitespace();
            let mut c = Command::new(parts.next().ok_or("empty TALENTLENS_ENGINE_CMD")?);
            c.args(parts);
            return Ok(c);
        }
        let repo = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../../engine/.venv");
        let python = if cfg!(windows) {
            repo.join("Scripts/python.exe")
        } else {
            repo.join("bin/python")
        };
        if python.exists() {
            let mut c = Command::new(python);
            c.args(["-m", "talentlens_engine"]);
            return Ok(c);
        }
    }
    Err(format!("engine binary not found at {}", bundled.display()))
}

impl EngineState {
    pub fn start(&self, data_dir: &Path) -> Result<(), String> {
        let token = new_token();
        let mut cmd = engine_command()?;
        cmd.stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }
        let mut child = cmd.spawn().map_err(|e| format!("spawn failed: {e}"))?;

        let mut stdin = child.stdin.take().ok_or("no stdin")?;
        let mut allowed_origins = vec![
            "tauri://localhost",
            "http://tauri.localhost",
            "https://tauri.localhost",
        ];
        if cfg!(debug_assertions) {
            allowed_origins.push("http://localhost:5173"); // `tauri dev` serves the UI from Vite
        }
        let handshake = Handshake {
            token: &token,
            data_dir,
            keyring: "system",
            allowed_origins,
        };
        let line = serde_json::to_string(&handshake).map_err(|e| e.to_string())?;
        writeln!(stdin, "{line}")
            .and_then(|_| stdin.flush())
            .map_err(|e| e.to_string())?;

        let stdout = child.stdout.take().ok_or("no stdout")?;
        *self.child.lock().unwrap() = Some(child);
        *self.stdin.lock().unwrap() = Some(stdin); // kept open: closing it stops the engine

        let mut reader = BufReader::new(stdout);
        let mut first = String::new();
        reader.read_line(&mut first).map_err(|e| e.to_string())?;
        let ready: ReadyLine =
            serde_json::from_str(first.trim()).map_err(|e| format!("bad ready line: {e}"))?;
        match (ready.event.as_str(), ready.port) {
            ("ready", Some(port)) => {
                *self.status.lock().unwrap() = Status::Ready(EngineInfo {
                    url: format!("http://127.0.0.1:{port}"),
                    token,
                });
                // Drain any further stdout so the pipe never blocks the engine.
                std::thread::spawn(move || for _ in reader.lines() {});
                Ok(())
            }
            _ => Err(ready
                .message
                .unwrap_or_else(|| "engine did not report ready".into())),
        }
    }

    pub fn fail(&self, message: String) {
        *self.status.lock().unwrap() = Status::Failed(message);
    }

    pub async fn wait_ready(&self, timeout: Duration) -> Result<EngineInfo, String> {
        let deadline = Instant::now() + timeout;
        loop {
            match &*self.status.lock().unwrap() {
                Status::Ready(info) => return Ok(info.clone()),
                Status::Failed(msg) => return Err(msg.clone()),
                Status::Starting => {}
            }
            if Instant::now() > deadline {
                return Err("engine start timed out".into());
            }
            tokio::time::sleep(Duration::from_millis(100)).await;
        }
    }

    pub fn stop(&self) {
        self.stdin.lock().unwrap().take(); // EOF on stdin: engine exits cleanly
        if let Some(mut child) = self.child.lock().unwrap().take() {
            let deadline = Instant::now() + Duration::from_secs(3);
            while Instant::now() < deadline {
                if let Ok(Some(_)) = child.try_wait() {
                    return;
                }
                std::thread::sleep(Duration::from_millis(50));
            }
            let _ = child.kill();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tokens_are_long_and_unique() {
        let a = new_token();
        let b = new_token();
        assert_eq!(a.len(), 43);
        assert_ne!(a, b);
    }

    #[test]
    fn handshake_serializes_expected_fields() {
        let h = Handshake {
            token: "t",
            data_dir: Path::new("/x"),
            keyring: "system",
            allowed_origins: vec!["tauri://localhost"],
        };
        let v: serde_json::Value = serde_json::to_value(&h).unwrap();
        assert_eq!(v["keyring"], "system");
        assert_eq!(v["data_dir"], "/x");
    }
}
