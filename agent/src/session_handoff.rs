//! Closed Kamaji session lease and Worker lifecycle. Validation is independent
//! of a particular media/static implementation or public HTTP router.
use crate::{routed_session::{RouteClaim,VerifiedRoute,RouteState,SessionAdapter,start_routed},
    service_catalog::Service};
use ring::signature::{UnparsedPublicKey,ED25519};
use serde::{Deserialize,Serialize};
use std::collections::BTreeMap;

const DOMAIN:&[u8]=b"microrunner-session-lease-v1\0";
const TTL:u64=1800;
const ROUTE_FRESH:u64=40;

fn hex(s:&str,n:usize)->bool{s.len()==n&&s.bytes().all(|b|b.is_ascii_digit()||(b'a'..=b'f').contains(&b))}
fn sig(raw:&str)->Option<Vec<u8>>{
    hex(raw,128).then(||(0..128).step_by(2).map(|i|u8::from_str_radix(&raw[i..i+2],16).unwrap()).collect())
}

#[derive(Deserialize,Serialize,Clone,Debug,Eq,PartialEq)]
#[serde(deny_unknown_fields)]
pub(crate) struct Facts {
    pub worker:String,pub build:String,pub session:String,pub service:String,pub release:String,
    pub route:String,pub route_id:String,pub issued:u64,pub expires:u64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Envelope{facts:Facts,signature:String}
pub(crate) struct VerifiedLease(Facts);

impl Facts{
    fn bytes(&self)->Option<Vec<u8>>{
        let body=serde_json::to_vec(&("live",&self.worker,&self.build,&self.session,&self.service,&self.release,
            &self.route,&self.route_id,self.issued,self.expires)).ok()?;
        Some([DOMAIN,&body].concat())
    }
    fn binding(&self)->RouteClaim<'_>{
        RouteClaim{service:&self.service,worker:&self.worker,release:&self.release,route_profile:&self.route}
    }
}

pub(crate) fn verify(raw:&[u8],kamaji:&[u8;32],worker:&str,build:&str,service:&Service,now:u64)
    ->Result<VerifiedLease,Failure>{
    if raw.len()>4096{return Err(Failure::InvalidLease)}
    let e:Envelope=serde_json::from_slice(raw).map_err(|_|Failure::InvalidLease)?;
    let f=&e.facts;
    if !hex(&f.worker,32)||!hex(&f.session,32)||!hex(&f.route_id,32)||!hex(&f.build,64)||!hex(&f.release,64)
        ||f.worker!=worker||f.build!=build||f.service!=service.id||Some(f.route.as_str())!=service.route_profile
        ||service.parked||f.issued==0||f.issued>now||now.saturating_sub(f.issued)>=30
        ||now>=f.expires||f.expires.saturating_sub(f.issued)>TTL{
        return Err(Failure::InvalidLease)
    }
    let proof=sig(&e.signature).ok_or(Failure::InvalidLease)?;
    UnparsedPublicKey::new(&ED25519,kamaji).verify(&f.bytes().ok_or(Failure::InvalidLease)?,&proof)
        .map_err(|_|Failure::InvalidLease)?;
    Ok(VerifiedLease(e.facts))
}

pub(crate) struct RouteObservation<'a>{
    pub proof:VerifiedRoute<'a>,pub route_id:&'a str,
}
#[derive(Debug,PartialEq,Eq)]
pub(crate) enum Failure{InvalidLease,DuplicateOrNoCustody,RegistryFull,Route(RouteState)}
pub(crate) trait Custody {
    // A true result must be an indivisible durable, never-overwritten reservation.
    fn reserve(&mut self, id:&str)->bool;
}
pub(crate) struct PrivateSessionCustody<'a>(pub &'a std::path::Path);
impl Custody for PrivateSessionCustody<'_>{
    fn reserve(&mut self,id:&str)->bool{
        crate::offline_reservation::reserve_session(self.0,id).is_ok()
    }
}
pub(crate) trait Lifecycle:SessionAdapter {
    // Stop/discard the exact runtime handle returned by start. False is retried.
    fn stop(&mut self, handle:&mut Self::Result)->bool;
}

