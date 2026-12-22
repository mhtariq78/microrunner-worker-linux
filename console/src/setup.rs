//! Passive planning guidance, not job admission or qualification.
use crate::sense::Host;

const BASE_RAM_MIB:u64=1024;
const WORD_LAB_RAM_MIB:u64=3072;
const WORD_OBSERVED_PRELOAD_MIB:u64=1537;
const WORD_NATIVE_PREWARM_MIB:u64=1536;

fn plan(podman:bool,cgroup:bool,memory:Option<(u64,u64)>) -> &'static str {
    if !podman {return "podman_not_detected"}
    if !cgroup{return "cgroup_v2_not_detected"}
    match memory {
        None=>"memory_not_measured",
        Some((_,total)) if total<BASE_RAM_MIB=>"below_baseline",
        Some((available,_)) if available<BASE_RAM_MIB=>"insufficient_available_memory",
        Some(_)=>"detected_not_qualified",
    }
}

pub fn snapshot(host:&Host)->String {
    let sizing=host.memory_mib.map(|(available,total)|format!(r#"{{"available_mib":{available},"total_mib":{total}}}"#)).unwrap_or_else(||"null".into());
    format!(r#"{{"status":"{}","host_memory":{},"planning_baseline_mib":{},"word_pdf_lab_suggested_mib":{},"word_pdf_wsl_sample_preload_mib":{},"word_pdf_native_sample_prewarm_mib":{},"automatically_starts_runtime":false,"qualified":false}}"#,
        plan(host.podman_detected,host.cgroup_v2,host.memory_mib),sizing,BASE_RAM_MIB,WORD_LAB_RAM_MIB,WORD_OBSERVED_PRELOAD_MIB,WORD_NATIVE_PREWARM_MIB)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn host_checks_are_passive_and_never_report_ready() {
        assert_eq!(plan(false,true,Some((2048,4096))),"podman_not_detected");
        assert_eq!(plan(true,false,Some((2048,4096))),"cgroup_v2_not_detected");
        assert_eq!(plan(true,true,None),"memory_not_measured");
        assert_eq!(plan(true,true,Some((256,768))),"below_baseline");
        assert_eq!(plan(true,true,Some((640,1024))),"insufficient_available_memory");
        assert_eq!(plan(true,true,Some((1024,2048))),"detected_not_qualified");
    }
}
