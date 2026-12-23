mod viewer;
mod rest;
mod https;
mod operator_window;
use microrunner_linux::{sense,worker_snapshot,runtime_snapshot};

use std::io::{self, BufRead, IsTerminal, Write};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Page { Overview, Runtimes, Connection, Agreements, Jobs, Diagnostics }

impl Page {
    fn parse(input: &str) -> Option<Self> {
        match input.trim().to_ascii_lowercase().as_str() {
            "1" | "overview" => Some(Self::Overview),
            "2" | "runtimes" => Some(Self::Runtimes),
            "3" | "connection" => Some(Self::Connection),
            "4" | "agreements" => Some(Self::Agreements),
            "5" | "jobs" => Some(Self::Jobs),
            "6" | "diagnostics" => Some(Self::Diagnostics),
            _ => None,
        }
    }
}

fn show<W: Write>(out: &mut W, page: Page, host: &sense::Host) -> io::Result<()> {
    writeln!(out, "MicroRunner-Linux | Worker console")?;
    writeln!(out, "1 Overview  2 Runtimes  3 Connection  4 Agreements  5 Jobs  6 Diagnostics")?;
    let yes_no = |b| if b { "detected" } else { "not detected" };
    match page {
        Page::Overview => {
            writeln!(out, "\nOVERVIEW\n  OS: {}\n  Host: {} / {}", host.distro, host.environment, host.arch)?;
            writeln!(out, "  Mode: local console build (no jobs accepted)")?;
            writeln!(out, "  Kamaji: not connected by this build")
        }
        Page::Runtimes => {
            writeln!(out, "\nRUNTIMES\n  Linux Podman: {} at standard local paths", yes_no(host.podman_detected))?;
            writeln!(out, "  cgroup v2: {}\n  Podman qualification: not run", yes_no(host.cgroup_v2))?;
            let tiny = microrunner_linux::virtualization_preflight::collect(host);
            writeln!(out, "  Tiny Linux VM: {} (dedicated host or VM only)", tiny.state())?;
            for (label, passed) in tiny.checks {
                writeln!(out, "    {}: {label}", if passed { "Pass" } else { "Not verified" })?;
            }
            writeln!(out, "  Guest boot and isolation are not qualified. Docker Labs: deferred.")?;
            writeln!(out, "  No runtime or service readiness is advertised.")
        }
        Page::Connection => writeln!(out, "\nCONNECTION\n  Kamaji connection and enrollment are not wired in this console build.\n  No saved identity or lease was loaded."),
        Page::Agreements => writeln!(out, "\nAGREEMENTS\n  Unavailable until Kamaji and service qualification are connected.\n  No agreement changed."),
        Page::Jobs => writeln!(out, "\nJOBS & HISTORY\n  The job engine and its history are not connected.\n  No jobs have been accepted by this build."),
        Page::Diagnostics => {
            writeln!(out, "\nDIAGNOSTICS\n  OS: {}\n  Environment: {}", host.distro, host.environment)?;
            writeln!(out, "  CPU: {}; available threads: {}", host.arch,
                host.threads.map(|n| n.to_string()).unwrap_or_else(|| "not reported".into()))?;
            writeln!(out, "  RAM: {}", host.memory_mib.map(|(a,t)| format!("{a} MiB available / {t} MiB total"))
                .unwrap_or_else(|| "not reported".into()))?;
            writeln!(out, "  cgroup v2: {}\n  /dev/kvm: {}\n  Podman binary: {}",
                yes_no(host.cgroup_v2), yes_no(host.kvm_device_present), yes_no(host.podman_detected))
        }
    }
}

fn run<R: BufRead, W: Write>(mut input: R, mut output: W, clear: bool) -> io::Result<()> {
    let mut page = Page::Overview;
    loop {
        if clear { write!(output, "\x1b[2J\x1b[H")?; }
        show(&mut output, page, &sense::collect())?;
        write!(output, "\nSelect 1-6, Enter to refresh, or q to exit: ")?;
        output.flush()?;
        let mut line = String::new();
        if input.read_line(&mut line)? == 0 || line.trim().eq_ignore_ascii_case("q") { return Ok(()); }
        if let Some(next) = Page::parse(&line) { page = next; }
    }
}

fn main() -> io::Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let out = io::stdout();
    match args.as_slice() {
        [] => run(io::stdin().lock(), out.lock(), out.is_terminal()),
        [flag, page] if flag == "--page" => {
            let page = Page::parse(page).ok_or_else(|| io::Error::new(io::ErrorKind::InvalidInput, "Unknown page"))?;
            show(&mut out.lock(), page, &sense::collect())
        }
        [flag, kind] if flag == "--snapshot-json" => {
            let host=sense::collect();
            match kind.as_str() {
                "worker"=>println!("{}",worker_snapshot(&host)), "runtime"=>println!("{}",runtime_snapshot(&host)),
                _=>return Err(io::Error::new(io::ErrorKind::InvalidInput,"Expected worker or runtime")),
            }
            Ok(())
        }
        [flag, args @ ..] if flag == "serve-https" => https::serve(args),
        [flag] if flag == "serve-ui" => rest::serve(None),
        [flag,option,path] if flag == "serve-ui" && option == "--lab-status" => rest::serve(Some(std::path::PathBuf::from(path))),
        [flag,option,path,owner,group] if flag=="serve-ui" && option=="--lab-projected-status" => {
            let parse_id=|s: &str| s.parse::<u32>().map_err(|_|io::Error::other("Expected approved numeric writer and group IDs"));
            rest::serve_projection(microrunner_status_wire::projection::Projection::new(path.into(),parse_id(owner)?,parse_id(group)?)?)
        },
        [flag] if flag == "--virtualization-preflight" => { println!("{}",microrunner_linux::virtualization_preflight::collect(&sense::collect()).json()); Ok(()) },
        [flag] if flag == "shell" => operator_window::open(),
        [flag, args @ ..] if flag == "access" => operator_window::access(args),
        [flag] if flag == "url" => { operator_window::print_url(false); Ok(()) },
        [flag,quiet] if flag == "url" && quiet == "--quiet" => { operator_window::print_url(true); Ok(()) },
        [flag] if flag == "ui" => viewer::open(),
        [flag] if flag == "ui-check" => { viewer::check(); Ok(()) },
        [flag] if flag == "--version" => {
            println!("MicroRunner-Linux {}", env!("CARGO_PKG_VERSION"));
            Ok(())
        }
        _ => Err(io::Error::new(io::ErrorKind::InvalidInput, "Use shell, url, access, ui, ui-check, serve-ui, serve-https, --page PAGE, --version, or no arguments")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn navigation_shows_honest_empty_states() {
        let mut out = Vec::new();
        run(&b"2\n3\n4\n5\n6\nq\n"[..], &mut out, false).unwrap();
        let out = String::from_utf8(out).unwrap();
        for expected in ["OVERVIEW", "Podman qualification: not run", "CONNECTION",
            "AGREEMENTS", "JOBS & HISTORY", "DIAGNOSTICS", "No agreement changed."] {
            assert!(out.contains(expected), "{expected}");
        }
        assert!(!out.contains("\x1b"));
    }
    #[test]
    fn blank_input_exits_without_a_spin() {
        let mut out = Vec::new();
        run(&b""[..], &mut out, false).unwrap();
        assert_eq!(String::from_utf8(out).unwrap().matches("OVERVIEW").count(), 1);
    }
}
