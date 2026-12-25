//! Win32 Job Object RAII wrapper enforcing `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`.
//!
//! Assigning the managed FastAPI backend to a Job Object guarantees that Windows
//! terminates the entire process tree — including any active `app.cv.worker` CUDA
//! subprocess or `ffprobe` child — whenever the desktop app exits or crashes.

#![cfg(windows)]

use std::io;
use std::mem::size_of;
use std::os::windows::io::{AsRawHandle, BorrowedHandle};
use std::ptr::{null, null_mut};

use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
use windows_sys::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
    SetInformationJobObject, TerminateJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
};

pub struct WinJobObject {
    handle: HANDLE,
}

// SAFETY: Win32 Job Object handles are process-global kernel objects safe to move across threads
// when synchronized externally (held inside `Mutex<BackendState>`).
unsafe impl Send for WinJobObject {}

impl WinJobObject {
    pub fn new_kill_on_close() -> io::Result<Self> {
        // SAFETY: Creating an anonymous Job Object with default security attributes.
        let handle = unsafe { CreateJobObjectW(null(), null()) };
        if handle.is_null() {
            return Err(io::Error::last_os_error());
        }

        let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = unsafe { std::mem::zeroed() };
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;

        // SAFETY: `info` is properly initialized and sized for `JobObjectExtendedLimitInformation`.
        let ok = unsafe {
            SetInformationJobObject(
                handle,
                JobObjectExtendedLimitInformation,
                (&raw const info).cast(),
                size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
            )
        };
        if ok == 0 {
            let err = io::Error::last_os_error();
            unsafe {
                CloseHandle(handle);
            }
            return Err(err);
        }

        Ok(Self { handle })
    }

    pub fn assign_process(&self, process_handle: BorrowedHandle<'_>) -> io::Result<()> {
        // SAFETY: `self.handle` is a valid Job Object and `BorrowedHandle` guarantees the process
        // handle is live for the duration of this call.
        let ok = unsafe {
            AssignProcessToJobObject(self.handle, process_handle.as_raw_handle() as HANDLE)
        };
        if ok == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(())
    }

    pub fn terminate(&self, exit_code: u32) -> io::Result<()> {
        // SAFETY: `self.handle` is owned and valid until `Drop`.
        let ok = unsafe { TerminateJobObject(self.handle, exit_code) };
        if ok == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(())
    }
}

impl Drop for WinJobObject {
    fn drop(&mut self) {
        if !self.handle.is_null() {
            // SAFETY: Closing the Job handle releases it and triggers `KILL_ON_JOB_CLOSE`.
            unsafe {
                let _ = CloseHandle(self.handle);
            }
            self.handle = null_mut();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Read;
    use std::os::windows::io::AsHandle;
    use std::os::windows::process::CommandExt;
    use std::process::{Command, Stdio};
    use std::thread;
    use std::time::{Duration, Instant};

    const CREATE_NO_WINDOW: u32 = 0x0800_0000;

    fn process_is_alive(pid: u32) -> bool {
        let out = Command::new("tasklist")
            .args(["/FI", &format!("PID eq {pid}"), "/FO", "CSV", "/NH"])
            .creation_flags(CREATE_NO_WINDOW)
            .output();
        match out {
            Ok(o) => String::from_utf8_lossy(&o.stdout).contains(&format!("\"{pid}\"")),
            Err(_) => false,
        }
    }

    #[test]
    fn closing_job_object_kills_child_and_grandchild_process_tree() {
        let manifest_dir = std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR"));
        let venv_py = manifest_dir.join("../../backend/.venv/Scripts/python.exe");
        assert!(
            venv_py.is_file(),
            "Expected backend venv python at {:?}",
            venv_py
        );

        let script = r#"
import subprocess, sys, time
gc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
print(gc.pid, flush=True)
time.sleep(60)
"#;

        let job = WinJobObject::new_kill_on_close().expect("create win job object");
        let mut child = Command::new(&venv_py)
            .args(["-E", "-s", "-c", script])
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .creation_flags(CREATE_NO_WINDOW)
            .spawn()
            .expect("spawn parent python");

        let parent_pid = child.id();
        job.assign_process(child.as_handle())
            .expect("assign child to job object");

        let mut stdout = child.stdout.take().expect("stdout pipe");
        let mut buf = [0u8; 64];
        let n = stdout.read(&mut buf).expect("read grandchild pid");
        let gc_pid: u32 = String::from_utf8_lossy(&buf[..n])
            .trim()
            .parse()
            .expect("parse grandchild pid");

        assert!(process_is_alive(parent_pid));
        assert!(process_is_alive(gc_pid));

        // Drop the job object — Windows kernel must kill BOTH parent and grandchild.
        drop(job);

        let deadline = Instant::now() + Duration::from_secs(5);
        while Instant::now() < deadline {
            if !process_is_alive(parent_pid) && !process_is_alive(gc_pid) {
                break;
            }
            thread::sleep(Duration::from_millis(50));
        }

        let _ = child.wait();
        assert!(
            !process_is_alive(parent_pid),
            "parent PID survived job close"
        );
        assert!(
            !process_is_alive(gc_pid),
            "grandchild PID survived job close"
        );
    }
}
