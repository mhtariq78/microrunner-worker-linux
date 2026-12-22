//! Optional Linux one-window viewer. A Debian text console needs no browser.
use std::{env, fs, io, net::{SocketAddr, TcpStream}, os::unix::{fs::{DirBuilderExt, MetadataExt}, process::CommandExt}, path::Path, process::Command, time::Duration};

const SYSTEM_BROWSER: &str = "/usr/bin/chromium";
const BUNDLED_BROWSER: &str = "/opt/microrunner/browser/chromium";

fn trusted_browser(path: &Path) -> bool {
    if !path.is_absolute() { return false; }
    let Ok(executable) = fs::symlink_metadata(path) else { return false; };
    if !executable.is_file() || executable.uid() != 0 || executable.mode() & 0o6022 != 0
        || executable.mode() & 0o111 == 0 || executable.nlink() != 1 {
        return false;
    }
    path.ancestors().skip(1).all(|dir| fs::symlink_metadata(dir).is_ok_and(|m|
        m.is_dir() && m.uid() == 0 && m.mode() & 0o022 == 0))
}

fn select_browser() -> Option<&'static Path> {
    [SYSTEM_BROWSER, BUNDLED_BROWSER].into_iter().map(Path::new).find(|path| trusted_browser(path))
}

fn effective_uid() -> io::Result<u32> {
    fs::read_to_string("/proc/self/status")?.lines().find_map(|line| {
        line.strip_prefix("Uid:")?.split_whitespace().nth(1)?.parse().ok()
    }).ok_or_else(|| io::Error::other("Could not verify Linux viewer identity"))
}

fn private_dir(path: &Path, uid: u32) -> io::Result<()> {
    let meta = fs::symlink_metadata(path)?;
    if !meta.is_dir() || meta.uid() != uid || meta.mode() & 0o077 != 0 {
        return Err(io::Error::other("Viewer profile requires a private user-owned directory"));
    }
    Ok(())
}

pub fn open() -> io::Result<()> {
    let address = crate::rest::ADDRESS;
    let url = format!("http://{address}/");
    let has_display = ["DISPLAY","WAYLAND_DISPLAY"].iter().any(|key|
        env::var_os(key).is_some_and(|value| !value.is_empty()));
    let browser = has_display.then(select_browser).flatten();
    let Some(browser) = browser else {
        println!("Local console: {url}");
        println!("Headless recovery: start serve-ui as a normal user, or forward the running console over an authorized SSH session.");
        println!("Example: ssh -N -L 127.0.0.1:18798:127.0.0.1:18798 admin@debian-worker");
        return Ok(());
    };
    let uid = effective_uid()?;
    if uid == 0 { return Err(io::Error::other("Open the viewer as a standard Linux user")); }
    let addr: SocketAddr = address.parse().map_err(io::Error::other)?;
    TcpStream::connect_timeout(&addr, Duration::from_secs(1)).map_err(|_| {
        io::Error::other("The local console is not listening. Check microrunner-linux-rest.service from the text console.")
    })?;
    let runtime = env::var_os("XDG_RUNTIME_DIR").ok_or_else(|| io::Error::other("No graphical user runtime directory"))?;
    let runtime = Path::new(&runtime);
    if !runtime.is_absolute() { return Err(io::Error::other("Invalid graphical user runtime directory")); }
    private_dir(runtime, uid)?;
    let profile = runtime.join("microrunner-local-viewer");
    match fs::DirBuilder::new().mode(0o700).create(&profile) {
        Ok(()) => (),
        Err(err) if err.kind() == io::ErrorKind::AlreadyExists => (),
        Err(err) => return Err(err),
    }
    private_dir(&profile, uid)?;
    let mut profile_arg = std::ffi::OsString::from("--user-data-dir=");
    profile_arg.push(profile);
    Err(Command::new(browser).arg(profile_arg)
        .args(["--disable-gpu","--disable-background-networking","--no-first-run","--no-default-browser-check"])
        .arg(format!("--app={url}")).exec())
}

