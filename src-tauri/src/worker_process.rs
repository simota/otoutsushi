//! Own each RPC's process group and registration from reservation through cleanup.

use std::{
    collections::HashMap,
    process::{Child, Command},
    sync::{Arc, Mutex},
};

struct Process {
    pid: Option<u32>,
    cancelled: bool,
    terminate: fn(u32),
}

type Registration = Arc<Mutex<Process>>;

#[derive(Default, Clone)]
pub struct Workers(Arc<Mutex<HashMap<String, Registration>>>);

impl Workers {
    pub fn reserve(&self, id: String, terminate: fn(u32)) -> Result<Worker, String> {
        if id.trim().is_empty() || id.len() > 128 {
            return Err("処理IDが不正です".into());
        }
        let mut running = self.0.lock().map_err(|e| e.to_string())?;
        if running.contains_key(&id) {
            return Err("同じ処理IDの操作が実行中です".into());
        }
        let process = Arc::new(Mutex::new(Process {
            pid: None,
            cancelled: false,
            terminate,
        }));
        running.insert(id.clone(), process.clone());
        Ok(Worker {
            id,
            process,
            workers: self.clone(),
            child: None,
        })
    }

    pub fn cancel(&self, id: &str) -> Result<(), String> {
        let process = self.0.lock().map_err(|e| e.to_string())?.get(id).cloned();
        if let Some(process) = process {
            cancel(&process)?;
        }
        Ok(())
    }

    pub fn cancel_all(&self) -> Result<(), String> {
        let processes: Vec<_> = self
            .0
            .lock()
            .map_err(|e| e.to_string())?
            .values()
            .cloned()
            .collect();
        // Do not hold the registry lock while a process is being stopped or reaped.
        for process in processes {
            cancel(&process)?;
        }
        Ok(())
    }
}

fn cancel(process: &Registration) -> Result<(), String> {
    let mut process = process.lock().map_err(|e| e.to_string())?;
    process.cancelled = true;
    if let Some(pid) = process.pid {
        (process.terminate)(pid);
    }
    Ok(())
}

pub struct Worker {
    id: String,
    process: Registration,
    workers: Workers,
    child: Option<Child>,
}

impl Worker {
    pub fn spawn(&mut self, mut command: Command) -> Result<&mut Child, String> {
        let mut process = self.process.lock().map_err(|e| e.to_string())?;
        if process.cancelled {
            return Err("処理を中止しました".into());
        }
        if self.child.is_some() {
            return Err("解析エンジンは既に起動しています".into());
        }
        #[cfg(unix)]
        {
            use std::os::unix::process::CommandExt;
            command.process_group(0);
        }
        let child = command
            .spawn()
            .map_err(|e| format!("解析エンジンを起動できません: {e}"))?;
        process.pid = Some(child.id());
        self.child = Some(child);
        Ok(self.child.as_mut().unwrap())
    }
}

impl Drop for Worker {
    fn drop(&mut self) {
        {
            let mut process = self.process.lock().unwrap_or_else(|e| e.into_inner());
            if let Some(mut child) = self.child.take() {
                // The terminal protocol event has already completed the operation.
                // Stop the group before reaping so no descendant outlives the RPC,
                // and even a worker that ignores SIGTERM cannot strand this thread.
                (process.terminate)(child.id());
                let _ = child.wait();
            }
            process.pid = None;
        }
        let mut running = self.workers.0.lock().unwrap_or_else(|e| e.into_inner());
        if running
            .get(&self.id)
            .is_some_and(|current| Arc::ptr_eq(current, &self.process))
        {
            running.remove(&self.id);
        }
    }
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use std::{
        io::{BufRead, BufReader, Read, Write},
        process::Stdio,
        sync::mpsc,
        time::{Duration, Instant},
    };

    fn terminate(pid: u32) {
        let _ = Command::new("/bin/kill")
            .args(["-KILL", "--", &format!("-{pid}")])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    }

    fn alive(pid: u32) -> bool {
        Command::new("/bin/kill")
            .args(["-0", &pid.to_string()])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .unwrap()
            .success()
    }

    fn shell(script: &str) -> Command {
        let mut command = Command::new("/bin/sh");
        command
            .args(["-c", script])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        command
    }

