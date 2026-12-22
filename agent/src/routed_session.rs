//! Per-service route gate for session adapters. A connector being connected
//! does not qualify any origin. Only an independently verified service route
//! may be handed to an installed lifecycle adapter.
use crate::service_catalog::{Owner,Service};

#[derive(Clone,Copy,Debug,Eq,PartialEq)]
pub(crate) struct RouteClaim<'a>{
    pub service:&'a str, pub worker:&'a str, pub release:&'a str, pub route_profile:&'a str,
}
#[derive(Clone,Copy,Debug,Eq,PartialEq)]
pub(crate) struct VerifiedRoute<'a>{
    pub binding:RouteClaim<'a>, pub verified_at:u64, pub expires_at:u64,
}
#[derive(Debug,Eq,PartialEq)]
pub(crate) enum RouteState{WrongLane, Parked, NoExpectedRoute, MissingProof, WrongRoute, Stale, NoAdapter, AdapterFailed}

pub(crate) trait SessionAdapter {
    type Result;
    /// The method is called only with validated authority, verified route
    /// and selected service. Adapters own session creation, cleanup and expiry.
    fn start(&mut self, route:RouteClaim<'_>, expires_at:u64)->Result<Self::Result,RouteState>;
}

pub(crate) fn start_routed<A:SessionAdapter>(
    service:&Service, signed_claim:RouteClaim<'_>, evidence:Option<VerifiedRoute<'_>>,
    adapter:Option<&mut A>, now:u64,
)->Result<A::Result,RouteState>{
    if service.owner!=Owner::Session || signed_claim.service!=service.id {return Err(RouteState::WrongLane)}
    if service.parked{return Err(RouteState::Parked)}
    let expected=service.route_profile.ok_or(RouteState::NoExpectedRoute)?;
    let proof=evidence.ok_or(RouteState::MissingProof)?;
    if expected!=signed_claim.route_profile || proof.binding!=signed_claim ||
       signed_claim.worker.is_empty() || signed_claim.release.len()!=64 ||
       !signed_claim.release.bytes().all(|b|b.is_ascii_digit()||(b'a'..=b'f').contains(&b)){
        return Err(RouteState::WrongRoute)
    }
    if proof.verified_at==0 || proof.verified_at>now || now-proof.verified_at>=40 || proof.expires_at<=now {
        return Err(RouteState::Stale)
    }
    adapter.ok_or(RouteState::NoAdapter)?.start(signed_claim,proof.expires_at)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::service_catalog;
    struct Demo{calls:u32,fail:bool}
    impl SessionAdapter for Demo{
        type Result=String;
        fn start(&mut self,r:RouteClaim<'_>,_:u64)->Result<Self::Result,RouteState>{
            self.calls+=1;
            if self.fail{Err(RouteState::AdapterFailed)}else{Ok(r.service.into())}
        }
    }
    #[test]
    fn missing_or_failed_voice_does_not_block_video_and_cannot_use_another_route(){
        let (_,catalog)=service_catalog::load().unwrap();
        let release="f".repeat(64);
        let voice=RouteClaim{service:"voice-call",worker:"test-worker",release:&release,route_profile:"debian-voice:/voice"};
        let video=RouteClaim{service:"video-call",route_profile:"debian-av:/video",..voice};
        let good=|binding|Some(VerifiedRoute{binding,verified_at:70,expires_at:110});
        let mut a=Demo{calls:0,fail:true};
        assert_eq!(start_routed(&catalog["voice-call"],voice,None,Some(&mut a),100),Err(RouteState::MissingProof));
        assert_eq!(start_routed(&catalog["voice-call"],voice,good(video),Some(&mut a),100),Err(RouteState::WrongRoute));
        assert_eq!(start_routed(&catalog["voice-call"],voice,good(voice),Some(&mut a),100),Err(RouteState::AdapterFailed));
        a.fail=false;
        assert_eq!(start_routed(&catalog["video-call"],video,good(video),Some(&mut a),100),Ok("video-call".into()));
        assert_eq!(start_routed(&catalog["video-call"],video,good(video),Some(&mut a),110),Err(RouteState::Stale));
        let chat=RouteClaim{service:"text-chat",route_profile:"arbitrary",..video};
        assert_eq!(start_routed(&catalog["text-chat"],chat,good(chat),Some(&mut a),100),Err(RouteState::WrongRoute));
        assert_eq!(a.calls,2);
        for (service,route_profile) in [("text-chat","debian-text:/text"),("multimedia-messaging","debian-stream:/multimedia"),("group-text-chat","debian-stream:/group-text"),("group-multimedia-chat","debian-stream:/group-multimedia")] {
            let claim=RouteClaim{service,route_profile,..voice};
            assert_eq!(start_routed(&catalog[service],claim,good(claim),Some(&mut a),100),Ok(service.into()));
            let wrong=RouteClaim{route_profile:"wrong",..claim};
            assert_eq!(start_routed(&catalog[service],claim,good(wrong),Some(&mut a),100),Err(RouteState::WrongRoute));
        }
        assert_eq!(a.calls,6);
    }
}
