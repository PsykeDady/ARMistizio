#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Tests for install.sh: options, paths, builds, and a real install / update /
# uninstall cycle in temporary directories (never /usr, never the real home).
# Structure adapted from AQTRunCat's tests (PsykeDady, Apache-2.0).

set -uo pipefail

# Without arguments: every group at once, each in its own directory.
if [[ $# -eq 0 ]]; then
    pids=(); result=0
    for group in options cycle running system; do bash "${BASH_SOURCE[0]}" "$group" & pids+=("$!"); done
    for pid in "${pids[@]}"; do wait "$pid" || result=1; done
    ((result == 0)) && echo "all groups passed"
    exit "$result"
fi
group=$1
case $group in options | cycle | running | system) ;; *) echo "unknown group $group" >&2; exit 2 ;; esac

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
work=$(mktemp -d "${TMPDIR:-/tmp}/armistizio-installer-test.XXXXXX")
started=() # exact PIDs this test started; only these are ever signalled here
cleanup_test() {
    local pid
    for pid in "${started[@]}"; do kill -KILL "$pid" 2> /dev/null; done
    wait 2> /dev/null
    chmod -R u+w -- "$work" 2> /dev/null
    rm -rf -- "$work"
}
trap cleanup_test EXIT

checks=0
failures=0
check() { # check DESCRIPTION COMMAND...
    local description=$1
    shift
    checks=$((checks + 1))
    "$@" || { failures=$((failures + 1)); printf 'FAIL: %s\n' "$description"; }
}
has() { check "$1" grep -qF -- "$2" <<< "$out"; }          # has DESCRIPTION TEXT
status() { check "$1 (exit $2, got $rc)" test "$rc" -eq "$2"; } # status DESCRIPTION CODE
alive() { kill -0 "$1" 2> /dev/null; }
gone() { ! alive "$1"; }

# A sudo that refuses and records every call.
mkdir "$work/fakebin"
printf '#!/bin/sh\necho "$@" >> "%s/sudo-calls"\nexit 1\n' "$work" > "$work/fakebin/sudo"
chmod +x "$work/fakebin/sudo"

# Awkward on purpose: spaces, quote, sed and regex characters.
home="$work/ho me's & | \\1"
source_dir="$work/sour ce"
mkdir -p "$home" "$source_dir"
cp -r "$repo"/{install.sh,README.md,LICENSE,src,fixes,recipes,tools,data} "$source_dir/"

