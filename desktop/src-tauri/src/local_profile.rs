use crate::portable_profile::PortableSettings;
use serde::Deserialize;
use serde_json::{json, Value};
use std::{
    fs::{self, DirBuilder, File, OpenOptions},
    io::{ErrorKind, Read, Write},
    os::unix::fs::{DirBuilderExt, OpenOptionsExt, PermissionsExt},
    path::Path,
    sync::{atomic::{AtomicU64, Ordering}, Mutex},
    time::UNIX_EPOCH,
};

static SERIAL: AtomicU64 = AtomicU64::new(0);
static WRITES: Mutex<()> = Mutex::new(());
const NAME: &str = "worker-profile-v1.json";

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case", deny_unknown_fields)]
pub enum Command {
    Snapshot {},
    Update { doc: PortableSettings },
    Save { doc: Option<PortableSettings> },
}

fn current(path: &Path) -> Result<(PortableSettings, Option<u64>), String> {
    let m = match fs::symlink_metadata(path) {
        Ok(m) => m,
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok((PortableSettings::default(), None)),
        Err(_) => return Err("Could not read the Worker profile.".into()),
    };
    if !m.file_type().is_file() || m.permissions().mode() & 0o077 != 0 {
        return Err("The Worker profile must be a private regular file.".into());
    }
    let mut bytes = Vec::new();
    File::open(path).and_then(|f| f.take(6001).read_to_end(&mut bytes))
        .map_err(|_| "Could not read the Worker profile.")?;
    let saved=m.modified().ok().and_then(|t| t.duration_since(UNIX_EPOCH).ok()).map(|n| n.as_secs());
    Ok((PortableSettings::decode(&bytes)?, saved))
}

fn write(dir: &Path, path: &Path, doc: &PortableSettings) -> Result<(), String> {
    let bytes=doc.encode()?;
    if let Err(e)=DirBuilder::new().mode(0o700).create(dir) {
        if e.kind() != ErrorKind::AlreadyExists { return Err("Could not create private Worker settings directory.".into()); }
    }
    let meta=fs::symlink_metadata(dir).map_err(|_| "Could not inspect Worker settings directory.")?;
    if !meta.is_dir() || meta.permissions().mode() & 0o077 != 0 {
        return Err("Worker settings require a private directory.".into());
    }
    let tmp=dir.join(format!(".worker-profile-{}-{}.tmp",std::process::id(),SERIAL.fetch_add(1,Ordering::Relaxed)));
    let mut f=OpenOptions::new().mode(0o600).write(true).create_new(true).open(&tmp)
        .map_err(|_|"Could not stage Worker settings.")?;
    let out=(|| -> std::io::Result<()> {
        f.write_all(&bytes)?;
        f.sync_all()?;
        fs::rename(&tmp,path)?;
        File::open(dir)?.sync_all()?;
        Ok(())
    })();
    if out.is_err() {
        let _=fs::remove_file(&tmp);
        return Err("Could not save Worker settings.".into());
    }
    Ok(())
}

pub fn run(dir: &Path, command: Command) -> Result<Value,String> {
    let _lock=WRITES.lock().map_err(|_|"Worker settings are busy.")?;
    let path=dir.join(NAME);
    // The same fixed directory is used for reads and writes; never accept a path from UI.
    match fs::symlink_metadata(dir) {
        Ok(m) if !m.is_dir() || m.permissions().mode() & 0o077 != 0 =>
            return Err("Worker settings require a private directory.".into()),
        Ok(_) => (),
        Err(e) if e.kind()==ErrorKind::NotFound => (),
        Err(_) => return Err("Could not inspect Worker settings directory.".into()),
    }
    let (held, last)=current(&path)?;
    let save=match command {
        Command::Snapshot {} => None,
        Command::Update {doc} => Some(doc),
        Command::Save {doc} => Some(doc.unwrap_or(held.clone())),
    };
    let (doc,last_saved)=if let Some(doc)=save {
        write(dir,&path,&doc)?;
        current(&path)?
    } else { (held,last) };
    Ok(json!({"doc":doc,"path":null,"autosave":false,"last_saved":last_saved,
        "warning":null,"service_paths":{}}))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn updates_survive_restart_in_private_store() {
        let d=std::env::temp_dir().join(format!("mr-settings-{}-{}",std::process::id(),SERIAL.fetch_add(1,Ordering::Relaxed)));
        let before=run(&d,Command::Snapshot{}).unwrap();
        assert_eq!(before["doc"]["version"],1);
        let mut doc=PortableSettings::default();
        doc.profile.worker_name="Debian test".into();
        run(&d,Command::Update{doc}).unwrap();
        let after=run(&d,Command::Snapshot{}).unwrap();
        assert_eq!(after["doc"]["profile"]["worker_name"],"Debian test");
        assert!(after["last_saved"].is_number());
        assert_eq!(fs::metadata(d.join(NAME)).unwrap().permissions().mode()&0o777,0o600);
        fs::remove_file(d.join(NAME)).unwrap();
        fs::remove_dir(d).unwrap();
    }

    #[test]
    fn rejects_secrets_and_supplied_paths() {
        for v in [
            br#"{"action":"snapshot","path":"/etc/shadow"}"#.as_slice(),
            br#"{"action":"update","doc":{"version":1,"profile":{"tunnel_token":"no"},"tunnels":[]}}"#.as_slice(),
        ] { assert!(serde_json::from_slice::<Command>(v).is_err()); }
    }
}
