//! Worker Sense prerequisite report. Assessment alone cannot install packages or dispatch.
use serde_json::{Value,json};

#[derive(Clone,Copy,Debug,Eq,PartialEq)]
pub(crate) enum HostDependency { Podman, Cloudflared, UserNamespaceMapping }
#[derive(Clone,Copy,Debug,Eq,PartialEq)]
pub(crate) enum Delivery { VerifyPortableBundle, ReviewDebianPackage }
impl HostDependency {
    fn name(self)->&'static str {
        match self {Self::Podman=>"Podman runtime",Self::Cloudflared=>"Cloudflare connector",
            Self::UserNamespaceMapping=>"Rootless user namespace tools"}
    }
    fn delivery(self)->Delivery {
        match self {Self::Cloudflared=>Delivery::VerifyPortableBundle,_=>Delivery::ReviewDebianPackage}
    }
}
#[derive(Clone,Copy,Debug)]
pub(crate) struct Memory {
    // Sourced only from this runtime's signed and locally qualified release metadata.
    pub(crate) qualified_min_mib:Option<u32>,
    // Independent observation; not a launch requirement and never used to lower a limit.
    pub(crate) observed_peak_mib:Option<u32>,
}
#[derive(Clone,Copy,Debug,Eq,PartialEq)]
pub(crate) enum Hold { MissingPrerequisite, UnknownMemory, InsufficientHeadroom, ReadyForQualification }
pub(crate) fn report(service:&str, memory:Memory, available_mib:u32, host_reserve_mib:u32,
    missing:&[HostDependency])->(Hold,Value){
    let min=memory.qualified_min_mib.filter(|m|*m>0);
    let headroom=available_mib.saturating_sub(host_reserve_mib);
    let outcome=if !missing.is_empty(){Hold::MissingPrerequisite} else {
        match min {None=>Hold::UnknownMemory,Some(required) if required>headroom=>Hold::InsufficientHeadroom,
            _=>Hold::ReadyForQualification}
    };
    let mut dedup=Vec::new();
    for &d in missing {if !dedup.contains(&d){dedup.push(d)}}
    let actions=dedup.into_iter().map(|d|json!({
        "name":d.name(),
        "method":match d.delivery(){Delivery::VerifyPortableBundle=>"verified_portable_bundle",
          Delivery::ReviewDebianPackage=>"review_debian_package"},
        "requires_local_admin_click":true
    })).collect::<Vec<_>>();
    let tag=match outcome {Hold::MissingPrerequisite=>"missing_prerequisite",Hold::UnknownMemory=>"unverified_memory",
        Hold::InsufficientHeadroom=>"insufficient_memory",Hold::ReadyForQualification=>"prerequisites_met"};
    (outcome,json!({"service":service,"state":tag,"minimum_mib":min,
        "measured_peak_mib":memory.observed_peak_mib.filter(|m|*m>0),
        "available_after_host_reserve_mib":headroom,"admin_actions":actions}))
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn requirement_is_not_observation_or_available_memory(){
        let m=Memory{qualified_min_mib:None,observed_peak_mib:Some(27)};
        let (state,data)=report("image-reducer",m,1536,256,&[]);
        assert_eq!(state,Hold::UnknownMemory);
        assert!(data["minimum_mib"].is_null());assert_eq!(data["measured_peak_mib"],27);
        let m=Memory{qualified_min_mib:Some(1024),observed_peak_mib:Some(27)};
        assert_eq!(report("image-reducer",m,1100,256,&[]).0,Hold::InsufficientHeadroom);
        assert_eq!(report("image-reducer",m,1280,256,&[]).0,Hold::ReadyForQualification);
    }
    #[test]fn package_actions_are_exact_and_admin_requested_only(){
        let m=Memory{qualified_min_mib:Some(1024),observed_peak_mib:None};
        let (state,data)=report("static-web-hosting",m,2000,256,&[
            HostDependency::Podman,HostDependency::Cloudflared,HostDependency::Cloudflared,
            HostDependency::UserNamespaceMapping
        ]);
        assert_eq!(state,Hold::MissingPrerequisite);
        let a=data["admin_actions"].as_array().unwrap();
        assert_eq!(a.len(),3); assert_eq!(a[1]["method"],"verified_portable_bundle");
        assert!(a.iter().all(|v|v["requires_local_admin_click"]==true));
        assert!(a.iter().all(|v|v.get("command").is_none()));
    }
}