    #[test]
    fn duplicate_and_invalid_ids_are_rejected_before_spawn() {
        let workers = Workers::default();
        for id in ["", " "] {
            assert!(workers.reserve(id.into(), terminate).is_err());
        }
        let first = workers.reserve("same".into(), terminate).unwrap();
        assert!(workers.reserve("same".into(), terminate).is_err());
        drop(first);
        assert!(workers.reserve("same".into(), terminate).is_ok());
    }

    #[test]
    fn cancellation_before_spawn_is_not_lost() {
        let workers = Workers::default();
        let mut worker = workers.reserve("pending".into(), terminate).unwrap();
        workers.cancel("pending").unwrap();
        assert!(worker.spawn(shell("sleep 30")).is_err());
        assert!(worker.child.is_none());
        drop(worker);
        assert!(workers.0.lock().unwrap().is_empty());
    }

    #[test]
    fn failed_spawn_releases_the_registration() {
        let workers = Workers::default();
        let mut worker = workers.reserve("failed".into(), terminate).unwrap();
        assert!(worker
            .spawn(Command::new("/otoutsushi-nonexistent-test-worker"))
            .is_err());
        drop(worker);
        assert!(workers.0.lock().unwrap().is_empty());
    }

    #[test]
    fn input_write_failure_kills_reaps_and_releases_the_worker() {
        let workers = Workers::default();
        let mut pid = 0;
        let result = (|| -> std::io::Result<()> {
            let mut worker = workers.reserve("write".into(), terminate).unwrap();
            let child = worker
                .spawn(shell("exec 0<&-; printf 'ready\\n'; sleep 30"))
                .unwrap();
            pid = child.id();
            let mut ready = String::new();
            BufReader::new(child.stdout.take().unwrap()).read_line(&mut ready)?;
            assert_eq!(ready, "ready\n");
            child.stdin.take().unwrap().write_all(b"request\n")?;
            Ok(())
        })();
        assert!(result.is_err());
        assert!(pid > 0 && !alive(pid));
        assert!(workers.0.lock().unwrap().is_empty());
    }

    #[test]
    fn drop_stops_a_sigterm_ignoring_worker_and_its_decoder_child() {
        let workers = Workers::default();
        let mut worker = workers.reserve("tree".into(), terminate).unwrap();
        let child = worker
            .spawn(shell("trap '' TERM; sleep 30 & printf 'ready\\n'; wait"))
            .unwrap();
        let pid = child.id();
        let mut output = BufReader::new(child.stdout.take().unwrap());
        let mut ready = String::new();
        output.read_line(&mut ready).unwrap();
        assert_eq!(ready, "ready\n");
        let (tx, rx) = mpsc::channel();
        std::thread::spawn(move || {
            let mut rest = Vec::new();
            let _ = output.read_to_end(&mut rest);
            let _ = tx.send(());
        });
        let started = Instant::now();
        drop(worker);
        assert!(started.elapsed() < Duration::from_secs(2));
        assert!(!alive(pid));
        // The decoder inherits stdout: EOF also proves that descendant was stopped.
        let closed = rx.recv_timeout(Duration::from_secs(2));
        if closed.is_err() {
            terminate(pid);
        }
        assert!(closed.is_ok());
        assert!(workers.0.lock().unwrap().is_empty());
    }

    #[test]
    fn an_old_guard_cannot_remove_a_different_registration() {
        let workers = Workers::default();
        let old = workers.reserve("same".into(), terminate).unwrap();
        workers.0.lock().unwrap().remove("same");
        let current = workers.reserve("same".into(), terminate).unwrap();
        drop(old);
        assert!(workers.reserve("same".into(), terminate).is_err());
        drop(current);
        assert!(workers.0.lock().unwrap().is_empty());
    }

    #[test]
    fn cancel_all_covers_pending_and_running_operations() {
        let workers = Workers::default();
        let mut pending = workers.reserve("pending".into(), terminate).unwrap();
        let mut running = workers.reserve("running".into(), terminate).unwrap();
        let pid = running.spawn(shell("sleep 30")).unwrap().id();
        workers.cancel_all().unwrap();
        assert!(pending.spawn(shell("sleep 30")).is_err());
        drop(running);
        drop(pending);
        assert!(!alive(pid));
        assert!(workers.0.lock().unwrap().is_empty());
    }
}
