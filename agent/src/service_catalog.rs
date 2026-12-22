//! Canonical catalog from the reviewed portal projection. It declares where
//! to build each service, not which release is allowed to accept production work.
use serde::Deserialize;
use serde_json::{json,Value};
use std::collections::BTreeMap;

const CATALOG:&str=include_str!("../../docs/kamaji-worker-catalog.bootstrap.json");

#[derive(Clone,Copy,Debug,Eq,PartialEq)]
pub(crate) enum Owner { Batch, Session, Kamaji, Hypervisor, Planned }

#[derive(Deserialize)]
struct Catalog { schema:u8, bootstrap_only:bool, commit:String, entries:Vec<Entry> }
#[derive(Deserialize)]
struct Entry { id:String, title:String, placement:String, worker_runnable:bool, published_release:Option<Value> }

pub(crate) struct Service {
    pub id:String, pub title:String, pub owner:Owner, pub parked:bool, pub route_profile:Option<&'static str>,
}

fn owner(s:&str)->Option<Owner>{
    Some(match s {
        "podman-batch-candidate"=>Owner::Batch,
        "podman-session-candidate"=>Owner::Session,
        "kamaji-control"=>Owner::Kamaji,
        "virtualization-only"=>Owner::Hypervisor,
        "planned"=>Owner::Planned,
        _=>return None,
    })
}

fn route(id:&str)->Option<&'static str>{
    match id {
        "text-chat"=>Some("debian-text:/text"),
        "multimedia-messaging"=>Some("debian-stream:/multimedia"),
        "group-text-chat"=>Some("debian-stream:/group-text"),
        "group-multimedia-chat"=>Some("debian-stream:/group-multimedia"),
        "voice-call"=>Some("debian-voice:/voice"),
        "video-call"=>Some("debian-av:/video"),
        "one-to-one-meetup"=>Some("debian-stream:/meetup"),
        "group-voice-call"=>Some("debian-stream:/group-voice"),
        "group-video-call"=>Some("debian-stream:/group-video"),
        "group-meetup"=>Some("debian-stream:/group-meetup"),
        "screen-share"=>Some("debian-stream:/screen-share"),
        "static-web-hosting-v2"=>Some("debian-static:/internal/v1/sites"),
        _=>None,
    }
}

pub(crate) fn load()->Result<(String,BTreeMap<String,Service>),&'static str>{
    let catalog:Catalog=serde_json::from_str(CATALOG).map_err(|_|"Invalid packaged catalog")?;
    if catalog.schema!=1 || !catalog.bootstrap_only || catalog.entries.len()!=28 {
        return Err("Catalog identity or coverage changed");
    }
    let mut services=BTreeMap::new();
    for row in catalog.entries {
        let kind=owner(&row.placement).ok_or("Missing service placement")?;
        if row.worker_runnable || row.published_release.is_some() {
            return Err("The bootstrap catalog cannot declare a dispatch release");
        }
        let route_profile=if kind==Owner::Session {route(&row.id)} else {None};
        let parked=row.id=="data-to-excel";
        let key=row.id.clone();
        if services.insert(key,Service{id:row.id,title:row.title,owner:kind,parked,route_profile}).is_some(){
            return Err("Duplicate catalog service");
        }
    }
    Ok((catalog.commit,services))
}

pub(crate) fn plan_json()->Result<String,&'static str>{
    let (commit,services)=load()?;
    let rows=services.into_values().map(|r|{
        let lane=match r.owner{
            Owner::Batch=>"rootless-podman-batch", Owner::Session=>"routed-session",
            Owner::Kamaji=>"kamaji-owned", Owner::Hypervisor=>"separate-virtualization",Owner::Planned=>"not-implemented",
        };
        let state=match (r.owner,r.parked,r.route_profile){
            (_,true,_)=>"parked",
            (Owner::Batch,_,_)=>"needs-signed-recipe-and-live-admission",
            (Owner::Session,_,Some(_))=>"route-configured-not-verified",
            (Owner::Session,_,None)=>"needs-dedicated-route-and-session-adapter",
            (Owner::Kamaji,_,_)=>"existing-server-path",
            (Owner::Hypervisor,_,_)=>"needs-virtualization-profile",
            (Owner::Planned,_,_)=>"not-implemented",
        };
        json!({"id":r.id,"title":r.title,"lane":lane,"state":state,"route_profile":r.route_profile,
               "dispatch_enabled":false})
    }).collect::<Vec<_>>();
    Ok(json!({"schema":1,"catalog_commit":commit,"dispatch_authority":false,"services":rows}).to_string())
}

#[cfg(test)]
mod tests{
    use super::*;
    use std::collections::BTreeSet;
    #[test]
    fn complete_catalog_keeps_distinct_lifecycles_and_no_false_readiness(){
        let (_,c)=load().unwrap();
        assert_eq!(c.len(),28);
        for (lane,n) in [(Owner::Batch,4),(Owner::Session,13),(Owner::Kamaji,9),(Owner::Hypervisor,1),(Owner::Planned,1)] {
            assert_eq!(c.values().filter(|x|x.owner==lane).count(),n);
        }
        assert_eq!(c.values().filter(|x|x.parked).map(|x|x.id.as_str()).collect::<BTreeSet<_>>(),BTreeSet::from(["data-to-excel"]));
        assert_eq!(c["screen-share"].owner,Owner::Session);
        assert_eq!(c["static-web-hosting-v2"].owner,Owner::Session);
        let v:Value=serde_json::from_str(&plan_json().unwrap()).unwrap();
        assert_eq!(v["dispatch_authority"],false);
        assert!(v["services"].as_array().unwrap().iter().all(|r|r["dispatch_enabled"]==false));
    }
}
