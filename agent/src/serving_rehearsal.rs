//! One bounded Worker rehearsal across WorkerCapacityGuard, release, readiness and Podman admission.
use crate::{agreement_capacity::{Agreement,Resource,WorkerCapacityGuard},artifact_podman::{plan,ArtifactRequest,QualifiedOci},
    service_requirements::{report,Hold as Requirement,Memory,HostDependency},
    warm_cache::{Pin,RecipeWarmupCache,Hold as WarmHold}};
fn limits(ram:u64,slots:u64)->Resource {Resource{ram_mib:ram,cpu_milli:ram,disk_mib:ram*2,slots}}
#[test]
fn no_preparation_or_runtime_mismatch_can_reach_job_plan(){
    let lane=Pin{service:"image-reducer".into(),release:"4".repeat(64),image:"5".repeat(64)};
    let memory=Memory{qualified_min_mib:Some(512),observed_peak_mib:Some(67)};
    assert_eq!(report(&lane.service,memory,2048,512,&[HostDependency::Podman]).0,Requirement::MissingPrerequisite);
    assert_eq!(report(&lane.service,memory,2048,512,&[]).0,Requirement::ReadyForQualification);
    let mut warm=RecipeWarmupCache::default();
    warm.locally_verified(&lane,2,&lane.image).unwrap();
    let check=|s:&RecipeWarmupCache,epoch,consent|s.check_claim_readiness(&lane,epoch,100,Some(&lane.image),true,true,consent);
    assert_eq!(check(&warm,2,true),Err(WarmHold::Warming));
    warm.warmup_passed(&lane,2).unwrap();
    assert_eq!(check(&warm,2,true),Err(WarmHold::NeedsQualification));
    warm.record_qualification(&lane,2,99,120).unwrap();
    assert_eq!(check(&warm,2,false),Err(WarmHold::NoAgreement));
    let mut sense=WorkerCapacityGuard::new(limits(2048,3),limits(512,1));
    sense.set_service_agreement(&lane.service,Agreement{per_job:limits(512,1),concurrency:1}).unwrap();
    assert_eq!(check(&warm,3,true),Err(WarmHold::Cold));
    check(&warm,2,true).unwrap();
    sense.reserve_job_capacity(&lane.service,"job-one",1,limits(2048,3)).unwrap();
    assert!(sense.reserve_job_capacity(&lane.service,"job-two",1,limits(2048,3)).is_err());
    let request=ArtifactRequest{manifest_sha256:"review-manifest",release_sha256:&lane.release,
        deadline:115,service:&lane.service,variant:"still-image-to-png-v1",input:b"synthetic only"};
    let img=format!("sha256:{}",lane.image);
    let recipe=QualifiedOci{service:&lane.service,variant:"still-image-to-png-v1",manifest:"review-manifest",release:&lane.release,
        image_id:&img,memory_mib:512,cpu_milli:512,seconds:20};
    let job=plan(&request,&recipe,100,true,true).unwrap();
    assert!(job.argv.iter().any(|a|a=="--pull=never"));
    assert_eq!(job.deadline_seconds,13);
    assert_eq!(&job.argv[job.argv.len()-2..],&[img,"--decode".into()]);
    assert!(sense.release_job_capacity("job-one"));
}
