//! Closed local policy for the offline supervisor. This cannot select an origin or
//! permit routing, auto-approval, or a lease renewal.
use serde::Deserialize;
use std::{fs::{File, OpenOptions}, io::{self, Read}, os::fd::AsRawFd, os::unix::fs::{MetadataExt, OpenOptionsExt},
    path::Path, time::Duration};

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Policy {
    version: u8,
    scope: String,
    cadence_secs: u64,
    maximum_retry_secs: u64,
}

fn invalid() -> io::Error { io::Error::other("Invalid private offline control policy") }

pub fn lease_directory(dir: &Path) -> io::Result<File> {
    microrunner_status_wire::check_directory(dir)?;
    let guard = OpenOptions::new().read(true).write(true).create(true).truncate(false).mode(0o600)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK | libc::O_CLOEXEC)
        .open(dir.join("offline-control.lock"))?;
    let meta = guard.metadata()?;
    if !meta.is_file() || meta.nlink() != 1 || meta.uid() != unsafe { libc::geteuid() }
        || meta.mode() & 0o7777 != 0o600 || meta.len() != 0 {
        return Err(invalid());
    }
    // Closing this file releases the lease; never remove the lock file to force acquisition.
    if unsafe { libc::flock(guard.as_raw_fd(),libc::LOCK_EX | libc::LOCK_NB) } != 0 {
        return Err(io::Error::other("Offline control directory is already in use"));
    }
    Ok(guard)
}

impl Policy {
    fn parse(raw: &[u8]) -> io::Result<Self> {
        let policy: Self = serde_json::from_slice(raw).map_err(|_| invalid())?;
        if policy.version != 1 || policy.scope != "offline-lab"
            || !(2..=15).contains(&policy.cadence_secs)
            || !(policy.cadence_secs..=60).contains(&policy.maximum_retry_secs) {
            return Err(invalid());
        }
        Ok(policy)
    }

    pub fn read(dir: &Path) -> io::Result<Self> {
        microrunner_status_wire::check_directory(dir)?;
        let file = OpenOptions::new().read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK | libc::O_CLOEXEC)
            .open(dir.join("offline-control.json"))?;
        let meta = file.metadata()?;
        if !meta.is_file() || meta.nlink() != 1 || meta.uid() != unsafe { libc::geteuid() }
            || meta.mode() & 0o7777 != 0o600 || meta.len() == 0 || meta.len() > 1024 {
            return Err(invalid());
        }
        let mut raw = Vec::new();
        file.take(1025).read_to_end(&mut raw)?;
        if raw.len() != meta.len() as usize { return Err(invalid()); }
        Self::parse(&raw)
    }

    pub fn delay(&self, failures: u32) -> Duration {
        let seconds = self.cadence_secs.saturating_mul(1 << failures.min(6)).min(self.maximum_retry_secs);
        Duration::from_secs(seconds)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn strictly_local_closed_policy_and_bounded_backoff() {
        let good = br#"{"version":1,"scope":"offline-lab","cadence_secs":2,"maximum_retry_secs":7}"#;
        let p = Policy::parse(good).unwrap();
        let delays: Vec<_> = [0,1,2,3,400].map(|n|p.delay(n).as_secs()).to_vec();
        assert_eq!(delays, [2,4,7,7,7]);
        for invalid in [
            r#"{"version":1,"scope":"live","cadence_secs":2,"maximum_retry_secs":7}"#,
            r#"{"version":1,"scope":"offline-lab","cadence_secs":2,"maximum_retry_secs":7,"dispatch":true}"#,
            r#"{"version":1,"scope":"offline-lab","cadence_secs":2,"maximum_retry_secs":7,"scope":"offline-lab"}"#,
            r#"{"version":1,"scope":"offline-lab","cadence_secs":16,"maximum_retry_secs":60}"#,
            r#"{"version":1,"scope":"offline-lab","cadence_secs":3,"maximum_retry_secs":2}"#,
            r#"{"version":1,"scope":"offline-lab","cadence_secs":2,"maximum_retry_secs":61}"#,
        ] {
            assert!(Policy::parse(invalid.as_bytes()).is_err());
        }
    }
}