struct Active<H>{facts:Facts,handle:H,route_until:u64}
pub(crate) struct Supervisor<H>{active:BTreeMap<String,Active<H>>}
impl<H> Default for Supervisor<H>{
    fn default()->Self{Self{active:BTreeMap::new()}}
}
impl<H> Supervisor<H>{
    pub(crate) fn start(&mut self,lease:VerifiedLease,service:&Service,checked:RouteObservation<'_>,
        adapter:&mut impl Lifecycle<Result=H>,custody:&mut impl Custody,now:u64)->Result<(),Failure>{
        let f=lease.0;
        if service.id!=f.service||f.issued>now||now.saturating_sub(f.issued)>=30||f.expires<=now{
            return Err(Failure::InvalidLease)
        }
        let binding=f.binding();
        if checked.route_id!=f.route_id||checked.proof.binding!=binding{
            return Err(Failure::Route(RouteState::WrongRoute))
        }
        let proof=VerifiedRoute{expires_at:checked.proof.expires_at.min(f.expires),..checked.proof};
        if proof.verified_at==0||proof.verified_at>now||now-proof.verified_at>=ROUTE_FRESH||proof.expires_at<=now {
            return Err(Failure::Route(RouteState::Stale))
        }
        if self.active.len()>=32{return Err(Failure::RegistryFull)}
        if self.active.contains_key(&f.session)||!custody.reserve(&f.session){
            return Err(Failure::DuplicateOrNoCustody)
        }
        let handle=start_routed(service,binding,Some(proof),Some(adapter),now).map_err(Failure::Route)?;
        let route_until=proof.expires_at.min(proof.verified_at.saturating_add(ROUTE_FRESH));
        self.active.insert(f.session.clone(),Active{facts:f,handle,route_until});
        Ok(())
    }
    pub(crate) fn maintain<'a>(&mut self,adapter:&mut impl Lifecycle<Result=H>,now:u64,
        accepted_control:bool,mut lookup:impl FnMut(&str,&str)->Option<RouteObservation<'a>>)->usize{
        let mut pending=0;
        self.active.retain(|_,a|{
            let f=&a.facts;
            let good=accepted_control&&now<f.expires&&now<a.route_until&&lookup(&f.service,&f.route_id)
                .is_some_and(|o|{
                    let p=o.proof;
                    let binding=f.binding();
                    if o.route_id!=f.route_id||p.binding!=binding||p.verified_at==0||p.verified_at>now
                        ||now-p.verified_at>=ROUTE_FRESH||p.expires_at<=now{return false}
                    a.route_until=p.expires_at.min(p.verified_at.saturating_add(ROUTE_FRESH)).min(f.expires);
                    true
                });
            if good{return true}
            // No resurrection once a teardown is required, even if it failed this tick.
            a.route_until=0;
            if adapter.stop(&mut a.handle){return false}
            pending+=1;true
        });
        pending
    }
}

#[cfg(test)]
mod tests{
    use super::*;
    use crate::service_catalog;
    use ring::signature::{Ed25519KeyPair,KeyPair};
    use std::collections::BTreeSet;

    #[derive(Default)]
    struct Demo{started:Vec<String>,stopped:Vec<String>,fail_stop:bool}
    impl SessionAdapter for Demo{
        type Result=String;
        fn start(&mut self,r:RouteClaim<'_>,_:u64)->Result<String,RouteState>{
            self.started.push(r.service.into());Ok(r.service.into())
        }
    }
    impl Lifecycle for Demo{
        fn stop(&mut self,handle:&mut String)->bool{
            self.stopped.push(handle.clone());!self.fail_stop
        }
    }
    impl Custody for BTreeSet<String>{fn reserve(&mut self,id:&str)->bool{self.insert(id.into())}}
    #[test]
    fn session_fence_survives_reopening_without_storing_lease_material(){
        use std::{fs,os::unix::fs::DirBuilderExt};
        if unsafe{libc::geteuid()}==0{return}
        let random=ring::rand::generate::<[u8;8]>(&ring::rand::SystemRandom::new()).unwrap().expose();
        let dir=std::env::temp_dir().join(format!("mr-session-{:016x}",u64::from_ne_bytes(random)));
        fs::DirBuilder::new().mode(0o700).create(&dir).unwrap();
        let id="f".repeat(32);
        assert!(PrivateSessionCustody(&dir).reserve(&id));
        assert!(!PrivateSessionCustody(&dir).reserve(&id));
        let marker=dir.join(format!("{id}.reservation"));
        assert_eq!(fs::read(&marker).unwrap(),b"released-session-reservation-v1\n");
        fs::remove_file(marker).unwrap();fs::remove_dir(dir).unwrap();
    }

