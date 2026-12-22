//! Closed offline Unix-socket wire contract. No shell or image selection.
use crate::{error,now};
use ring::digest;
use std::{io::{self,Read,Write},mem::{size_of,MaybeUninit},os::{
    fd::AsRawFd,unix::{fs::{FileTypeExt,MetadataExt},net::UnixStream}},
    path::Path,time::{Duration,Instant}};
const MAX:usize=2*1024*1024;
const SOCKET:&str="/run/microrunner-appliance-lab/fixture-broker.sock";
#[derive(Clone,Copy)]
pub(crate) enum Kind{Png,Xlsx}
impl Kind{
    fn values(self)->(u8,usize,&'static str){
        match self{
            Self::Png=>(1,162,"471ed578b8ce71b299021b1b5aaf76263c1426e50f116428fcc902b66daf22d3"),
            Self::Xlsx=>(2,340,"30d5a36ea3a8254b79f735129da571fb5424c8e0272b2adb75a0b3e0822595d9"),
        }
    }
}
fn peer_uid(conn:&UnixStream)->io::Result<u32>{
    let mut creds=MaybeUninit::<libc::ucred>::uninit();
    let mut len=size_of::<libc::ucred>() as libc::socklen_t;
    let rc=unsafe{libc::getsockopt(conn.as_raw_fd(),libc::SOL_SOCKET,libc::SO_PEERCRED,creds.as_mut_ptr().cast(),&mut len)};
    if rc!=0 || len as usize!=size_of::<libc::ucred>(){return Err(error("Could not identify local renderer"));}
    let creds=unsafe{creds.assume_init()};
    if creds.pid<=0{return Err(error("Invalid renderer PID"));}
    Ok(creds.uid)
}
pub(crate) fn request(kind:Kind,input:&[u8],deadline:u64)->io::Result<Vec<u8>>{
    let (_,len,pin)=kind.values();
    if input.len()!=len || deadline<=now()?{return Err(error("Expired or unsupported offline render"));}
    let path=Path::new(SOCKET);
    let p=std::fs::symlink_metadata(path.parent().ok_or_else(||error("Broker parent missing"))?)?;
    let s=std::fs::symlink_metadata(path)?;
    if !p.is_dir() || p.uid()!=0 || p.mode()&0o022!=0 || !s.file_type().is_socket() ||
       s.uid()==0 || s.mode()&0o007!=0{return Err(error("Untrusted local renderer socket"));}
    let mut conn=UnixStream::connect(path)?;
    if peer_uid(&conn)?!=s.uid(){return Err(error("Wrong renderer process identity"));}
    conn.set_write_timeout(Some(Duration::from_secs(2)))?;
    conn.set_read_timeout(Some(Duration::from_secs(2)))?;
    exchange(&mut conn,kind,input,deadline,pin,now)
}
fn hex(data:&[u8])->String{
    digest::digest(&digest::SHA256,data).as_ref().iter().map(|b|format!("{b:02x}")).collect()
}
fn exact(conn:&mut impl Read,mut rest:&mut [u8],deadline:u64,t:&impl Fn()->io::Result<u64>)->io::Result<()>{
    let local_timeout=Instant::now()+Duration::from_secs(12);
    while !rest.is_empty(){
        if t()?>=deadline || Instant::now()>=local_timeout{return Err(error("Offline renderer deadline exceeded"));}
        let n=match conn.read(rest){
            Err(e) if matches!(e.kind(),io::ErrorKind::WouldBlock|io::ErrorKind::TimedOut|io::ErrorKind::Interrupted)=>continue,
            result=>result?,
        };
        if n==0{return Err(error("Incomplete offline renderer response"));}
        rest=&mut rest[n..];
    }
    Ok(())
}
fn exchange(conn:&mut (impl Read+Write),kind:Kind,input:&[u8],deadline:u64,pin:&str,t:impl Fn()->io::Result<u64>)->io::Result<Vec<u8>>{
    let (tag,len,_)=kind.values();
    if input.len()!=len || t()?>=deadline{return Err(error("Render grant cannot start"));}
    conn.write_all(b"MRQ1")?;conn.write_all(&[tag])?;
    conn.write_all(&(len as u32).to_be_bytes())?;conn.write_all(input)?;conn.flush()?;
    let mut h=[0u8;8];exact(conn,&mut h,deadline,&t)?;
    if &h[..4]!=b"MRR1"{return Err(error("Invalid offline renderer response"));}
    let n=u32::from_be_bytes(h[4..].try_into().expect("fixed size header")) as usize;
    if n==0 || n>MAX{return Err(error("Offline renderer response exceeded limit"));}
    let mut output=vec![0;n];exact(conn,&mut output,deadline,&t)?;
    if t()?>=deadline || hex(&output)!=pin{return Err(error("Expired or changed offline artifact"));}
    Ok(output)
}

