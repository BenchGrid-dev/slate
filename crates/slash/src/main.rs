//! slash: the Slate shell.
//!
//! Interactive tty → agent mode. Anything else (`-c`, a script argument, piped
//! stdin) → exec the user's POSIX shell, so `$SHELL -c` from editors and tools
//! keeps working when slash is the login shell.
//!
//! `slash --run LINE` starts with LINE as if it had been typed, then goes on as
//! always: the desktop prompt opens a terminal this way for a line that starts
//! with `!`, so the command's output stands in a window where the work can go on.

mod app;
mod backend;
mod config;
mod daemon;
mod render;
mod router;
mod screen;
mod session;
mod shell;
mod system;

use std::io::IsTerminal;
use std::os::unix::process::CommandExt;
use std::process::{Command, ExitCode};

fn main() -> ExitCode {
    let mut args: Vec<String> = std::env::args().collect();
    let first = take_first_line(&mut args);
    let cfg = match config::Config::load() {
        Ok(c) => c,
        Err(e) => {
            eprintln!("slash: {e:#}");
            config::Config::default()
        }
    };

    if args.iter().any(|a| a == "--serve") {
        return match app::App::new(cfg).and_then(|mut a| a.serve()) {
            Ok(code) => ExitCode::from(code.clamp(0, 255) as u8),
            Err(e) => {
                eprintln!("slash: {e:#}");
                ExitCode::from(1)
            }
        };
    }
    if wants_fallback(&args) {
        let mut cmd = Command::new(cfg.shell());
        if args.first().map(|a| a.starts_with('-')).unwrap_or(false) {
            cmd.arg("-l");
        }
        cmd.args(&args[1..]);
        let err = cmd.exec();
        eprintln!("slash: could not exec {}: {err}", cfg.shell());
        return ExitCode::from(127);
    }

    // Ctrl-C must stop the agent (the child gets the default SIGINT and dies), not slash:
    // a no-op handler here is reset to default across exec, so children still die,
    // while slash survives to end the task and show the prompt again.
    install_sigint_noop();
    match app::App::new(cfg).and_then(|mut a| a.run(first)) {
        Ok(code) => ExitCode::from(code.clamp(0, 255) as u8),
        Err(e) => {
            eprintln!("slash: {e:#}");
            ExitCode::from(1)
        }
    }
}

/// `--run LINE`, taken out of the arguments: what is left is judged as before (a
/// line is not a script to hand to the shell).
fn take_first_line(args: &mut Vec<String>) -> Option<String> {
    let at = args.iter().skip(1).position(|a| a == "--run")? + 1;
    args.remove(at);
    (at < args.len()).then(|| args.remove(at))
}

fn wants_fallback(args: &[String]) -> bool {
    let rest = &args[1..];
    if rest.iter().any(|a| a == "--version" || a == "-V") {
        println!("slash {}", slate_proto::VERSION);
        std::process::exit(0);
    }
    if rest
        .iter()
        .any(|a| a == "-c" || a == "-s" || !a.starts_with('-'))
    {
        return true;
    }
    !(std::io::stdin().is_terminal() && std::io::stdout().is_terminal())
}

fn install_sigint_noop() {
    extern "C" fn noop(_: libc::c_int) {}
    unsafe {
        let mut sa: libc::sigaction = std::mem::zeroed();
        sa.sa_sigaction = noop as *const () as usize;
        sa.sa_flags = libc::SA_RESTART;
        libc::sigemptyset(&mut sa.sa_mask);
        libc::sigaction(libc::SIGINT, &sa, std::ptr::null_mut());
    }
}

#[cfg(test)]
mod tests {
    use super::take_first_line;

    fn args(list: &[&str]) -> Vec<String> {
        list.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn a_first_line_is_taken_out_of_the_arguments() {
        let mut a = args(&["slash", "--run", "!ls -la"]);
        assert_eq!(take_first_line(&mut a).as_deref(), Some("!ls -la"));
        assert_eq!(a, args(&["slash"]));

        // What is left is judged as before: a login shell, a script for the shell.
        let mut a = args(&["-slash", "--run", "!make", "-c", "true"]);
        assert_eq!(take_first_line(&mut a).as_deref(), Some("!make"));
        assert_eq!(a, args(&["-slash", "-c", "true"]));

        let mut a = args(&["slash", "-l"]);
        assert_eq!(take_first_line(&mut a), None);
        assert_eq!(a, args(&["slash", "-l"]));

        // Without a line it is nothing, and not an argument for the shell either.
        let mut a = args(&["slash", "--run"]);
        assert_eq!(take_first_line(&mut a), None);
        assert_eq!(a, args(&["slash"]));
    }
}
