#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

#[cfg(target_os = "macos")]
mod macos;
#[cfg(target_os = "macos")]
mod renamed_data;
mod worker_process;

use serde_json::{json, Value};
use std::{
    io::{BufRead, BufReader, Write},
    path::PathBuf,
    process::{Command, Stdio},
    time::Duration,
};
use tauri::{Emitter, Manager};
use worker_process::{Worker, Workers};

#[tauri::command]
async fn rpc(
    app: tauri::AppHandle,
    state: tauri::State<'_, Workers>,
    id: String,
    request: Value,
) -> Result<Value, String> {
    let worker = state.reserve(id.clone(), terminate)?;
    tauri::async_runtime::spawn_blocking(move || run_worker(app, worker, id, request))
        .await
        .map_err(|e| e.to_string())?
}

fn run_worker(
    app: tauri::AppHandle,
    mut worker: Worker,
    id: String,
    request: Value,
) -> Result<Value, String> {
    let app_data = app.path().app_data_dir().map_err(|e| e.to_string())?;
    std::fs::create_dir_all(&app_data).map_err(|e| e.to_string())?;
    let mut command;
    if cfg!(debug_assertions) {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .unwrap()
            .to_path_buf();
        command = Command::new(root.join(".venv/bin/python"));
        command
            .args(["-m", "otoutsushi.worker"])
            .current_dir(&root)
            .env("OTOUTSUSHI_MODELS", root.join(".runtime/models"));
    } else {
        let resource = app.path().resource_dir().map_err(|e| e.to_string())?;
        let internal = resource.join("worker/_internal");
        command = Command::new(resource.join("worker/otoutsushi-worker"));
        command
            // Frozen modules use paths relative to _internal for Numba's cache locator.
            .current_dir(&internal)
            .env("OTOUTSUSHI_MODELS", app_data.join("models"))
            .env("OTOUTSUSHI_BUNDLED_MODELS", resource.join("models"))
            .env("OTOUTSUSHI_FFMPEG", internal.join("ffmpeg"));
    }
    command
        // libmalloc keeps freed model activations resident; eight parallel separation
        // segments otherwise peak about 60% higher, with the same analysis time.
        .env("MallocSpaceEfficient", "1")
        .env("NUMBA_CACHE_DIR", app_data.join("numba-cache"))
        .env("MPLCONFIGDIR", app_data.join("matplotlib"))
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    let child = worker.spawn(command)?;
    let input = serde_json::to_vec(&request).map_err(|e| e.to_string())?;
    if let Some(mut stdin) = child.stdin.take() {
        // A worker that exits before reading the whole request breaks the pipe. Its
        // output, an error it wrote or none, says why better than the OS error.
        let _ = stdin.write_all(&input).and_then(|_| stdin.write_all(b"\n"));
    }
    let stdout = child
        .stdout
        .take()
        .ok_or("解析エンジンの応答がありません")?;
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        for line in BufReader::new(stdout).lines() {
            if tx.send(line).is_err() {
                break;
            }
        }
    });
    let mut result = Err("処理を中止しました、または解析エンジンが終了しました".to_string());
    loop {
        match rx.recv_timeout(Duration::from_secs(30)) {
            Ok(Ok(line)) => match worker_line(&line, &id) {
                WorkerLine::Done(done) => {
                    result = done;
                    break;
                }
                WorkerLine::Progress(event) => {
                    let _ = app.emit("worker", event);
                }
                WorkerLine::Ignored => {}
            },
            Err(std::sync::mpsc::RecvTimeoutError::Timeout) => {
                result = Err("解析エンジンの応答が30秒以上ありません。再実行してください".into());
                break;
            }
            _ => break,
        }
    }
    drop(worker);
    if let Ok(ref value) = result {
        if let Some(root) = value["root"].as_str() {
            app.asset_protocol_scope()
                .allow_directory(root, true)
                .map_err(|e| e.to_string())?;
        }
    }
    result
}

enum WorkerLine {
    Done(Result<Value, String>),
    Progress(Value),
    Ignored,
}

/// What one line of worker output means. Every line shows the worker is alive, but only
/// progress reaches the window: a heartbeat would clear the progress shown there.
fn worker_line(line: &str, id: &str) -> WorkerLine {
    let Ok(mut event) = serde_json::from_str::<Value>(line) else {
        return WorkerLine::Ignored;
    };
    match event["event"].as_str() {
        Some("result") => WorkerLine::Done(Ok(event["data"].clone())),
        Some("error") => WorkerLine::Done(Err(event["message"]
            .as_str()
            .unwrap_or("処理に失敗しました")
            .to_string())),
        // A string field means `event` is an object, which can take the RPC's id.
        Some("progress") => {
            event["id"] = json!(id);
            WorkerLine::Progress(event)
        }
        _ => WorkerLine::Ignored,
    }
}

