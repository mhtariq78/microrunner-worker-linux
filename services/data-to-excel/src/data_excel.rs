//! Isolated Data → Excel v1. Plain synthetic snapshot only; not a dispatch job.
use serde_json::Value;
use std::{collections::HashSet, fmt::Write as _, io::{Cursor, Read, Write}};
use zip::{write::SimpleFileOptions, CompressionMethod, ZipArchive, ZipWriter};

pub const INPUT_CAP: usize = 512 * 1024;
const OUTPUT_CAP: usize = 1024 * 1024;
const INVALID: &str = "Invalid Data to Excel request.";
const EXPORT: &str = "Could not generate workbook.";
type Result<T> = std::result::Result<T, &'static str>;

const SPREADSHEET: &str = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
const REL: &str = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
const PKG: &str = "http://schemas.openxmlformats.org/package/2006/relationships";
const CT: &str = "http://schemas.openxmlformats.org/package/2006/content-types";
const MIME_NS: &str = "application/vnd.openxmlformats-officedocument.spreadsheetml.";

enum Kind<'a> {
    Choice(Vec<&'a str>),
    Boolean,
    Rating,
    Number,
    Text,
}
struct Field<'a> { id: &'a str, label: &'a str, kind: Kind<'a> }

fn label(v: &Value, max: usize) -> Result<&str> {
    v.as_str().filter(|s| !s.is_empty() && s.chars().count() <= max && !s.chars().any(|c| (c as u32) < 32))
        .ok_or(INVALID)
}

fn field(v: &Value) -> Result<Field<'_>> {
    let choice = v["type"] == "choice";
    let allowed = if choice { &["id", "label", "type", "options"][..] } else { &["id", "label", "type"][..] };
    if !crate::jobs::exact(v, allowed) { return Err(INVALID); }
    let id = label(&v["id"],64)?;
    if !id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-') { return Err(INVALID); }
    let kind = match v["type"].as_str() {
        Some("choice") => {
            let options = v["options"].as_array().filter(|a| (2..=20).contains(&a.len())).ok_or(INVALID)?;
            Kind::Choice(options.iter().map(|v| label(v,160)).collect::<Result<Vec<_>>>()?)
        }
        Some("boolean") => Kind::Boolean,
        Some("rating") => Kind::Rating,
        Some("number") => Kind::Number,
        Some("text"|"multiline") => Kind::Text,
        _ => return Err(INVALID),
    };
    Ok(Field{id, label:label(&v["label"],160)?,kind})
}

enum Cell<'a> { Blank, Boolean(bool), Number(&'a serde_json::Number), Text(&'a str) }
fn cell<'a>(v: &'a Value, field: &'a Field<'_>) -> Result<Cell<'a>> {
    if v.is_null() { return Ok(Cell::Blank); }
    match &field.kind {
        Kind::Choice(options) => {
            let index = v.as_u64().and_then(|n| usize::try_from(n).ok()).ok_or(INVALID)?;
            options.get(index).map(|s| Cell::Text(s)).ok_or(INVALID)
        }
        Kind::Boolean => v.as_bool().map(Cell::Boolean).ok_or(INVALID),
        Kind::Rating => {
            if v.as_u64().is_some_and(|n| (1..=5).contains(&n)) {
                Ok(Cell::Number(v.as_number().ok_or(INVALID)?))
            } else { Err(INVALID) }
        }
        Kind::Number => {
            if v.as_f64().is_some_and(|n| n.is_finite() && (-1e15..=1e15).contains(&n)) {
                Ok(Cell::Number(v.as_number().ok_or(INVALID)?))
            } else { Err(INVALID) }
        }
        Kind::Text => v.as_str().filter(|s| s.chars().count() <= 2000
                && !s.chars().any(|c| (c as u32) < 32 && !matches!(c, '\n'|'\t'|'\r')))
            .map(Cell::Text).ok_or(INVALID),
    }
}

