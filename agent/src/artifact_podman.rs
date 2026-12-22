//! Build an isolated Podman invocation from a verified job and independently approved OCI pin.
//! No execution or live registration is attached until a recipe passes native qualification.
/// Transport-neutral job input. Only a caller that has independently fenced
/// the job and checked its authority may construct a request for the engine.
pub(crate) struct ArtifactRequest<'a> {
    pub service:&'a str,
    pub variant:&'a str,
    pub manifest_sha256:&'a str,
    pub release_sha256:&'a str,
    pub deadline:u64,
    pub input:&'a [u8],
}

#[derive(Debug)]
pub(crate) struct QualifiedOci<'a> {
    pub(crate) service:&'a str,
    pub(crate) variant:&'a str,
    pub(crate) manifest:&'a str,
    pub(crate) release:&'a str,
    // Local image ID checked against the approved OCI release when loading.
    pub(crate) image_id:&'a str,
    pub(crate) memory_mib:u32,
    pub(crate) cpu_milli:u32,
    pub(crate) seconds:u32,
}
#[derive(Debug,PartialEq,Eq)]
pub(crate) enum Block { Control, Lease, Runtime, Pin, Limits, Input, ServiceMode }
#[derive(Debug)]
pub(crate) struct Plan { pub(crate) argv:Vec<String>, pub(crate) deadline_seconds:u32 }

fn image_id(v:&str)->bool {
    v.strip_prefix("sha256:").is_some_and(|p|p.len()==64
        &&p.bytes().all(|b|b.is_ascii_digit()||(b'a'..=b'f').contains(&b)))
}
pub(crate) fn plan(claim:&ArtifactRequest<'_>,recipe:&QualifiedOci<'_>,now:u64,
    fresh_accepted_control:bool,confirmed_rootless:bool)->Result<Plan,Block>{
    if !fresh_accepted_control{return Err(Block::Control)}
    if !confirmed_rootless{return Err(Block::Runtime)}
    let Some(remaining)=claim.deadline.checked_sub(now) else{return Err(Block::Lease)};
    if remaining<=2||remaining>60{return Err(Block::Lease)}
    if claim.input.is_empty()||claim.input.len()>4_000_000{return Err(Block::Input)}
    if (claim.service,claim.variant,claim.manifest_sha256,claim.release_sha256)
        !=(recipe.service,recipe.variant,recipe.manifest,recipe.release)||!image_id(recipe.image_id){return Err(Block::Pin)}
    // Exact reviewed static decoder contract. A signed manifest does not
    // grant arbitrary argv or change this variant's local entrypoint.
    let fixed_arg = match (recipe.service, recipe.variant) {
        ("image-reducer", "still-image-to-png-v1") => Some("--decode"),
        ("word-to-pdf" | "synthetic-render", _) |
        ("data-analytics", "closed-collection-summary-v1") => None,
        _ => return Err(Block::ServiceMode),
    };
    if !(32..=4096).contains(&recipe.memory_mib)||!(100..=2000).contains(&recipe.cpu_milli)
        || !(1..=55).contains(&recipe.seconds){return Err(Block::Limits)}
    let word_sample=recipe.service=="word-to-pdf" && recipe.variant=="built-in-sample-to-pdf-v1";
    if word_sample && recipe.memory_mib<512{return Err(Block::Limits)}
    let seconds=recipe.seconds.min(remaining as u32-2);
    let mut argv=[
        "--remote=false","run","--rm","--pull=never","--interactive","--network=none","--read-only",
        "--cap-drop=ALL","--security-opt=no-new-privileges","--pids-limit=64",if word_sample {"--user=65534:65534"} else {"--user=65532:65532"},
        "--log-driver=none",if word_sample {"--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=128m,mode=1777"} else {"--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=32m"},"--ulimit=nofile=256:256"
    ].into_iter().map(str::to_owned).collect::<Vec<_>>();
    argv.push(format!("--memory={}m",recipe.memory_mib));
    argv.push(format!("--memory-swap={}m",recipe.memory_mib));
    argv.push(format!("--cpus={}.{:03}",recipe.cpu_milli/1000,recipe.cpu_milli%1000));
    argv.push(format!("--timeout={seconds}"));
    // Exact image default entrypoint. Only the fixed local variant argument
    // follows the image ID; input is never copied to the command line.
    argv.push(recipe.image_id.to_owned());
    if let Some(arg)=fixed_arg { argv.push(arg.to_owned()); }
    Ok(Plan{argv,deadline_seconds:seconds})
}
#[cfg(test)]
mod tests{
    use super::*;
    fn claim(service:&str)->ArtifactRequest<'_>{
        ArtifactRequest{manifest_sha256:"manifest",release_sha256:"release",
            deadline:109,service,variant:"still-image-to-png-v1",input:b"input"}
    }
    #[test] fn bounded_word_sample_preserves_reviewed_runtime_profile(){
        let image=format!("sha256:{}","7".repeat(64));
        let r=QualifiedOci{service:"word-to-pdf",variant:"built-in-sample-to-pdf-v1",manifest:"manifest",release:"release",
            image_id:&image,memory_mib:512,cpu_milli:800,seconds:20};
        let mut c=claim(r.service);c.variant=r.variant;
        let p=plan(&c,&r,100,true,true).unwrap();
        assert!(p.argv.iter().any(|x|x=="--user=65534:65534"));
        assert!(p.argv.iter().any(|x|x=="--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=128m,mode=1777"));
        assert!(p.argv.iter().any(|x|x=="--memory=512m"));
        assert_eq!(plan(&c,&QualifiedOci{memory_mib:256,..r},100,true,true).unwrap_err(),Block::Limits);
    }
    #[test] fn exact_recipe_gets_bounded_local_arguments_only(){
        let image=format!("sha256:{}","1".repeat(64));
        let r=QualifiedOci{service:"image-reducer",variant:"still-image-to-png-v1",manifest:"manifest",release:"release",
            image_id:&image,memory_mib:256,cpu_milli:750,seconds:20};
        let c=claim(r.service);
        let p=plan(&c,&r,100,true,true).unwrap();
        assert_eq!(p.deadline_seconds,7);
        assert_eq!(&p.argv[p.argv.len()-2..],&[image.clone(),"--decode".into()]);
        for a in ["--network=none","--pull=never","--memory=256m","--timeout=7","--cpus=0.750"] {
            assert!(p.argv.iter().any(|s|s==a));
        }
        assert!(!p.argv.iter().any(|s|s.starts_with("-v")||s.starts_with("--mount")||s.contains("input")));
        assert_eq!(plan(&c,&r,107,true,true).unwrap_err(),Block::Lease);
        assert_eq!(plan(&c,&r,100,false,true).unwrap_err(),Block::Control);
        assert_eq!(plan(&c,&r,100,true,false).unwrap_err(),Block::Runtime);
        let mut invalid_claim=claim(r.service);
        invalid_claim.variant="png";
        let unknown=QualifiedOci{variant:"png",..r};
        assert_eq!(plan(&invalid_claim,&unknown,100,true,true).unwrap_err(),Block::ServiceMode);
        let moved=QualifiedOci{release:"new",..r};
        assert_eq!(plan(&c,&moved,100,true,true).unwrap_err(),Block::Pin);
        let mistaken=QualifiedOci{service:"static-web-hosting",..moved};
        let mut persistent=claim("static-web-hosting");persistent.release_sha256="new";
        assert_eq!(plan(&persistent,&mistaken,100,true,true).unwrap_err(),Block::ServiceMode);
    }
}
