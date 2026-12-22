//! Durable single-launch reservation for an authenticated offline fixture.
//! This module never runs jobs and is currently linked only to test builds.
use crate::{podman_claim::Verified,runtime_admission::{decide,Decision,Inputs}};
use std::{ffi::CString,fs::{File,OpenOptions},io::{self,Write},
    os::fd::{AsRawFd,FromRawFd},os::unix::fs::{MetadataExt,OpenOptionsExt},path::Path};

#[derive(Debug)]
pub(crate) enum Blocked { Admission(Decision), WrongClaim, UnsafeDirectory, AlreadyReserved, Io }

pub(crate) fn reserve(directory:&Path, claim:&Verified, i:Inputs<'_>)->Result<(),Blocked> {
    reserve_mode(directory,claim,i,Decision::AllowOfflineFixture,b"offline-fixture-reservation-v1\n")
}

pub(crate) fn reserve_released(directory:&Path, claim:&Verified, i:Inputs<'_>)->Result<(),Blocked> {
    reserve_mode(directory,claim,i,Decision::AllowReleased,b"released-batch-reservation-v1\n")
}

fn reserve_mode(directory:&Path,claim:&Verified,i:Inputs<'_>,required:Decision,record:&[u8])->Result<(),Blocked> {
    let e=i.expected;
    if claim.service!=e.service || claim.variant!=e.variant || claim.worker!=e.worker ||
       claim.build!=e.build || claim.manifest_sha256!=e.runtime_manifest || claim.release_sha256!=e.release ||
       claim.lease_until<=i.now || claim.job_id.len()!=32 ||
       !claim.job_id.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) {
        return Err(Blocked::WrongClaim);
    }
    let allow=decide(i);
    if allow!=required {return Err(Blocked::Admission(allow));}
    reserve_record(directory,&claim.job_id,record)
}

pub(crate) fn reserve_session(directory:&Path,id:&str)->Result<(),Blocked>{
    if id.len()!=32 || !id.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) {
        return Err(Blocked::WrongClaim)
    }
    reserve_record(directory,id,b"released-session-reservation-v1\n")
}