// SpreadsheetML interprets _xNNNN_ tokens even inside literal text. Escape the
// leading underscore separately; prefixing a plain apostrophe would alter data.
fn write_literal(out: &mut String, mut text: &str) {
    while !text.is_empty() {
        let b = text.as_bytes();
        if b.get(..7).is_some_and(|p|
            p.starts_with(b"_x") && p[2..6].iter().all(u8::is_ascii_hexdigit) && p[6] == b'_')
        {
            out.push_str("_x005F_");
            out.push_str(&text[1..7]);
            text=&text[7..];
            continue;
        }
        let c = text.chars().next().expect("nonempty text");
        match c {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '\r' => out.push_str("&#13;"),
            '\u{fffe}'|'\u{ffff}' => out.push('\u{fffd}'),
            _ => out.push(c),
        }
        text = &text[c.len_utf8()..];
    }
}

fn write_cell(out: &mut String, col: usize, row: usize, value: Cell<'_>) {
    // Columns restricted above to A–T.
    let col = char::from(b'A' + col as u8);
    match value {
        Cell::Blank => {}
        Cell::Boolean(v) => write!(out,"<c r=\"{col}{row}\" t=\"b\"><v>{}</v></c>",u8::from(v)).unwrap(),
        Cell::Number(v) => write!(out,"<c r=\"{col}{row}\"><v>{v}</v></c>").unwrap(),
        Cell::Text(v) => {
            write!(out,"<c r=\"{col}{row}\" t=\"inlineStr\"><is><t xml:space=\"preserve\">").unwrap();
            write_literal(out, v);
            out.push_str("</t></is></c>");
        }
    }
}