#[derive(Debug, PartialEq, Eq)]
enum ViewerCheck {
    Ready,
    NoDisplay,
    NoBrowser,
    NotOperator,
    ConsoleUnavailable,
    PrivateRuntimeRequired,
    PrivateProfileRequired,
}

impl ViewerCheck {
    fn message(&self) -> &'static str {
        match self {
            Self::Ready => "Graphical launch prerequisites detected. Display input and browser startup are not tested by this check.",
            Self::NoDisplay => "No graphical session detected. The text console is available without a desktop.",
            Self::NoBrowser => "No trusted Chromium viewer found. No browser was installed.",
            Self::NotOperator => "Use a standard local Linux account to open the viewer.",
            Self::ConsoleUnavailable => "No listener accepted the local console connection. Check the console service.",
            Self::PrivateRuntimeRequired => "The graphical session needs a private, user-owned runtime directory.",
            Self::PrivateProfileRequired => "An existing viewer profile is not a private, user-owned directory.",
        }
    }
}

fn assess(has_display: bool, has_browser: bool, operator: bool, listener: bool, private_runtime: bool,
          private_profile: bool) -> ViewerCheck {
    if !has_display { ViewerCheck::NoDisplay }
    else if !has_browser { ViewerCheck::NoBrowser }
    else if !operator { ViewerCheck::NotOperator }
    else if !listener { ViewerCheck::ConsoleUnavailable }
    else if !private_runtime { ViewerCheck::PrivateRuntimeRequired }
    else if !private_profile { ViewerCheck::PrivateProfileRequired }
    else { ViewerCheck::Ready }
}

/// Suggest a local or existing SSH path without starting a process, listening,
/// making a profile or declaring Runtime readiness.
pub fn check() {
    let has_display = ["DISPLAY", "WAYLAND_DISPLAY"].iter().any(|key|
        env::var_os(key).is_some_and(|value| !value.is_empty()));
    let uid = effective_uid().ok().filter(|&number| number != 0);
    let runtime = env::var_os("XDG_RUNTIME_DIR").map(std::path::PathBuf::from);
    let trusted_runtime = runtime.as_ref().zip(uid).filter(|(path,id)|
        path.is_absolute() && private_dir(path,*id).is_ok());
    let trusted_profile = trusted_runtime.is_some_and(|(runtime,id)| {
        let profile=runtime.join("microrunner-local-viewer");
        match fs::symlink_metadata(&profile) {
            Ok(_) => private_dir(&profile,id).is_ok(),
            Err(e) => e.kind() == io::ErrorKind::NotFound,
        }
    });
    let listening = crate::rest::ADDRESS.parse::<SocketAddr>().ok().is_some_and(|address|
        TcpStream::connect_timeout(&address,Duration::from_millis(350)).is_ok());
    let state = assess(has_display, select_browser().is_some(), uid.is_some(), listening,
        trusted_runtime.is_some(), trusted_profile);
    println!("{}",state.message());
    println!("Local console: http://{}/", crate::rest::ADDRESS);
    println!("Text console: microrunner --page diagnostics");
    println!("Existing authorized SSH: ssh -N -L 127.0.0.1:18798:127.0.0.1:18798 admin@debian-worker");
    println!("No changes were made; Runtime qualification was not checked.");
}

#[cfg(test)]
mod check_tests {
    use super::{assess, ViewerCheck::*};
    #[test]
    fn diagnoses_missing_prerequisites_in_order() {
        assert_eq!(assess(false,true,true,true,true,true),NoDisplay);
        assert_eq!(assess(true,false,true,true,true,true),NoBrowser);
        assert_eq!(assess(true,true,false,true,true,true),NotOperator);
        assert_eq!(assess(true,true,true,false,true,true),ConsoleUnavailable);
        assert_eq!(assess(true,true,true,true,false,false),PrivateRuntimeRequired);
        assert_eq!(assess(true,true,true,true,true,false),PrivateProfileRequired);
        assert_eq!(assess(true,true,true,true,true,true),Ready);
    }
}