fn terminate(pid: u32) {
    #[cfg(unix)]
    unsafe {
        libc::kill(-(pid as i32), libc::SIGKILL);
    }
    #[cfg(windows)]
    {
        let _ = Command::new("taskkill")
            .args(["/PID", &pid.to_string(), "/T", "/F"])
            .output();
    }
}

#[tauri::command]
fn cancel(state: tauri::State<'_, Workers>, id: String) -> Result<(), String> {
    state.cancel(&id)
}

#[tauri::command]
fn default_project_root(app: tauri::AppHandle, name: String) -> Result<String, String> {
    if !name.chars().all(|c| c.is_ascii_hexdigit() || c == '-') {
        return Err("プロジェクトIDが不正です".into());
    }
    Ok(app
        .path()
        .app_data_dir()
        .map_err(|e| e.to_string())?
        .join("projects")
        .join(name)
        .to_string_lossy()
        .to_string())
}

#[tauri::command]
fn projects_folder(app: tauri::AppHandle) -> Result<String, String> {
    Ok(app
        .path()
        .app_data_dir()
        .map_err(|e| e.to_string())?
        .join("projects")
        .to_string_lossy()
        .to_string())
}

#[tauri::command]
fn print_score(window: tauri::WebviewWindow) -> Result<(), String> {
    window.print().map_err(|e| e.to_string())
}

fn main() {
    #[cfg(target_os = "macos")]
    renamed_data::adopt_data_from_before_rename()
        .expect("Unable to move the songs saved before the rename");
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(Workers::default())
        .setup(|app| {
            #[cfg(target_os = "macos")]
            macos::install_quit_guard(app.handle())?;
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            rpc,
            cancel,
            default_project_root,
            projects_folder,
            print_score
        ])
        .on_window_event(|window, event| {
            if matches!(event, tauri::WindowEvent::Destroyed) {
                let workers = window.state::<Workers>();
                let _ = workers.cancel_all();
            }
        })
        .run(tauri::generate_context!())
        .expect("Unable to run Otoutsushi");
}

#[cfg(test)]
mod tests {
    use super::{worker_line, WorkerLine};
    use serde_json::{json, Value};

    #[test]
    fn only_progress_reaches_the_window_and_stray_output_is_ignored() {
        match worker_line(r#"{"event":"progress","fraction":0.5}"#, "job") {
            WorkerLine::Progress(event) => {
                assert_eq!(
                    event,
                    json!({"event": "progress", "fraction": 0.5, "id": "job"})
                )
            }
            _ => panic!("progress was not forwarded"),
        }
        // Not JSON objects, e.g. a native library printing to standard output.
        for line in [
            r#"{"event":"heartbeat"}"#,
            "0",
            r#""done""#,
            "[1]",
            "null",
            "text",
        ] {
            assert!(
                matches!(worker_line(line, "job"), WorkerLine::Ignored),
                "{line}"
            );
        }
        assert!(matches!(
            worker_line(r#"{"event":"result","data":{"ok":true}}"#, "job"),
            WorkerLine::Done(Ok(data)) if data == json!({"ok": true})
        ));
        assert!(matches!(
            worker_line(r#"{"event":"error","message":"保存できません"}"#, "job"),
            WorkerLine::Done(Err(message)) if message == "保存できません"
        ));
    }

    #[test]
    fn worker_json_preserves_note_float_values() {
        // Recorded note times and confidence must survive the native JSON bridge.
        let cases = [
            ("0.9984580498866213", 0.9984580498866213_f64),
            ("10.501839002267575", 10.501839002267575_f64),
            ("10.513448979591837", 10.513448979591837_f64),
            ("12.546478911564627", 12.546478911564627_f64),
            ("0.45966827869415283", 0.45966827869415283_f64),
            ("13.208247619047619", 13.208247619047619_f64),
            ("14.742048526077097", 14.742048526077097_f64),
        ];
        for (source, expected) in cases {
            let mut payload = format!(r#"{{"value":{source}}}"#);
            for _ in 0..3 {
                let parsed: Value = serde_json::from_str(&payload).unwrap();
                assert_eq!(
                    parsed["value"].as_f64().unwrap().to_bits(),
                    expected.to_bits(),
                    "native JSON bridge changed {source}"
                );
                payload = serde_json::to_string(&parsed).unwrap();
            }
        }
    }
}
