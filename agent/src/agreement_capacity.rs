//! Extensible resource contract for Worker WorkerCapacityGuard and Agreements, no network or host mutations.
//! The caller keeps an atomic lock around admission and persists approved agreement state.
use std::collections::BTreeMap;

#[derive(Clone,Copy,Debug,Default,Eq,PartialEq)]
pub(crate) struct Resource {
    pub ram_mib:u64,pub cpu_milli:u64,pub disk_mib:u64,pub slots:u64,
}
impl Resource{
    fn checked_add(self,o:Self)->Option<Self>{
        Some(Self{ram_mib:self.ram_mib.checked_add(o.ram_mib)?,cpu_milli:self.cpu_milli.checked_add(o.cpu_milli)?,
            disk_mib:self.disk_mib.checked_add(o.disk_mib)?,slots:self.slots.checked_add(o.slots)?})
    }
    fn times(self,n:u64)->Option<Self>{
        Some(Self{ram_mib:self.ram_mib.checked_mul(n)?,cpu_milli:self.cpu_milli.checked_mul(n)?,
            disk_mib:self.disk_mib.checked_mul(n)?,slots:self.slots.checked_mul(n)?})
    }
    fn minus(self,o:Self)->Self{
        Self{ram_mib:self.ram_mib.saturating_sub(o.ram_mib),cpu_milli:self.cpu_milli.saturating_sub(o.cpu_milli),
            disk_mib:self.disk_mib.saturating_sub(o.disk_mib),slots:self.slots.saturating_sub(o.slots)}
    }
    fn valid_job(self)->bool{self.ram_mib>0&&self.cpu_milli>0&&self.slots==1}
}
#[derive(Clone,Copy,Debug,Eq,PartialEq)]
pub(crate) struct Agreement {pub per_job:Resource,pub concurrency:u32}
#[derive(Debug,Eq,PartialEq)]
pub(crate) enum Hold { Invalid, Overflow, OverCommitted(Resource), ActualShortage(Resource), AtConcurrency, NoAgreement, ExistingJobs, Duplicate, StaleSample }
pub(crate) struct WorkerCapacityGuard { total:Resource, reserve:Resource, agreed:BTreeMap<String,Agreement>, active:BTreeMap<String,String>, sample:Option<(u64,Resource,Resource)> }
impl WorkerCapacityGuard{
    pub(crate) fn new(total:Resource,reserve:Resource)->Self{
        Self{total,reserve,agreed:BTreeMap::new(),active:BTreeMap::new(),sample:None}
    }
    pub(crate) fn set_service_agreement(&mut self,service:&str,new:Agreement)->Result<(),Hold>{
        if service.is_empty()||!new.per_job.valid_job()||new.concurrency==0{return Err(Hold::Invalid)}
        if self.active.values().any(|s|s==service)&&self.agreed.get(service)!=Some(&new){return Err(Hold::ExistingJobs)}
        let demand=new.per_job.times(u64::from(new.concurrency)).ok_or(Hold::Overflow)?;
        let all=self.agreed.iter().filter(|(k,_)|k.as_str()!=service)
            .try_fold(demand, |sum,(_,a)|sum.checked_add(a.per_job.times(u64::from(a.concurrency))?))
            .ok_or(Hold::Overflow)?;
        let shortage=all.minus(self.total.minus(self.reserve));
        if shortage!=Resource::default(){return Err(Hold::OverCommitted(shortage))}
        self.agreed.insert(service.to_owned(),new);
        Ok(())
    }
    // Advisory only: extra slots for a new service, within both the agreement budget
    // and the freshest measured headroom. The caller must still obtain approval
    // and reserve actual capacity atomically before accepting any job.
    #[allow(dead_code)] // Not yet exposed by the production agreement API.
    pub(crate) fn recommend_additional_slots(&self, service:&str, per_job:Resource,
        sample_id:u64,current_free:Resource)->Result<u32,Hold>{
        if service.is_empty()||!per_job.valid_job()||self.agreed.contains_key(service){return Err(Hold::Invalid)}
        let committed=self.agreed.values().try_fold(Resource::default(), |sum,a|
            sum.checked_add(a.per_job.times(u64::from(a.concurrency))?)).ok_or(Hold::Overflow)?;
        let (free,pending)=match self.sample{
            Some((id,_,_)) if id>sample_id=>return Err(Hold::StaleSample),
            Some((id,free,pending)) if id==sample_id=>(free,pending),
            _=>(current_free,Resource::default()),
        };
        let budget=self.total.minus(self.reserve).minus(committed);
        let live=free.minus(self.reserve).minus(pending);
        let mut slots=u64::from(u32::MAX);
        for (cost,agreed_free,measured_free) in [
            (per_job.ram_mib,budget.ram_mib,live.ram_mib),
            (per_job.cpu_milli,budget.cpu_milli,live.cpu_milli),
            (per_job.disk_mib,budget.disk_mib,live.disk_mib),
            (per_job.slots,budget.slots,live.slots),
        ] {
            if cost!=0 { slots=slots.min(agreed_free.min(measured_free)/cost); }
        }
        Ok(slots as u32)
    }
    // current_free has already accounted for running jobs. Pass a fresh measurement,
    // subtract only the host safety reserve, not an additional copy of the same workloads.
    pub(crate) fn reserve_job_capacity(&mut self,service:&str,id:&str,sample_id:u64,current_free:Resource)->Result<(),Hold>{
        if id.is_empty(){return Err(Hold::Invalid)}
        if self.active.contains_key(id){return Err(Hold::Duplicate)}
        let a=self.agreed.get(service).ok_or(Hold::NoAgreement)?;
        if self.active.values().filter(|s|s.as_str()==service).count()>=a.concurrency as usize{
            return Err(Hold::AtConcurrency)
        }
        // An already-used snapshot cannot be inflated or reused without charging new reservations.
        let (free,reserved)=match self.sample{
            Some((id,_,_)) if id>sample_id=>return Err(Hold::StaleSample),
            Some((id,free,reserved)) if id==sample_id=>(free,reserved),
            _=>(current_free,Resource::default()),
        };
        self.sample=Some((sample_id,free,reserved));
        let short=a.per_job.minus(free.minus(self.reserve).minus(reserved));
        if short!=Resource::default(){return Err(Hold::ActualShortage(short))}
        self.sample=Some((sample_id,free,reserved.checked_add(a.per_job).ok_or(Hold::Overflow)?));
        self.active.insert(id.to_owned(),service.to_owned());
        Ok(())
    }
    pub(crate) fn release_job_capacity(&mut self,id:&str)->bool{self.active.remove(id).is_some()}
}
#[cfg(test)]
mod tests{
    use super::*;
    fn r(ram:u64,slots:u64)->Resource{Resource{ram_mib:ram,cpu_milli:ram/2,disk_mib:ram*2,slots}}
    fn a(per_job:u64,n:u32)->Agreement{Agreement{per_job:r(per_job,1),concurrency:n}}
    #[test]
    fn recommends_only_additional_capacity_and_never_changes_agreements(){
        let mut sense=WorkerCapacityGuard::new(r(4096,8),r(512,1));
        sense.set_service_agreement("image",a(768,2)).unwrap();
        let profile=r(512,1);
        assert_eq!(sense.recommend_additional_slots("vm",profile,5,r(4096,8)),Ok(4));
        assert_eq!(sense.recommend_additional_slots("vm",profile,5,r(1023,8)),Ok(0));
        let disk_bound=Resource{disk_mib:2048,..r(4096,8)};
        assert_eq!(sense.recommend_additional_slots("vm",profile,5,disk_bound),Ok(1));
        sense.reserve_job_capacity("image","pending",5,r(2304,8)).unwrap();
        assert_eq!(sense.recommend_additional_slots("vm",profile,5,r(4096,8)),Ok(2));
        assert_eq!(sense.recommend_additional_slots("vm",profile,4,r(4096,8)),Err(Hold::StaleSample));
        assert!(!sense.agreed.contains_key("vm"));
    }
    #[test]fn agreement_checks_the_whole_worker_without_mutating_on_rejection(){
        let mut s=WorkerCapacityGuard::new(r(2048,4),r(512,1));
        s.set_service_agreement("image",a(512,2)).unwrap();
        s.set_service_agreement("office",a(512,1)).unwrap();
        assert_eq!(s.set_service_agreement("static",a(256,1)),Err(Hold::OverCommitted(r(256,1))));
        assert_eq!(s.reserve_job_capacity("static","x",1,r(2048,4)),Err(Hold::NoAgreement));
        assert_eq!(s.set_service_agreement("image",a(1024,2)),Err(Hold::OverCommitted(r(1024,0))));
        assert_eq!(s.agreed["image"],a(512,2));
    }
    #[test]fn falling_resources_report_shortage_and_preserve_existing_work(){
        let mut s=WorkerCapacityGuard::new(r(2048,4),r(512,1));
        s.set_service_agreement("office",a(512,1)).unwrap();
        assert_eq!(s.reserve_job_capacity("office","x",1,r(900,4)),Err(Hold::ActualShortage(r(124,0))));
        s.reserve_job_capacity("office","x",2,r(2048,4)).unwrap();
        assert_eq!(s.reserve_job_capacity("office","y",1,r(2048,4)),Err(Hold::AtConcurrency));
        assert_eq!(s.set_service_agreement("office",a(600,1)),Err(Hold::ExistingJobs));
        assert!(s.release_job_capacity("x"));
        assert!(!s.release_job_capacity("x"));
        s.reserve_job_capacity("office","y",3,r(1800,4)).unwrap();
    }
    #[test]fn two_reservations_cannot_double_spend_one_measurement(){
        let mut s=WorkerCapacityGuard::new(r(3000,6),r(512,1));
        s.set_service_agreement("image",a(768,2)).unwrap();
        s.reserve_job_capacity("image","a",10,r(1800,5)).unwrap();
        assert_eq!(s.reserve_job_capacity("image","b",10,r(2500,5)),Err(Hold::ActualShortage(r(248,0))));
        assert_eq!(s.reserve_job_capacity("image","b",9,r(2500,5)),Err(Hold::StaleSample));
        s.reserve_job_capacity("image","b",11,r(1800,5)).unwrap();
    }
    #[test] fn a_new_shortage_cannot_be_overridden_by_an_older_or_inflated_reading(){
        let mut s=WorkerCapacityGuard::new(r(3200,6),r(512,1));
        s.set_service_agreement("image",a(768,2)).unwrap();
        s.reserve_job_capacity("image","a",10,r(2800,5)).unwrap();
        assert!(matches!(s.reserve_job_capacity("image","b",11,r(900,4)),Err(Hold::ActualShortage(_))));
        assert_eq!(s.reserve_job_capacity("image","b",10,r(2800,5)),Err(Hold::StaleSample));
        assert!(matches!(s.reserve_job_capacity("image","b",11,r(2800,5)),Err(Hold::ActualShortage(_))));
        s.reserve_job_capacity("image","b",12,r(2800,5)).unwrap();
    }
}
