//! Closed local admission rules; no I/O, no policy parsing, no container execution.
//! Callers must validate their proofs before building these private review types.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) enum AdmissionMode { Off, OfflineFixture, Released }
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) struct Lane<'a> {
    pub(crate) service: &'a str,
    pub(crate) variant: &'a str,
    pub(crate) worker: &'a str,
    pub(crate) build: &'a str,
    pub(crate) runtime_manifest: &'a str,
    pub(crate) release: &'a str,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) struct Evidence<'a> {
    pub(crate) lane: Lane<'a>,
    pub(crate) valid_from: u64,
    pub(crate) expires_at: u64,
    pub(crate) mode: AdmissionMode,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) enum Decision {
    Disabled, HoldCapacity, HoldControl, HoldRuntime, HoldQualification, HoldAuthorization,
    WrongLane, WrongEnvironment, Stale, AllowOfflineFixture, AllowReleased,
}
pub(crate) struct Inputs<'a> {
    pub(crate) mode: AdmissionMode,
    pub(crate) operator_opt_in: bool,
    pub(crate) capacity_ok: bool,
    pub(crate) consecutive_checkins: u8,
    pub(crate) control_fresh: bool,
    pub(crate) rootless_delegated: bool,
    pub(crate) expected: Lane<'a>,
    pub(crate) qualification: Option<Evidence<'a>>,
    pub(crate) authorization: Option<Evidence<'a>>,
    pub(crate) now: u64,
}

pub(crate) fn decide(i: Inputs<'_>) -> Decision {
    if i.mode == AdmissionMode::Off || !i.operator_opt_in { return Decision::Disabled; }
    if !i.capacity_ok { return Decision::HoldCapacity; }
    if !i.control_fresh || i.consecutive_checkins < 2 { return Decision::HoldControl; }
    if !i.rootless_delegated { return Decision::HoldRuntime; }
    let Some(q) = i.qualification else { return Decision::HoldQualification; };
    let Some(a) = i.authorization else { return Decision::HoldAuthorization; };
    if [q,a].iter().any(|e| e.lane != i.expected) { return Decision::WrongLane; }
    if [q,a].iter().any(|e| e.mode != i.mode) { return Decision::WrongEnvironment; }
    if [q,a].iter().any(|e| e.valid_from > i.now || e.expires_at <= i.now) {
        return Decision::Stale;
    }
    match i.mode {
        AdmissionMode::Off => Decision::Disabled,
        AdmissionMode::OfflineFixture => Decision::AllowOfflineFixture,
        AdmissionMode::Released => Decision::AllowReleased,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn ready() -> Inputs<'static> {
        let expected = Lane {service:"image-reducer",variant:"png",worker:"test-worker",
            build:"build-one",runtime_manifest:"manifest-one",release:"test-release"};
        let evidence = Evidence { lane:expected, valid_from:100, expires_at:120,
            mode:AdmissionMode::OfflineFixture };
        Inputs { mode:AdmissionMode::OfflineFixture,operator_opt_in:true,capacity_ok:true,
            consecutive_checkins:2,control_fresh:true,rootless_delegated:true,expected,
            qualification:Some(evidence),authorization:Some(evidence),now:110 }
    }
    #[test] fn disabled_is_always_first() {
        let mut i=ready(); i.mode=AdmissionMode::Off;
        assert_eq!(decide(i),Decision::Disabled);
        let mut i=ready(); i.operator_opt_in=false;
        assert_eq!(decide(i),Decision::Disabled);
    }
    #[test] fn capacity_is_not_readiness() {
        let mut i=ready(); i.capacity_ok=false;
        assert_eq!(decide(i),Decision::HoldCapacity);
        let mut i=ready(); i.rootless_delegated=false;
        assert_eq!(decide(i),Decision::HoldRuntime);
    }
    #[test] fn needs_two_fresh_checkins() {
        let mut i=ready();i.consecutive_checkins=1;
        assert_eq!(decide(i),Decision::HoldControl);
        let mut i=ready();i.control_fresh=false;
        assert_eq!(decide(i),Decision::HoldControl);
    }
    #[test] fn qualification_and_admission_are_separate() {
        let mut i=ready();i.qualification=None;
        assert_eq!(decide(i),Decision::HoldQualification);
        let mut i=ready();i.authorization=None;
        assert_eq!(decide(i),Decision::HoldAuthorization);
    }
    #[test] fn cannot_switch_worker_release_or_variant() {
        for change in [0,1,2] {
            let mut i=ready();let e=i.authorization.as_mut().unwrap();
            match change {0=>e.lane.worker="other",1=>e.lane.release="other",_=>e.lane.variant="other"}
            assert_eq!(decide(i),Decision::WrongLane);
        }
    }
    #[test] fn fixture_cannot_qualify_released_path() {
        let mut i=ready();i.mode=AdmissionMode::Released;
        assert_eq!(decide(i),Decision::WrongEnvironment);
        let mut i=ready();i.authorization.as_mut().unwrap().mode=AdmissionMode::Released;
        assert_eq!(decide(i),Decision::WrongEnvironment);
    }
    #[test] fn rejects_expiry_equality_and_future_evidence() {
        let mut i=ready();i.now=120;
        assert_eq!(decide(i),Decision::Stale);
        let mut i=ready();i.qualification.as_mut().unwrap().valid_from=111;
        assert_eq!(decide(i),Decision::Stale);
    }
    #[test] fn exact_fixture_only_returns_fixture_verdict() {
        assert_eq!(decide(ready()),Decision::AllowOfflineFixture);
    }
}