mod image_reduce;
mod jobs {
    pub fn exact(v: &serde_json::Value, keys: &[&str]) -> bool {
        v.as_object().is_some_and(|map| map.len()==keys.len() && keys.iter().all(|k|map.contains_key(*k)))
    }
    pub fn valid_id(v: &str) -> bool {
        v.len()==36 && v.bytes().enumerate().all(|(i,b)| if [8,13,18,23].contains(&i) { b==b'-' } else { b.is_ascii_digit() || (b'a'..=b'f').contains(&b) })
    }
    #[cfg(test)]
    pub fn chunk(out:&mut Vec<u8>,tag:&[u8;4],data:&[u8]){
        out.extend((data.len() as u32).to_be_bytes());out.extend(tag);out.extend(data);
        let mut c=!0u32;
        for &b in tag.iter().chain(data){c^=u32::from(b);for _ in 0..8{c=(c>>1)^if c&1!=0{0xedb88320}else{0};}}
        out.extend((!c).to_be_bytes());
    }
}
use base64::{Engine,engine::general_purpose::STANDARD};
use std::io::{self, Read, Write};
const MAX: usize=2*1024*1024;
fn decode() -> Result<(), ()> {
    let mut input=Vec::new();
    io::stdin().take((MAX+1) as u64).read_to_end(&mut input).map_err(|_|())?;
    if input.is_empty() || input.len()>MAX {return Err(())}
    let envelope=serde_json::json!({"schema":1,"job_id":"00000000-0000-0000-0000-000000000000",
        "operation":image_reduce::OP,"input":{"image_b64":STANDARD.encode(&input),"max_edge":160,"output_format":"png"}});
    let result=image_reduce::execute_bytes(&serde_json::to_vec(&envelope).map_err(|_|())?).map_err(|_|())?;
    let bytes=STANDARD.decode(result["result"]["image_b64"].as_str().ok_or(())?).map_err(|_|())?;
    if bytes.len()>96*1024 || !bytes.starts_with(b"\x89PNG\r\n\x1a\n"){return Err(())}
    io::stdout().lock().write_all(&bytes).map_err(|_|())
}
fn main() {
    let mut args=std::env::args_os().skip(1);
    if args.next().as_deref()!=Some(std::ffi::OsStr::new("--decode")) || args.next().is_some(){
        std::process::exit(4);
    }
    if decode().is_err(){std::process::exit(2)}
}