    fn wire(f:&Facts,key:&Ed25519KeyPair)->Vec<u8>{
        use serde_json::json;
        let s=key.sign(&f.bytes().unwrap());
        json!({"facts":f,"signature":s.as_ref().iter().map(|x|format!("{x:02x}")).collect::<String>()})
            .to_string().into_bytes()
    }
    fn obs(f:&Facts,checked:u64,expires:u64)->RouteObservation<'_>{
        RouteObservation{proof:VerifiedRoute{binding:f.binding(),verified_at:checked,expires_at:expires},route_id:&f.route_id}
    }
    #[test]
    fn no_launch_without_exact_handoff_and_only_lost_service_stops(){
        let (_,catalog)=service_catalog::load().unwrap();
        let key=Ed25519KeyPair::from_seed_unchecked(&[3;32]).unwrap();
        let bad_key=Ed25519KeyPair::from_seed_unchecked(&[4;32]).unwrap();
        let pinned=key.public_key().as_ref().try_into().unwrap();
        let voice=Facts{worker:"a".repeat(32),build:"b".repeat(64),session:"c".repeat(32),service:"voice-call".into(),
            release:"d".repeat(64),route:"debian-voice:/voice".into(),route_id:"e".repeat(32),issued:95,expires:135};
        let video=Facts{session:"1".repeat(32),service:"video-call".into(),route:"debian-av:/video".into(),
            route_id:"f".repeat(32),..voice.clone()};
        let accept=|f:&Facts,k:&Ed25519KeyPair,n|verify(&wire(f,k),pinned,&f.worker,&f.build,&catalog[&f.service],n);
        let (mut s,mut d,mut c)=(Supervisor::default(),Demo::default(),BTreeSet::new());
        assert!(accept(&voice,&bad_key,100).is_err());
        assert!(accept(&voice,&key,135).is_err());
        assert!(d.started.is_empty());
        assert_eq!(s.start(accept(&voice,&key,100).unwrap(),&catalog[&voice.service],obs(&video,95,125),&mut d,&mut c,100),
            Err(Failure::Route(RouteState::WrongRoute)));
        for f in [&voice,&video] {
            s.start(accept(f,&key,100).unwrap(),&catalog[&f.service],obs(f,95,125),&mut d,&mut c,100).unwrap();
        }
        assert_eq!(s.start(accept(&voice,&key,100).unwrap(),&catalog[&voice.service],obs(&voice,95,125),&mut d,&mut c,100),
            Err(Failure::DuplicateOrNoCustody));
        d.fail_stop=true;
        assert_eq!(s.maintain(&mut d,105,true,|sid,_| (sid==video.service).then(||obs(&video,104,145))),1);
        d.fail_stop=false;
        assert_eq!(s.maintain(&mut d,106,true,|sid,_| if sid==video.service{Some(obs(&video,105,145))}else{Some(obs(&voice,105,145))}),0);
        assert_eq!(d.stopped,vec!["voice-call","voice-call"]);
        assert_eq!(s.maintain(&mut d,135,true,|_,_|Some(obs(&video,134,145))),0);
        assert_eq!(d.stopped.last().unwrap(),"video-call");
        assert_eq!(d.started,vec!["voice-call","video-call"]);
    }
}
