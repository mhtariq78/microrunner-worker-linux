//! Calls the local enrollment broker; there is no HTTP equivalent.
use serde::{Deserialize, Serialize};
use std::{io::{BufRead, BufReader, Read, Write}, net::Shutdown, os::unix::net::UnixStream, time::Duration};

const SOCKET: &str = "/run/microrunner-kamaji-enroll.sock";
const LIMIT: u64 = 2048;
const AGREEMENTS_LIMIT: u64 = 80 * 1024;
const UNAVAILABLE: &str = "Local Kamaji enrollment service is unavailable.";

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Profile {
    worker_name: String, operator_name: String, email: String, phone: String,
    city: String, country: String, site: String, address: String,
}
#[derive(Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
enum Unit { Months, Years }
#[derive(Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
enum Expiry { NotifyAndRelink, Relink }
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct LeaseTerms { unit: Unit, amount: u8, on_expiry: Expiry }
#[derive(Deserialize, Serialize)]
#[serde(tag = "action", rename_all = "snake_case", deny_unknown_fields)]
pub enum LeaseCommand {
    Status {},
    Refresh { unit: Unit, amount: u8, on_expiry: Expiry, expected_revision: u64 },
    Request { unit: Unit, amount: u8, on_expiry: Expiry, expected_revision: u64 },
}
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct PendingLease {
    request_id: String, unit: Unit, amount: u8, on_expiry: Expiry,
    expected_revision: u64, requested_at: u64,
}
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct LeaseView {
    active: bool, expires_at: u64, server_time: u64, revision: u64,
    max_months: u8, on_expiry: Expiry, unit: Option<Unit>, amount: Option<u8>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pending_request: Option<PendingLease>,
}

#[derive(Deserialize, Serialize)]
#[serde(tag = "action", rename_all = "snake_case", deny_unknown_fields)]
pub enum Command {
    Status {},
    Request { email: String, profile: Profile, #[serde(default, skip_serializing_if = "Option::is_none")] requested_lease: Option<LeaseTerms>, #[serde(default, skip_serializing_if = "Option::is_none")] force_email: Option<bool> },
    Lease { lease: LeaseCommand },
    Verify { code: String },
    Approval {},
    Agreements {},
    AgreementSaveSet { worker: String, enable: Vec<String>, disable: Vec<String>, revision: u64 },
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct AgreementRow { id: String, label: String, reason: String, eligible: bool, agreed: bool }
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct AgreementsView { revision: u64, rows: Vec<AgreementRow> }

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Status {
    state: Phase,
    worker_id: Option<String>,
    relink: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    lease: Option<LeaseView>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    agreements: Option<AgreementsView>,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
enum Phase {
    NotLinked, Registered, CodeSent, PendingApproval, RelinkRequesting, EmailReverificationRequired, Checking, Rejected, Expired,
    LocalAdminRequired, InvalidRequest, InvalidCode, InvalidEmail, CodeRejected,
    ServiceUnavailable, Busy, OtherEnrollmentPending, InvalidProfile, InvalidLease,
    LeaseView, LeaseUnavailable, LeaseConflict, RateLimited, AgreementsView, AgreementsUnavailable, AgreementConflict, AgreementNotQualified, AgreementResultUnverified, AgreementWrongWorker, InvalidAgreementSelection, AgreementUnavailable,
}

fn exchange(command: Command) -> Result<Status, &'static str> {
    if matches!(&command, Command::Request{email,..} if email.is_empty() || email.len()>254)
        || matches!(&command, Command::Verify{code} if code.len()!=26 || !code.bytes().all(|b|b.is_ascii_uppercase() || matches!(b,b'2'..=b'7'))) {
        return Err("Invalid Kamaji enrollment input.");
    }
    let mut wire=serde_json::to_vec(&command).map_err(|_| UNAVAILABLE)?;
    if wire.len() as u64 >= LIMIT { return Err("Invalid Kamaji enrollment input."); }
    wire.push(b'\n');
    let mut sock=UnixStream::connect(SOCKET).or_else(|_|UnixStream::connect("/run/microrunner-kamaji-enroll-native.sock")).map_err(|_| UNAVAILABLE)?;
    let timeout=Some(Duration::from_secs(23));
    sock.set_read_timeout(timeout).map_err(|_| UNAVAILABLE)?;
    sock.set_write_timeout(timeout).map_err(|_| UNAVAILABLE)?;
    sock.write_all(&wire).map_err(|_| UNAVAILABLE)?;
    sock.shutdown(Shutdown::Write).map_err(|_| UNAVAILABLE)?;
    let mut response=Vec::new();
    let reply_limit=if matches!(&command, Command::Agreements{} | Command::AgreementSaveSet{..}) { AGREEMENTS_LIMIT } else { LIMIT };
    BufReader::new(sock.take(reply_limit)).read_until(b'\n', &mut response).map_err(|_| UNAVAILABLE)?;
    if response.len() as u64 >= reply_limit || !response.ends_with(b"\n") { return Err(UNAVAILABLE); }
    let reply:Status=serde_json::from_slice(&response).map_err(|_| UNAVAILABLE)?;
    if reply.worker_id.as_ref().is_some_and(|s| s.len()!=32 || !s.bytes().all(|b| b.is_ascii_digit() || matches!(b,b'a'..=b'f'))) {
        return Err(UNAVAILABLE);
    }
    if reply.agreements.as_ref().is_some_and(|v| v.rows.len()>48 || v.revision>9_007_199_254_740_991)
        || reply.agreements.is_some() != matches!(reply.state, Phase::AgreementsView)
        || (reply.agreements.is_some() && (!matches!(command, Command::Agreements{} | Command::AgreementSaveSet{..}) || !reply.relink || reply.worker_id.is_none())) {
        return Err(UNAVAILABLE);
    }
    Ok(reply)
}

#[tauri::command]
pub async fn kamaji_enrollment(window: tauri::WebviewWindow, command: Command) -> Result<Status, &'static str> {
    if window.label() != "main" { return Err(UNAVAILABLE); }
    tauri::async_runtime::spawn_blocking(move || exchange(command)).await.map_err(|_| UNAVAILABLE)?
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn broker_contract_rejects_extra_ui_fields_and_unknown_operations() {
        assert!(serde_json::from_str::<Command>(r#"{"action":"verify","code":"AAAAAAAAAAAAAAAAAAAAAAAAAA"}"#).is_ok());
        assert!(serde_json::from_str::<Command>(r#"{"action":"verify","code":"A","worker_id":"changed"}"#).is_err());
        assert!(serde_json::from_str::<Command>(r#"{"action":"set_session"}"#).is_err());
        assert!(serde_json::from_str::<Status>(r#"{"state":"checking","worker_id":null,"relink":true,"credential":"x"}"#).is_err());
    }
}
