//! Control health is a local status signal, not a routing or agreement grant.
use std::time::{Duration, Instant};

pub const HEARTBEAT_STALE: Duration = Duration::from_secs(45);
#[derive(Debug, Clone, Copy, Eq, PartialEq)]
pub enum ControlHealth { Pending, Checking, Degraded }

pub struct CheckIns {
    linked: bool,
    consecutive_good: u8,
    last_good: Option<Instant>,
}

impl CheckIns {
    pub fn new_pending() -> Self { Self { linked: false, consecutive_good: 0, last_good: None } }
    pub fn linked(&mut self) { *self = Self { linked: true, ..Self::new_pending() }; }
    pub fn failed(&mut self) { self.consecutive_good = 0; self.last_good = None; }
    pub fn accepted(&mut self, now: Instant) {
        if !self.linked { return; }
        if self.last_good.is_some_and(|t| now.saturating_duration_since(t) >= HEARTBEAT_STALE) {
            self.consecutive_good = 0;
        }
        self.last_good = Some(now);
        self.consecutive_good = self.consecutive_good.saturating_add(1).min(2);
    }
    pub fn status(&self, now: Instant) -> ControlHealth {
        if !self.linked { return ControlHealth::Pending; }
        if self.consecutive_good >= 2 &&
            self.last_good.is_some_and(|t| now.saturating_duration_since(t) < HEARTBEAT_STALE) {
            ControlHealth::Checking
        } else {
            ControlHealth::Degraded
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reports_outage_and_requires_two_fresh_checks_to_recover() {
        let start=Instant::now();
        let mut s=CheckIns::new_pending();
        s.accepted(start);
        assert_eq!(s.status(start),ControlHealth::Pending);
        s.linked();
        s.accepted(start);
        assert_eq!(s.status(start),ControlHealth::Degraded);
        s.accepted(start + Duration::from_secs(2));
        assert_eq!(s.status(start + Duration::from_secs(2)),ControlHealth::Checking);
        s.failed();
        assert_eq!(s.status(start + Duration::from_secs(3)),ControlHealth::Degraded);
        s.accepted(start + Duration::from_secs(4));
        assert_eq!(s.status(start + Duration::from_secs(4)),ControlHealth::Degraded);
        s.accepted(start + Duration::from_secs(5));
        assert_eq!(s.status(start + Duration::from_secs(5)),ControlHealth::Checking);
    }
    #[test]
    fn check_after_stale_gap_cannot_reuse_earlier_check() {
        let now=Instant::now();
        let mut s=CheckIns::new_pending();
        s.linked();
        s.accepted(now);
        s.accepted(now + Duration::from_secs(1));
        let stale=now + Duration::from_secs(46);
        assert_eq!(s.status(stale),ControlHealth::Degraded);
        s.accepted(stale);
        assert_eq!(s.status(stale),ControlHealth::Degraded);
    }
}