#[cfg(test)]
mod tests{
    use super::*;
    use std::{cell::Cell,io::Cursor};
    struct Wire{incoming:Cursor<Vec<u8>>,sent:Vec<u8>}
    impl Read for Wire{fn read(&mut self,b:&mut[u8])->io::Result<usize>{self.incoming.read(b)}}
    impl Write for Wire{fn write(&mut self,b:&[u8])->io::Result<usize>{self.sent.write(b)}
        fn flush(&mut self)->io::Result<()>{Ok(())}}
    fn wire(out:&[u8])->Wire{
        let mut v=b"MRR1".to_vec();v.extend((out.len() as u32).to_be_bytes());v.extend(out);
        Wire{incoming:Cursor::new(v),sent:vec![]}
    }
    #[test] fn fixed_png_and_excel_frames(){
        let mut w=wire(b"test");
        assert_eq!(exchange(&mut w,Kind::Png,&[1;162],110,&hex(b"test"),||Ok(100)).unwrap(),b"test");
        assert_eq!(&w.sent[..9],&[77,82,81,49,1,0,0,0,162]);
        let mut w=wire(b"test");
        exchange(&mut w,Kind::Xlsx,&[1;340],110,&hex(b"test"),||Ok(100)).unwrap();
        assert_eq!(&w.sent[..9],&[77,82,81,49,2,0,0,1,84]);
    }
    #[test] fn rejects_large_truncated_and_changed_outputs(){
        let mut w=wire(b"test");w.incoming.get_mut()[4..].fill(255);
        assert!(exchange(&mut w,Kind::Png,&[1;162],110,"",||Ok(100)).is_err());
        let mut w=wire(b"test");w.incoming.get_mut().pop();
        assert!(exchange(&mut w,Kind::Png,&[1;162],110,&hex(b"test"),||Ok(100)).is_err());
        let mut w=wire(b"changed");
        assert!(exchange(&mut w,Kind::Png,&[1;162],110,&hex(b"test"),||Ok(100)).is_err());
    }
    #[test] fn expiry_before_launch_or_during_reply_is_terminal(){
        let mut w=wire(b"test");
        assert!(exchange(&mut w,Kind::Png,&[1;162],110,"",||Ok(110)).is_err() && w.sent.is_empty());
        let mut w=wire(b"test");let calls=Cell::new(0);
        assert!(exchange(&mut w,Kind::Png,&[1;162],110,&hex(b"test"),||{
            calls.set(calls.get()+1);Ok(if calls.get()<3 {109} else {110})
        }).is_err());
    }
    #[test] fn kernel_peer_credentials_are_available(){
        let (a,_)=UnixStream::pair().unwrap();assert_eq!(peer_uid(&a).unwrap(),unsafe{libc::geteuid()});
    }
    #[test] fn wrong_length_is_rejected_even_when_socket_missing(){
        assert!(request(Kind::Png,&[],u64::MAX).is_err());
    }
}
