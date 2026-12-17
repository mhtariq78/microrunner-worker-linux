//! One stdin-only XLSX adapter for the existing typed Worker contract.
use std::io::{self, Read, Write};

mod data_excel;

mod jobs {
    use serde_json::Value;
    // Exact predicate from the Windows Worker jobs module.
    pub(crate) fn exact(v:&Value,keys:&[&str])->bool{v.as_object().is_some_and(|o|o.len()==keys.len()&&keys.iter().all(|k|o.contains_key(*k)))}
}

fn main() -> std::process::ExitCode {
    if std::env::args_os().len() != 1 {
        eprintln!("Expected only a typed XLSX snapshot on stdin.");
        return std::process::ExitCode::from(2);
    }
    let mut input = Vec::new();
    let result = io::stdin().lock().take((data_excel::INPUT_CAP + 1) as u64)
        .read_to_end(&mut input)
        .map_err(|_| "Could not read XLSX request.")
        .and_then(|_| data_excel::execute_bytes(&input))
        .and_then(|book| io::stdout().lock().write_all(&book).map_err(|_| "Could not write workbook."));
    match result {
        Ok(()) => std::process::ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("{error}");
            std::process::ExitCode::from(2)
        }
    }
}