fn workbook(sheet: String) -> Result<Vec<u8>> {
    let content_types = format!(r#"<Types xmlns="{CT}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="{MIME_NS}sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="{MIME_NS}worksheet+xml"/></Types>"#);
    let root = format!(r#"<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>"#);
    let book = format!(r#"<workbook xmlns="{SPREADSHEET}" xmlns:r="{REL}"><bookViews><workbookView/></bookViews><sheets><sheet name="Responses" sheetId="1" r:id="rId1"/></sheets></workbook>"#);
    let book_rels = format!(r#"<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>"#);
    let mut zip = ZipWriter::new(Cursor::new(Vec::new()));
    // Keep ZIP metadata identical across Windows and Linux so qualification can verify exact bytes.
    let options = SimpleFileOptions::default().system(zip::System::Unix)
        .last_modified_time(zip::DateTime::default()).compression_method(CompressionMethod::Deflated).compression_level(Some(5));
    for (name, xml) in [("[Content_Types].xml", content_types), ("_rels/.rels", root),
        ("xl/workbook.xml", book), ("xl/_rels/workbook.xml.rels", book_rels), ("xl/worksheets/sheet1.xml", sheet)] {
        zip.start_file(name, options).map_err(|_| EXPORT)?;
        zip.write_all(xml.as_bytes()).map_err(|_| EXPORT)?;
    }
    let bytes=zip.finish().map_err(|_| EXPORT)?.into_inner();
    if bytes.len()>OUTPUT_CAP { return Err("Workbook exceeds its output limit."); }
    Ok(bytes)
}

pub fn execute_bytes(input: &[u8]) -> Result<Vec<u8>> {
    if input.len() > INPUT_CAP { return Err(INVALID); }
    let request: Value = serde_json::from_slice(input).map_err(|_| INVALID)?;
    if !crate::jobs::exact(&request,&["job","fields","rows"]) || request["job"]!="xlsx" { return Err(INVALID); }
    let input_fields = request["fields"].as_array().filter(|f| (1..=20).contains(&f.len())).ok_or(INVALID)?;
    let rows = request["rows"].as_array().filter(|r| r.len() <= 200).ok_or(INVALID)?;
    let fields = input_fields.iter().map(field).collect::<Result<Vec<_>>>()?;
    let ids: HashSet<_> = fields.iter().map(|f| f.id).collect();
    if ids.len()!=fields.len() { return Err(INVALID); }
    let mut sheet = format!(r#"<worksheet xmlns="{SPREADSHEET}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><sheetData><row r="1">"#);
    for (i, field) in fields.iter().enumerate() { write_cell(&mut sheet, i, 1, Cell::Text(field.label)); }
    sheet.push_str("</row>");
    for (i, row) in rows.iter().enumerate() {
        let row = row.as_object().filter(|o| o.keys().all(|id| ids.contains(id.as_str()))).ok_or(INVALID)?;
        let row_num = i + 2;
        write!(sheet, "<row r=\"{row_num}\">").unwrap();
        for (n, f) in fields.iter().enumerate() {
            if let Some(v)=row.get(f.id) { write_cell(&mut sheet, n, row_num, cell(v,f)?); }
        }
        sheet.push_str("</row>");
    }
    sheet.push_str("</sheetData></worksheet>");
    workbook(sheet)
}

pub fn self_test() -> Result<()> {
    const FIXTURE: &str = r#"{"job":"xlsx","fields":[{"id":"memo","label":"=Title","type":"text"},{"id":"choice","label":"Choice","type":"choice","options":["Red","Blue"]},{"id":"amount","label":"Amount","type":"number"},{"id":"flag","label":"Checked","type":"boolean"}],"rows":[{"memo":"=1+1 & <tag> _x000A_\rnote","choice":1,"amount":1.5,"flag":false},{"memo":"اردو","choice":null}]}"#;
    let raw=execute_bytes(FIXTURE.as_bytes())?;
    let mut zip=ZipArchive::new(Cursor::new(raw)).map_err(|_| EXPORT)?;
    if zip.len()!=5 { return Err("Synthetic XLSX member count changed."); }
    let read_xml=|zip:&mut ZipArchive<Cursor<Vec<u8>>>, name:&str|->Result<String> {
        let part=zip.by_name(name).map_err(|_| EXPORT)?;
        let mut out=String::new();
        part.take(16_385).read_to_string(&mut out).map_err(|_| EXPORT)?;
        if out.len()>16_384 {return Err("Synthetic XLSX output was unexpectedly large.");}
        Ok(out)
    };
    let book=read_xml(&mut zip,"xl/workbook.xml")?;
    let sheet=read_xml(&mut zip,"xl/worksheets/sheet1.xml")?;
    if !book.contains("name=\"Responses\"") || !sheet.contains("topLeftCell=\"A2\"")
        || !sheet.contains("=1+1 &amp; &lt;tag&gt; _x005F_x000A_&#13;note") || !sheet.contains(">Blue<") ||
        !sheet.contains("<c r=\"C2\"><v>1.5</v></c>") || !sheet.contains("<c r=\"D2\" t=\"b\"><v>0</v></c>") ||
        !sheet.contains("اردو") || sheet.contains("<f>") || sheet.contains("r=\"B3\"") {
        return Err("Synthetic workbook cells did not match.");
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    #[test] fn workbook_fixture_matches_expected() { assert!(self_test().is_ok()); }
    #[test] fn literals_keep_xml_and_xstring_boundaries() {
        let mut result=String::new();
        write_literal(&mut result,"\u{fffe}_xAf09_ _xZZZZ_ <\rسلام\t");
        assert_eq!(result,"�_x005F_xAf09_ _xZZZZ_ &lt;&#13;سلام\t");
    }
    #[test] fn rejects_keys_roles_outliers_and_aggregate() {
        let run=|v:&Value| execute_bytes(v.to_string().as_bytes()).is_ok();
        let field=json!({"id":"f","label":"Field","type":"number"});
        let mut req=json!({"job":"xlsx","fields":[field],"rows":[{"f":1e15}]});
        assert!(run(&req));
        for invalid in [json!({"f":1e15+1.0}),json!({"f":true}),json!({"email":"fixture@example.org"}),json!({"answers":{"f":7}})] {
            req["rows"]=json!([invalid]);
            assert!(!run(&req));
        }
        req["rows"]=json!(vec![json!({});201]);
        assert!(!run(&req));
        req["rows"]=json!([]);
        req["job"]=json!("aggregate-xlsx");
        assert!(!run(&req));
        assert!(execute_bytes(&vec![b' ';INPUT_CAP+1]).is_err());
    }
    #[test] fn choice_and_rating_are_integer_and_bounded() {
        let mut req=json!({"job":"xlsx","fields":[{"id":"q","label":"Q","type":"choice","options":["A","B"]},{"id":"r","label":"R","type":"rating"}],"rows":[{"q":0,"r":5}]});
        let run=|v:&Value| execute_bytes(v.to_string().as_bytes()).is_ok();
        assert!(run(&req));
        for row in [json!({"q":true}),json!({"q":2}),json!({"q":1.0}),json!({"r":0}),json!({"r":6}),json!({"r":2.0})] {
            req["rows"]=json!([row]);
            assert!(!run(&req));
        }
        req["rows"]=json!([]);
        req["fields"][1]["id"]=json!("q");
        assert!(!run(&req));
    }
}