in_env() {
    env -i PATH="$work/fakebin:$PATH" HOME="$home" LC_ALL=C.UTF-8 TMPDIR="$work" \
        ARMISTIZIO_MACHINE="${machine:-aarch64}" ARMISTIZIO_STOP_TIMEOUT=2 \
        ${extra[@]+"${extra[@]}"} "$@"
}
extra=()
run() { out=$(in_env "$source_dir/install.sh" "$@" 2>&1 < /dev/null); rc=$?; }
run_tty() { # run_tty ANSWER ARGS...: the same on a pseudo-terminal
    local answer=$1
    shift
    out=$(in_env python3 -c '
import os, pty, sys
sent = False
def read(fd):
    global sent
    data = os.read(fd, 4096)
    if b"[y/N]" in data and not sent:
        sent = True
        os.write(fd, sys.argv[1].encode() + b"\n")
    return data
sys.exit(os.waitstatus_to_exitcode(pty.spawn(sys.argv[2:], read, lambda fd: b"")))
' "$answer" "$source_dir/install.sh" "$@" 2>&1 < /dev/null)
    rc=$?
}

bin=$home/.local/bin/armistizio
app=$home/.local/share/armistizio/app
manifest=$home/.local/state/armistizio/install-manifest.txt
cache=$home/.cache/armistizio/install-build

if [[ $group == options ]]; then
# --- command line -----------------------------------------------------------
run --help; status "--help" 0; has "--help shows usage" "Usage:"
run --bogus; status "unknown option" 2; has "unknown option is named" 'unknown option "--bogus"'
run --local --prefix=/x; status "--local with --prefix" 2
run -U --no-build; status "-U with --no-build" 2
run -U --build-dir=/x; status "-U with --build-dir" 2
run --prefix=rel; status "relative prefix" 2
run --prefix=/; status "prefix /" 2
run --dry-run; has "default is system-wide" "system-wide, all users (prefix /usr/local, default)"
run --local --dry-run; status "dry run" 0
has "local command path" "= $home/.local/bin/armistizio"
check "dry run changes nothing" test -z "$(ls -A "$home")"
extra=(XDG_BIN_HOME="$work/x/bin" XDG_DATA_HOME=relative XDG_STATE_HOME="$work/x/state")
run --local --dry-run; extra=()
has "XDG_BIN_HOME is honoured" "= $work/x/bin/armistizio"
has "relative XDG values are ignored" "= $home/.local/share/armistizio/app"
has "XDG_STATE_HOME holds the manifest" "= $work/x/state/armistizio/install-manifest.txt"
machine=x86_64; run --local; machine=
status "x86-64 machine is refused" 1; has "the refusal is explained" "for ARM64 systems"
for pair in "ID=arch=arch" "ID=archarm=arch" "ID=ubuntu=debian" "ID=gentoo=unknown"; do
    printf '%s\n' "${pair%=*}" > "$work/os"; extra=(ARMISTIZIO_OS_RELEASE="$work/os")
    run --dry-run; has "family of ${pair%=*}" "(family: ${pair##*=})"
done
extra=()

# --- builds -------------------------------------------------------------------
run --local --no-build; status "--no-build without a build" 1; has "it says what to do" "there is no build to reuse"
mkdir -p "$cache"; echo precious > "$cache/mine.txt"
run --local; status "a foreign build directory is refused" 1
check "its content is kept" test -f "$cache/mine.txt"
rm "$cache/mine.txt"
mkdir "$work/nobin"; for t in bash env dirname uname sed head grep readlink cat rm mktemp python3; do ln -s "$(command -v $t)" "$work/nobin/$t"; done
out=$(env -i PATH="$work/nobin" HOME="$home" ARMISTIZIO_MACHINE=aarch64 bash "$source_dir/install.sh" --local 2>&1); rc=$?
status "missing compiler" 1; has "missing tools are named" "Missing build requirements: clang, lld"
cp "$source_dir/fixes/redirect.c" "$work/redirect.c"; echo 'broken' >> "$source_dir/fixes/redirect.c"
run --local; status "a build error" 1; has "the build error is shown" "build failed"
check "a failed build installs nothing" test ! -e "$bin"
run --local --no-build; status "a failed build cannot be reused" 1
cp "$work/redirect.c" "$source_dir/fixes/redirect.c"

fi

if [[ $group == cycle ]]; then
# --- local install -------------------------------------------------------------
data=$home/.local/share/armistizio
mkdir -p "$data/programs"; echo mine > "$data/programs/data.txt"
run --local; status "local install" 0
has "options are printed first" "ARMistizio installer"
has "PATH warning" "is not in your PATH"
check "the command runs" test "$(in_env "$bin" --version)" = "ARMistizio 0.6.1"
check "x86 library installed" test "$(od -An -tx1 -j18 -N2 "$app/fixes/libredirect.so" | tr -d ' ')" = 3e00
check "bwrap fix is executable" test -x "$app/fixes/bwrap"
in_env "$bin" doctor > /dev/null
check "running writes no files" test -z "$(find "$app" -name __pycache__)"
check "every recorded file exists" test -z "$(grep -v '^#' "$manifest" | while IFS= read -r f; do [[ -f $f ]] || echo "$f"; done)"
check "every program file is recorded" test "$(find "$app" -type f | wc -l)" -eq "$(grep -cF "$app/" "$manifest")"

# --- reuse and versions ---------------------------------------------------------
run --local --no-build; status "--no-build with a fresh build" 0; has "nothing compiled" "nothing is compiled"
echo '# changed' >> "$source_dir/src/armistizio/cli.py"
run --local --no-build; status "a stale build is refused" 1; has "stale is explained" "not up to date"
sed -i 's/^__version__ = .*/__version__ = "0.7.0"/' "$source_dir/src/armistizio/__init__.py"
run_tty y --local --no-build; status "previous version on request" 0
check "y installs the previous version" test "$(in_env "$bin" --version)" = "ARMistizio 0.6.1"
run --local --no-build; status "another version without a terminal" 0
check "without a terminal the sources are built" test "$(in_env "$bin" --version)" = "ARMistizio 0.7.0"

# --- update -----------------------------------------------------------------------
mkdir -p "$app/old"; echo old > "$app/old/gone.txt"; echo keep > "$work/outside.txt"
printf '%s\n' "$app/old/gone.txt" "$work/outside.txt" "$app/../../../../../outside.txt" >> "$manifest"
run --local; status "update" 0; has "update is detected" "Updating the existing installation"
check "obsolete file and directory removed" test ! -e "$app/old"
check "a manifest cannot reach outside" test -f "$work/outside.txt"

fi

if [[ $group == running ]]; then
run --local; status "install" 0
# --- running instances --------------------------------------------------------------
sleeper='import signal, sys, time
if len(sys.argv) > 1: signal.signal(signal.SIGTERM, signal.SIG_IGN)
open(sys.argv[0] + ".ready", "w").close()
time.sleep(300)'
start() { # start COMMAND...: run a stand-in for armistizio, wait until ready
    rm -f "$ready"; "$@" & last=$!; started+=("$last")
    for _ in $(seq 100); do [[ -e $ready ]] && break; sleep 0.05; done
    rm -f "$ready"
}
printf '#!/usr/bin/env python3\n%s\n' "$sleeper" > "$work/other"; chmod +x "$work/other"
ready=$work/other.ready; start "$work/other"; other=$last
printf '#!/usr/bin/env python3\n%s\n' "$sleeper" > "$bin"
ready=$bin.ready; start "$bin"; mine=$last
run --local --dry-run; has "a running instance is reported" "PID $mine, would be closed"
check "dry run closes nothing" alive "$mine"
run --local; status "update while running" 0; wait "$mine" 2> /dev/null
check "the running instance is closed" gone "$mine"
check "another installation is left alone" alive "$other"
printf '#!/usr/bin/env python3\n%s\n' "$sleeper" > "$bin"
start "$bin" stubborn; stubborn=$last
before=$(sha256sum < "$bin")
run --local; status "an instance that does not exit" 1; has "nothing is forced" "did not exit within 2 s"
check "it is never killed" alive "$stubborn"
check "nothing was replaced" test "$(sha256sum < "$bin")" = "$before"
kill -KILL "$stubborn"; wait "$stubborn" 2> /dev/null

fi

if [[ $group == cycle ]]; then
# --- uninstall ------------------------------------------------------------------------
run --local --dry-run -U; has "dry-run uninstall lists files" "Would remove:"; check "and keeps them" test -f "$bin"
cp "$manifest" "$work/manifest"; echo "not ours" > "$manifest"
run --local -U; status "a foreign manifest is refused" 1; check "nothing removed" test -f "$bin"
cp "$work/manifest" "$manifest"
run --local -U; status "uninstall" 0; has "kept data is reported" "$data"
check "command removed" test ! -e "$bin"
check "program directory removed" test ! -e "$app"
check "documentation removed" test ! -e "$home/.local/share/doc/armistizio"
check "manifest directory removed" test ! -e "$home/.local/state/armistizio"
check "user data kept" test "$(cat "$data/programs/data.txt")" = mine
run --local -U; status "uninstall twice" 1; has "nothing to uninstall" "no ARMistizio local installation found"
mkdir -p "$home/.local/bin"; echo x > "$bin"
run --local -U; status "no manifest, no guessing" 1; check "unknown file kept" test -f "$bin"

check "--local never uses sudo" test ! -e "$work/sudo-calls"
fi

if [[ $group == system ]]; then
# --- system-wide -------------------------------------------------------------------------
run --prefix="$work/pre fix"; status "writable prefix" 0
check "installed under the prefix" test "$(in_env "$work/pre fix/bin/armistizio" --version)" = "ARMistizio 0.6.1"
run --prefix="$work/pre fix" -U; status "uninstall the prefix" 0
check "prefix has no files left" test -z "$(find "$work/pre fix" -type f)"
check "a writable prefix needs no sudo" test ! -e "$work/sudo-calls"
mkdir "$work/locked"; chmod a-w "$work/locked"
if [[ -w $work/locked ]]; then
    echo "SKIP: sudo tests (this user can write to read-only directories)"
else
    run --prefix="$work/locked"; status "refused sudo" 1; has "the build is kept" "--no-build"
    check "refused sudo changes nothing" test -z "$(ls -A "$work/locked")"
    run_tty n --prefix="$work/locked" --no-build; status "retry declined" 1; has "retry is offered" "Retry installing the build?"
    check "only authentication was tried" test "$(sort -u "$work/sudo-calls")" = "-v"
fi
fi

check "no temporary directories left" test -z "$(find "$work" -maxdepth 1 -name 'armistizio-install.*')"

echo "$group: $checks checks, $failures failures"
((failures == 0))
