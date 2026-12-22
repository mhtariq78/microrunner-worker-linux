//! Read the fixed systemd projection. This is display evidence, never routing authority.
use std::{fs::{self, OpenOptions}, io::{self, Read}, os::unix::fs::{MetadataExt, OpenOptionsExt}, path::Path, time::{SystemTime, UNIX_EPOCH}};
const PATH: &str = "/run/microrunner-kamaji-checkin";

#[derive(Debug, Clone, Copy, Eq, PartialEq)]
pub struct Evidence { pub state: &'static str, pub last_verified_epoch: Option<u64> }

fn evidence(raw: &str, now: u64) -> Option<Evidence> {
    let (phase, stamp) = raw.strip_prefix("mr-kamaji-checkin-v1 ")?.strip_suffix('\n')?.split_once(' ')?;
    let seconds: u64 = stamp.parse().ok()?;
    if seconds == 0 || seconds > now || seconds.to_string() != stamp { return None; }
    let state = match phase {
        "checking" => "checking",
        "unavailable" | "unexpected_server_state" => "unconfirmed",
        _ => return None,
    };
    Some(Evidence {
        state: if now - seconds >= 40 { "stale" } else { state },
        last_verified_epoch: (state == "checking").then_some(seconds),
    })
}

fn read_inner() -> io::Result<Option<Evidence>> {
    let dir = Path::new(PATH);
    let m = fs::symlink_metadata(dir)?;
    if !m.is_dir() || m.uid() == 0 || m.mode() & 0o7777 != 0o755 || dir.canonicalize()? != dir {
        return Ok(None);
    }
    let f = OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK | libc::O_CLOEXEC)
        .open(dir.join("checkin.status"))?;
    let fm = f.metadata()?;
    if !fm.is_file() || fm.nlink() != 1 || fm.uid() != m.uid() || fm.mode() & 0o7777 != 0o644 || fm.len() > 96 {
        return Ok(None);
    }
    let mut raw = String::new();
    f.take(97).read_to_string(&mut raw)?;
    if raw.len() as u64 != fm.len() { return Ok(None); }
    let now = SystemTime::now().duration_since(UNIX_EPOCH).map_err(io::Error::other)?.as_secs();
    Ok(evidence(&raw, now))
}

pub fn read() -> Option<Evidence> { read_inner().ok().flatten() }
pub fn state() -> Option<&'static str> { read().map(|v| v.state) }

#[cfg(test)]
fn parse(raw: &str, now: u64) -> Option<&'static str> { evidence(raw, now).map(|v| v.state) }

#[cfg(test)]
mod tests {
    use super::{parse,evidence};
    #[test]
    fn last_acknowledgment_is_not_derived_from_a_failed_attempt() {
        assert_eq!(evidence("mr-kamaji-checkin-v1 checking 100\n",140).unwrap().last_verified_epoch,Some(100));
        assert_eq!(evidence("mr-kamaji-checkin-v1 unavailable 100\n",100).unwrap().last_verified_epoch,None);
    }
    #[test]
    fn only_fresh_verified_checking_has_a_positive_state() {
        assert_eq!(parse("mr-kamaji-checkin-v1 checking 100\n",139),Some("checking"));
        assert_eq!(parse("mr-kamaji-checkin-v1 checking 100\n",140),Some("stale"));
        assert_eq!(parse("mr-kamaji-checkin-v1 unavailable 100\n",100),Some("unconfirmed"));
        assert_eq!(parse("mr-kamaji-checkin-v1 unexpected_server_state 100\n",100),Some("unconfirmed"));
        assert_eq!(parse("mr-kamaji-checkin-v1 checking 100\n",99),None);
        assert_eq!(parse("mr-control-v1 offline-lab checking 100\n",100),None);
        assert_eq!(parse("mr-kamaji-checkin-v1 ready 100\n",100),None);
        assert_eq!(parse("mr-kamaji-checkin-v1 checking 100 extra\n",100),None);
    }
}
