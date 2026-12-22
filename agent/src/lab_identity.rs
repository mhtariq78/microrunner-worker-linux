//! Offline lab identity only. Never stores bearer credentials or authorizes jobs.
use ring::{rand::{SecureRandom, SystemRandom}, signature::Ed25519KeyPair};
use std::{fs::{self, File, OpenOptions}, io::{self, Read, Write},
    os::unix::fs::{MetadataExt, OpenOptionsExt}, path::Path};
use zeroize::Zeroizing;

const NAME: &str = "offline-worker.pkcs8";
const MAX: usize = 192;

fn invalid() -> io::Error { io::Error::other("Invalid private offline worker identity") }

pub fn read(dir: &Path) -> io::Result<Ed25519KeyPair> {
    microrunner_status_wire::check_directory(dir)?;
    let f = OpenOptions::new().read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK | libc::O_CLOEXEC).open(dir.join(NAME))?;
    let st = f.metadata()?;
    if !st.is_file() || st.nlink() != 1 || st.uid() != unsafe { libc::geteuid() }
        || st.mode() & 0o7777 != 0o600 || st.len() == 0 || st.len() > MAX as u64 {
        return Err(invalid());
    }
    let mut bytes = Zeroizing::new(Vec::with_capacity(MAX + 1));
    f.take((MAX + 1) as u64).read_to_end(&mut bytes)?;
    if bytes.len() != st.len() as usize { return Err(invalid()); }
    Ed25519KeyPair::from_pkcs8(&bytes).map_err(|_| invalid())
}

pub fn create(dir: &Path) -> io::Result<Ed25519KeyPair> {
    microrunner_status_wire::check_directory(dir)?;
    let rng = SystemRandom::new();
    let doc = Ed25519KeyPair::generate_pkcs8(&rng).map_err(|_| invalid())?;
    let mut suffix = [0u8; 16];
    rng.fill(&mut suffix).map_err(|_| invalid())?;
    let suffix: String = suffix.iter().map(|b| format!("{b:02x}")).collect();
    let temp = dir.join(format!(".offline-worker.{suffix}.next"));
    let final_path = dir.join(NAME);
    let mut f = OpenOptions::new().write(true).create_new(true).mode(0o600)
        .custom_flags(libc::O_NOFOLLOW | libc::O_CLOEXEC).open(&temp)?;
    let result = (|| {
        f.write_all(doc.as_ref())?;
        f.sync_all()?;
        drop(f);
        let from = std::ffi::CString::new(std::os::unix::ffi::OsStrExt::as_bytes(temp.as_os_str()))?;
        let to = std::ffi::CString::new(std::os::unix::ffi::OsStrExt::as_bytes(final_path.as_os_str()))?;
        if unsafe { libc::renameat2(libc::AT_FDCWD, from.as_ptr(), libc::AT_FDCWD, to.as_ptr(), libc::RENAME_NOREPLACE) } != 0 {
            return Err(io::Error::last_os_error());
        }
        File::open(dir)?.sync_all()?;
        read(dir)
    })();
    if result.is_err() {
        let _ = fs::remove_file(&temp);
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use ring::signature::KeyPair;
    use std::os::unix::fs::{symlink, DirBuilderExt, PermissionsExt};
    struct TestDir(std::path::PathBuf);
    impl TestDir {
        fn new() -> Self {
            let mut bytes = [0u8; 16];
            SystemRandom::new().fill(&mut bytes).unwrap();
            let id: String = bytes.iter().map(|x| format!("{x:02x}")).collect();
            let path = std::env::temp_dir().canonicalize().unwrap().join(format!("mr-identity-test-{id}"));
            fs::DirBuilder::new().mode(0o700).create(&path).unwrap();
            Self(path)
        }
    }
    impl Drop for TestDir {
        fn drop(&mut self) {
            for name in [NAME, "alias", "target"] {
                let _ = fs::remove_file(self.0.join(name));
            }
            let _ = fs::remove_dir(&self.0);
        }
    }
    #[test]
    fn stable_and_create_never_replaces_existing_identity() {
        let dir = TestDir::new();
        let key = create(&dir.0).unwrap();
        assert_eq!(key.public_key().as_ref(), read(&dir.0).unwrap().public_key().as_ref());
        assert_eq!(create(&dir.0).unwrap_err().kind(), io::ErrorKind::AlreadyExists);
        assert_eq!(key.public_key().as_ref(), read(&dir.0).unwrap().public_key().as_ref());
        assert_eq!(fs::read_dir(&dir.0).unwrap().count(), 1);
    }
    #[test]
    fn rejects_symlinks_overpermissive_multiple_links_and_modified_identity() {
        let dir = TestDir::new();
        let path = dir.0.join(NAME);
        let target = dir.0.join("target");
        let _ = create(&dir.0).unwrap();
        fs::rename(&path, &target).unwrap();
        symlink(&target, &path).unwrap();
        assert!(read(&dir.0).is_err());
        assert!(create(&dir.0).is_err());
        fs::remove_file(&path).unwrap();
        fs::rename(&target, &path).unwrap();
        fs::set_permissions(&path, fs::Permissions::from_mode(0o644)).unwrap();
        assert!(read(&dir.0).is_err());
        fs::set_permissions(&path, fs::Permissions::from_mode(0o600)).unwrap();
        let alias = dir.0.join("alias");
        fs::hard_link(&path, &alias).unwrap();
        assert!(read(&dir.0).is_err());
        fs::remove_file(alias).unwrap();
        fs::write(&path, b"not a private key").unwrap();
        assert!(read(&dir.0).is_err());
    }
}