fn reserve_record(directory:&Path,id:&str,record:&[u8])->Result<(),Blocked>{
    let dir=OpenOptions::new().read(true).custom_flags(libc::O_DIRECTORY|libc::O_NOFOLLOW|libc::O_CLOEXEC)
        .open(directory).map_err(|_|Blocked::UnsafeDirectory)?;
    let m=dir.metadata().map_err(|_|Blocked::UnsafeDirectory)?;
    let uid=unsafe {libc::geteuid()};
    if uid==0 || m.uid()!=uid || m.mode()&0o777 != 0o700 {return Err(Blocked::UnsafeDirectory);}
    let name=CString::new(format!("{id}.reservation")).map_err(|_|Blocked::WrongClaim)?;
    // Pin the checked directory with its descriptor. Even if a pathname changes,
    // a duplicate still cannot replace the first marker in this private store.
    let fd=unsafe {libc::openat(dir.as_raw_fd(),name.as_ptr(),
                    libc::O_WRONLY|libc::O_CREAT|libc::O_EXCL|libc::O_NOFOLLOW|libc::O_CLOEXEC,0o600 as libc::mode_t)};
    if fd<0 {
        return Err(if io::Error::last_os_error().kind()==io::ErrorKind::AlreadyExists {
            Blocked::AlreadyReserved
        } else {Blocked::Io});
    }
    let mut file=unsafe {File::from_raw_fd(fd)};
    // No claim input, worker secret, or full lease is written to the record.
    // On an interrupted write the marker stays present and prevents a second launch.
    file.write_all(record).and_then(|_|file.sync_all())
        .and_then(|_|dir.sync_all()).map_err(|_|Blocked::Io)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime_admission::{AdmissionMode,Evidence,Lane};
    use std::{fs,os::unix::fs::{DirBuilderExt,PermissionsExt,symlink}};
    struct Scratch(std::path::PathBuf);
    impl Scratch {
        fn new()->Self {
            let random=ring::rand::generate::<[u8;8]>(&ring::rand::SystemRandom::new()).unwrap().expose();
            let dir=std::env::temp_dir().join(format!("mr-reserve-{:016x}",u64::from_ne_bytes(random)));
            fs::DirBuilder::new().mode(0o700).create(&dir).unwrap();
            Self(dir)
        }
    }
    impl Drop for Scratch {fn drop(&mut self){let _=fs::remove_dir_all(&self.0);}}
    fn ready()->Inputs<'static>{
        let expected=Lane{service:"image-reducer",variant:"png",worker:"worker",build:"build",
            runtime_manifest:"manifest",release:"release"};
        let evidence=Evidence{lane:expected,valid_from:100,expires_at:120,mode:AdmissionMode::OfflineFixture};
        Inputs{mode:AdmissionMode::OfflineFixture,operator_opt_in:true,capacity_ok:true,consecutive_checkins:2,
            control_fresh:true,rootless_delegated:true,expected,qualification:Some(evidence),authorization:Some(evidence),now:110}
    }
    fn claim()->Verified {
        Verified{job_id:"2".repeat(32),worker:"worker".into(),build:"build".into(),manifest_sha256:"manifest".into(),
            release_sha256:"release".into(),lease:"secret".into(),lease_until:120,service:"image-reducer".into(),
            variant:"png".into(),input:b"unused customer bytes".to_vec()}
    }
    #[test] fn one_reservation_survives_reopen_and_does_not_store_payload() {
        if unsafe {libc::geteuid()}==0 {return;}
        let d=Scratch::new();let c=claim();
        reserve(&d.0,&c,ready()).unwrap();
        let p=d.0.join(format!("{}.reservation",c.job_id));
        assert_eq!(fs::read(&p).unwrap(),b"offline-fixture-reservation-v1
");
        assert_eq!(fs::metadata(&p).unwrap().permissions().mode()&0o777,0o600);
        assert!(matches!(reserve(&d.0,&c,ready()),Err(Blocked::AlreadyReserved)));
    }
    #[test] fn blocks_symlink_and_unprotected_state() {
        if unsafe {libc::geteuid()}==0 {return;}
        let outer=Scratch::new();let private=Scratch::new();let link=outer.0.join("alias");
        symlink(&private.0,&link).unwrap();
        assert!(matches!(reserve(&link,&claim(),ready()),Err(Blocked::UnsafeDirectory)));
        fs::set_permissions(&private.0,fs::Permissions::from_mode(0o755)).unwrap();
        assert!(matches!(reserve(&private.0,&claim(),ready()),Err(Blocked::UnsafeDirectory)));
    }
    #[test] fn enforces_gate_again_before_reserving() {
        let d=Scratch::new();let mut c=claim();c.worker="wrong".into();
        assert!(matches!(reserve(&d.0,&c,ready()),Err(Blocked::WrongClaim)));
        let mut c=claim();c.lease_until=110;
        assert!(matches!(reserve(&d.0,&c,ready()),Err(Blocked::WrongClaim)));
        let mut i=ready();i.operator_opt_in=false;
        assert!(matches!(reserve(&d.0,&claim(),i),Err(Blocked::Admission(Decision::Disabled))));
        let mut i=ready();i.mode=AdmissionMode::Released;
        i.qualification.as_mut().unwrap().mode=AdmissionMode::Released;
        i.authorization.as_mut().unwrap().mode=AdmissionMode::Released;
        assert!(matches!(reserve(&d.0,&claim(),i),Err(Blocked::Admission(Decision::AllowReleased))));
        assert_eq!(fs::read_dir(&d.0).unwrap().count(),0);
    }
    #[test] fn concurrent_claim_reservations_start_only_once() {
        if unsafe {libc::geteuid()}==0 {return;}
        let d=Scratch::new();let path=d.0.clone();
        let one=std::thread::spawn(move||reserve(&path,&claim(),ready()));
        let two=reserve(&d.0,&claim(),ready());
        let results=[one.join().unwrap(),two];
        assert_eq!(results.iter().filter(|r|r.is_ok()).count(),1);
        assert_eq!(results.iter().filter(|r|matches!(r,Err(Blocked::AlreadyReserved))).count(),1);
    }
}