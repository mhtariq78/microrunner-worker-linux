//! Worker-controlled warmup gate. Podman owns storage; cold or stale lanes cannot request jobs.
use std::collections::BTreeMap;
#[derive(Clone,Debug,Eq,PartialEq,Ord,PartialOrd)]
pub(crate) struct Pin {
    pub service:String,pub release:String,pub image:String,
}
fn sha(s:&str)->bool{
    s.len()==64&&s.bytes().all(|b|b.is_ascii_digit()||(b'a'..=b'f').contains(&b))
}
impl Pin{
    fn valid(&self)->bool{!self.service.is_empty()&&sha(&self.release)&&sha(&self.image)}
}
#[derive(Clone,Copy,Debug,Eq,PartialEq)]
pub(crate) enum Hold { WrongPin, Cold, Warming, NeedsQualification, Stale, NoAgreement, NoCapacity, NoControl }
#[derive(Clone,Copy,Debug,Eq,PartialEq)]
enum Stage { Loaded, Warmed, Qualified{fresh_until:u64} }
#[derive(Default)]
pub(crate) struct RecipeWarmupCache { lanes:BTreeMap<Pin,(u64,Stage)> }
impl RecipeWarmupCache{
    pub(crate) fn locally_verified(&mut self,pin:&Pin,runtime_epoch:u64,local_image_sha:&str)->Result<(),Hold>{
        if runtime_epoch==0||!pin.valid()||pin.image!=local_image_sha{return Err(Hold::WrongPin)}
        if !matches!(self.lanes.get(pin),Some((epoch,_)) if *epoch==runtime_epoch){
            self.lanes.insert(pin.clone(),(runtime_epoch,Stage::Loaded));
        }
        Ok(())
    }
    pub(crate) fn warmup_passed(&mut self,pin:&Pin,runtime_epoch:u64)->Result<(),Hold>{
        let (epoch,stage)=self.lanes.get_mut(pin).ok_or(Hold::Cold)?;
        if *epoch!=runtime_epoch {return Err(Hold::Cold)}
        if *stage==Stage::Loaded{*stage=Stage::Warmed}
        Ok(())
    }
    pub(crate) fn record_qualification(&mut self,pin:&Pin,runtime_epoch:u64,now:u64,fresh_until:u64)->Result<(),Hold>{
        let (epoch,stage)=self.lanes.get_mut(pin).ok_or(Hold::Cold)?;
        if *epoch!=runtime_epoch{return Err(Hold::Cold)}
        if *stage==Stage::Loaded{return Err(Hold::Warming)}
        if fresh_until<=now{return Err(Hold::Stale)}
        *stage=Stage::Qualified{fresh_until};
        Ok(())
    }
    pub(crate) fn check_claim_readiness(&self,pin:&Pin,runtime_epoch:u64,now:u64,live_image_sha:Option<&str>,
        control:bool,capacity:bool,approved_agreement:bool)->Result<(),Hold>{
        if !control{return Err(Hold::NoControl)}
        if !capacity{return Err(Hold::NoCapacity)}
        if !approved_agreement{return Err(Hold::NoAgreement)}
        if live_image_sha!=Some(pin.image.as_str()){return Err(Hold::Cold)}
        let (epoch,stage)=self.lanes.get(pin).ok_or(Hold::Cold)?;
        if *epoch!=runtime_epoch{return Err(Hold::Cold)}
        match stage {
            Stage::Loaded=>Err(Hold::Warming),Stage::Warmed=>Err(Hold::NeedsQualification),
            Stage::Qualified{fresh_until} if *fresh_until<=now=>Err(Hold::Stale),
            Stage::Qualified{..}=>Ok(()),
        }
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    fn pin(x:&str)->Pin{Pin{service:"image-reducer".into(),release:x.repeat(64),image:"3".repeat(64)}}
    #[test]fn no_claim_on_first_pull_or_during_warmup(){
        let mut c=RecipeWarmupCache::default();let p=pin("1");
        let claim=|s:&RecipeWarmupCache,epoch,n,img|s.check_claim_readiness(&p,epoch,n,img,true,true,true);
        assert_eq!(claim(&c,1,100,None),Err(Hold::Cold));
        assert!(c.locally_verified(&p,1,&p.image).is_ok());
        assert_eq!(claim(&c,1,100,Some(&p.image)),Err(Hold::Warming));
        assert_eq!(c.record_qualification(&p,1,100,110),Err(Hold::Warming));
        c.warmup_passed(&p,1).unwrap();
        assert_eq!(claim(&c,1,100,Some(&p.image)),Err(Hold::NeedsQualification));
        c.record_qualification(&p,1,100,110).unwrap();
        assert_eq!(claim(&c,1,101,Some(&p.image)),Ok(()));
        assert_eq!(claim(&c,1,110,Some(&p.image)),Err(Hold::Stale));
        assert_eq!(claim(&c,2,101,Some(&p.image)),Err(Hold::Cold));
        assert_eq!(claim(&c,1,101,None),Err(Hold::Cold));
    }
    #[test]fn a_new_version_cannot_take_an_older_warm_slot(){
        let mut c=RecipeWarmupCache::default();let old=pin("1");let new=pin("2");
        c.locally_verified(&old,1,&old.image).unwrap();
        c.warmup_passed(&old,1).unwrap();
        c.record_qualification(&old,1,100,110).unwrap();
        c.locally_verified(&new,1,&new.image).unwrap();
        assert_eq!(c.check_claim_readiness(&new,1,102,Some(&new.image),true,true,true),Err(Hold::Warming));
        assert_eq!(c.check_claim_readiness(&old,1,102,Some(&old.image),true,true,true),Ok(()));
        assert_eq!(c.check_claim_readiness(&old,1,102,Some(&old.image),true,true,false),Err(Hold::NoAgreement));
    }
}
