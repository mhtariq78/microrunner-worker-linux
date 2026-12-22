use serde::Deserialize;
use std::io::{self,Read,Write};

const INPUT_LIMIT:u64=512;
const PDF:&[u8]=include_bytes!("../fixtures/synthetic.pdf");

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {fixture:Fixture}

#[derive(Deserialize)]
enum Fixture {
    #[serde(rename="synthetic-v1")]
    SyntheticV1,
}

fn render(input:&[u8])->Result<&'static [u8],()> {
    if input.len() as u64>INPUT_LIMIT{return Err(())}
    match serde_json::from_slice::<Request>(input).map_err(|_|())?.fixture {
        Fixture::SyntheticV1=>Ok(PDF),
    }
}

fn main(){
    let mut data=Vec::new();
    if std::env::args_os().len()!=1 {
        eprintln!("Unexpected Synthetic Render arguments.");
        std::process::exit(2)
    }
    if io::stdin().lock().take(INPUT_LIMIT+1).read_to_end(&mut data).is_err() {
        eprintln!("Synthetic Render input unavailable.");
        std::process::exit(3)
    }
    match render(&data) {
        Ok(pdf)=>if io::stdout().lock().write_all(pdf).is_err() {
            eprintln!("Synthetic Render output unavailable.");
            std::process::exit(3)
        },
        Err(())=>{
            eprintln!("Expected the fixed synthetic-v1 fixture.");
            std::process::exit(2)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_exact_replay() {
        assert_eq!(render(br#"{"fixture":"synthetic-v1"}"#).unwrap(),PDF);
        assert_eq!(render(br#"{ "fixture" : "synthetic-v1" }"#).unwrap(),PDF);
        assert!(PDF.starts_with(b"%PDF-"));
    }
    #[test]
    fn rejects_extras_and_other_fixtures() {
        for raw in [
            b"".as_slice(),br#"{}"#,br#"{"fixture":"actual-document"}"#,
            br#"{"fixture":"synthetic-v1","url":"https://example.invalid/"}"#,
            br#"{"fixture":"synthetic-v1","fixture":"synthetic-v1"}"#,
            br#"{"fixture":null}"#,br#"{"fixture":"synthetic-v1"}{}"#,
        ] {assert!(render(raw).is_err());}
        let mut large=br#"{"fixture":"synthetic-v1"}"#.to_vec();
        large.resize(INPUT_LIMIT as usize+1,b' ');
        assert!(render(&large).is_err());
    }
}
