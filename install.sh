#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# ARMistizio installer: build from this source tree and install system-wide or
# for the current user only. Run "./install.sh --help" for the full usage.
#
# Adapted from the installer of AQTRunCat (PsykeDady, Apache-2.0).
#
# What gets installed is decided by tools/build.py; this script only maps the
# built bin/ and share/ trees to their destinations and records a manifest.

set -Eeuo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
readonly SCRIPT_DIR
readonly MANIFEST_HEADER="# ARMistizio install manifest"

usage() {
    cat <<'EOF'
ARMistizio installer - run x86-64 Linux programs on ARM64

Usage:
  ./install.sh [--local] [--no-build]
  ./install.sh [--local] -U | --uninstall
  ./install.sh -h | --help

Installation (default):
  Builds ARMistizio from this source tree and installs it. Run it as your
  normal user: sudo is used only for copying files into a system directory
  that you cannot write to, never for building. sudo is checked after the
  build: if it refuses (wrong or expired password), on a terminal you are
  asked whether to retry ("Retry installing the build? [y/N]"; fix an expired
  password with passwd in another terminal first); N, or no terminal, stops
  with nothing changed and the build kept.

  Every installation builds from scratch in
  ${XDG_CACHE_HOME:-~/.cache}/armistizio/install-build (emptied first, kept
  afterwards). To install again without compiling:
  --no-build              reuse that build as it is. It must exist, come from
                          this source tree and be up to date with the sources;
                          otherwise nothing is installed and you are told to
                          run without --no-build.
                          If that build is another ARMistizio version than
                          these sources, you are asked "Install the previous
                          version X (y) or build the new version Y (N)?
                          [y/N]": y installs the previous build as it is, N
                          (default, also without a terminal) builds the
                          sources.

  System-wide (default)  prefix /usr/local, change with --prefix=DIR:
                           DIR/bin/armistizio
                           DIR/share/armistizio/app/ (program and x86 fixes)
                           DIR/share/doc/armistizio/ (README, license)
                           DIR/share/applications/armistizio.desktop
                           DIR/share/icons/hicolor/scalable/apps/armistizio.svg
                           DIR/share/armistizio/app/install-manifest.txt
  --local                for the current user only, no root and no sudo:
                           ${XDG_BIN_HOME:-~/.local/bin}/armistizio
                           ${XDG_DATA_HOME:-~/.local/share}/armistizio/app, doc/armistizio,
                           applications, icons (as above)
                           ${XDG_STATE_HOME:-~/.local/state}/armistizio/install-manifest.txt
                         Your shell files are never edited; if the bin directory
                         is not in PATH you get a warning.

  Installing again over an existing installation updates it in place; files
  that are no longer part of ARMistizio are removed, user data is kept.

Running ARMistizio:
  Before files are replaced (install, update) or removed (uninstall), a running
  ARMistizio of this installation is closed: only Python processes of your
  user started from exactly this installation's bin/armistizio get SIGTERM.
  Nothing is matched by name and nothing else is ever signalled (not the x86
  programs you are using, not an ARMistizio started from another location).
  The installer waits up to 10 seconds; if it has not exited by then, the
  installer stops with an error and changes nothing, and never kills it
  forcibly. Everything that can fail first (build, checks, sudo) happens
  before closing it. ARMistizio is not restarted afterwards.
  With "sudo" for a system-wide prefix, instances of other users are reported
  but not stopped.

Uninstallation:
  -U, --uninstall         remove the system-wide installation (prefix /usr/local
                          or --prefix=DIR)
  --local -U              remove the --local installation of the current user
  Only the files listed in the install manifest are removed. Never removed:
  the x86 programs, libraries and data in ~/.local/share/armistizio. Without a
  manifest nothing is removed (no guessing).

Other options:
  --prefix=DIR            system-wide prefix (default /usr/local); not with --local
  --dry-run               show what would be done, change nothing (every run
                          first prints its effective options)
  --build-dir=DIR         build in DIR, or with --no-build reuse the build in
                          DIR, instead of the default one (development, tests)
  -h, --help              show this help

Requirements: an ARM64 system. To build: clang, lld, Python >= 3.11. To run:
box64, pacman, fakeroot, gnupg, libarchive, squashfs-tools (AppImage), PySide6
and Kirigami (window) and the Arch Linux signing keys,
checked at the end ("armistizio doctor"); a missing one does not stop the
installation. The installer prints the exact package command when something is
missing; it never installs packages itself, and
ARMistizio does the same when a feature needs one. Tested on Arch Linux ARM only.

Examples:
  ./install.sh                     system-wide
  ./install.sh --local             only for me, no root
  ./install.sh --local -U          remove my --local installation
  sudo ./install.sh --uninstall    remove the system-wide installation

Exit status: 0 success, 1 failure, 2 invalid command line.
EOF
}

say() { printf '%s\n' "$*"; }
warn() { printf 'install.sh: warning: %s\n' "$*" >&2; }
die() {
    printf 'install.sh: error: %s\n' "$*" >&2
    exit 1
}
usage_error() {
    printf 'install.sh: %s\nRun "./install.sh --help" for usage.\n' "$*" >&2
    exit 2
}

# --- command line ---------------------------------------------------------

action=install
scope=system
prefix=/usr/local
prefix_given=0
build_dir=""
no_build=0
dry_run=0

for arg in "$@"; do
    case $arg in
        -h | --help) usage; exit 0 ;;
        --local) scope=local ;;
        -U | --uninstall) action=uninstall ;;
        --prefix=*) prefix=${arg#--prefix=}; prefix_given=1 ;;
        --build-dir=*)
            build_dir=${arg#--build-dir=}
            [[ $build_dir == /* ]] || usage_error "--build-dir must be an absolute path"
            ;;
        --no-build) no_build=1 ;;
        --dry-run) dry_run=1 ;;
        *) usage_error "unknown option \"$arg\"" ;;
    esac
done

if [[ $action == uninstall && -n $build_dir ]]; then
    usage_error "--build-dir only applies to installation"
fi
if [[ $action == uninstall && $no_build == 1 ]]; then
    usage_error "--no-build only applies to installation"
fi
if [[ $scope == local && $prefix_given == 1 ]]; then
    usage_error "--prefix is for system-wide installation; --local uses the XDG directories"
fi

# --- distribution ---------------------------------------------------------

os_release=${ARMISTIZIO_OS_RELEASE:-/etc/os-release}
machine=${ARMISTIZIO_MACHINE:-$(uname -m)} # overridable for tests
os_id=""
os_like=""
os_name="unknown Linux"

read_os_release() {
    [[ -r $os_release ]] || return 0
    local key value
    while IFS='=' read -r key value; do
        value=${value%\"}; value=${value#\"}; value=${value%\'}; value=${value#\'}
        case $key in
            ID) os_id=$value ;;
            ID_LIKE) os_like=$value ;;
            PRETTY_NAME) os_name=$value ;;
        esac
    done < "$os_release"
}

# arch | fedora | debian | unknown, from ID first, then ID_LIKE.
distro_family() {
    local token
    # shellcheck disable=SC2086 # ID_LIKE is a space-separated list
    for token in $os_id $os_like; do
        case $token in
            arch | archarm) echo arch; return ;;
            fedora | rhel | centos) echo fedora; return ;;
            debian | ubuntu) echo debian; return ;;
        esac
    done
    echo unknown
}

read_os_release
family=$(distro_family)

deps_command() {
    case $family in
        arch) echo "sudo pacman -S --needed clang lld python" ;;
        fedora) echo "sudo dnf install clang lld python3" ;;
        debian) echo "sudo apt install clang lld python3" ;;
        *) echo "install clang, lld and Python >= 3.11 with your package manager" ;;
    esac
}

# --- paths ----------------------------------------------------------------

# XDG base directory variables must be absolute; others are ignored (spec).
xdg_dir() {
    local value=$1 fallback=$2
    if [[ $value == /* ]]; then printf '%s\n' "$value"; else printf '%s\n' "$fallback"; fi
}

clean_path() { # strip trailing slashes, keep "/"
    local p=$1
    while [[ $p == */ && $p != / ]]; do p=${p%/}; done
    printf '%s\n' "$p"
}

under_sudo() { [[ $EUID -eq 0 && -n ${SUDO_USER:-} && ${SUDO_USER} != root ]]; }

if [[ $scope == local ]] && under_sudo; then
    usage_error "--local installs for the current user; run it without sudo"
fi
if [[ $scope == local ]]; then
    [[ ${HOME:-} == /* ]] || die "HOME is not set to an absolute path; cannot install with --local"
    bindir=$(clean_path "$(xdg_dir "${XDG_BIN_HOME:-}" "$HOME/.local/bin")")
    datadir=$(clean_path "$(xdg_dir "${XDG_DATA_HOME:-}" "$HOME/.local/share")")
    manifest=$(clean_path "$(xdg_dir "${XDG_STATE_HOME:-}" "$HOME/.local/state")")/armistizio/install-manifest.txt
else
    prefix=$(clean_path "$prefix")
    [[ $prefix == /* ]] || usage_error "--prefix must be an absolute path"
    [[ $prefix != / ]] || usage_error "--prefix=/ is not allowed; use /usr/local (default) or /usr"
    [[ $prefix != *$'\n'* ]] || usage_error "--prefix must not contain a newline"
    bindir=$prefix/bin
    datadir=$prefix/share
    manifest=$datadir/armistizio/app/install-manifest.txt
fi
readonly bindir datadir manifest
installed_bin=$bindir/armistizio
# Program files only: the user's x86 programs and data live next to it, in
# $XDG_DATA_HOME/armistizio, and are never touched here.
app_dir=$datadir/armistizio/app

# The real user: with "sudo ./install.sh" the one who ran sudo, not root.
if under_sudo; then
    data_home=$(getent passwd "$SUDO_USER" | cut -d: -f6)/.local/share
else
    data_home=$(xdg_dir "${XDG_DATA_HOME:-}" "${HOME:-}/.local/share")
fi

# A destination is allowed only under bindir or datadir (or the manifest), as
# an absolute path without "." or ".." components.
safe_target() {
    local path=$1
    [[ $path == /* && $path != *$'\n'* ]] || return 1
    case "/$path/" in */../* | */./*) return 1 ;; esac
    [[ $path == "$manifest" || $path == "$bindir"/?* || $path == "$datadir"/?* ]]
}

# Nearest existing ancestor of a path is writable by us.
writable() {
    local p=$1
    while [[ ! -e $p ]]; do p=$(dirname -- "$p"); done
    [[ -w $p ]]
}

SUDO=()
need_privileges() {
    [[ $scope == system ]] || return 1
    local dir
    for dir in "$bindir" "$datadir" "$datadir/doc/armistizio" "$app_dir"; do
        writable "$dir" || return 0
    done
    return 1
}

choose_privileges() {
    if need_privileges; then
        if [[ $EUID -eq 0 ]]; then
            die "cannot write to $prefix even as root"
        fi
        command -v sudo > /dev/null || die "writing to $prefix needs root privileges and sudo is not available; run as root or use --local"
        SUDO=(sudo)
        say "Root privileges are needed to write to $prefix; sudo will be used for copying files only."
    fi
}

# Validate sudo before anything is changed. A refused password is not fatal at
# once on a terminal: the user can fix it and retry without rebuilding.
authenticate_sudo() { # authenticate_sudo HINT
    ((${#SUDO[@]})) || return 0
    local answer question="Retry installing the build?"
    [[ $action == install ]] || question="Retry the uninstallation?"
    while ! sudo -v; do
        warn "sudo authentication failed (wrong or expired password?)"
        if [[ ! -t 0 ]]; then
            die "nothing was changed; $1"
        fi
        say "If your password has expired, change it in another terminal (passwd), then retry."
        answer=""
        read -r -p "$question [y/N] " answer || answer=""
        [[ $answer == [yY] || $answer == [yY][eE][sS] ]] || die "nothing was changed; $1"
    done
}

# Run a command as the real user (the one who invoked sudo, if any).
as_user() {
    if under_sudo; then
        sudo -u "$SUDO_USER" -H -- "$@"
    else
        "$@"
    fi
}

# --- build directory ------------------------------------------------------

# Persistent, owned by whoever runs the build. Only a directory carrying the
# marker, or an empty one, is ever emptied.
if [[ $EUID -eq 0 ]]; then
    cache_home=$(getent passwd root | cut -d: -f6)/.cache
else
    cache_home=$(xdg_dir "${XDG_CACHE_HOME:-}" "${HOME:-/nonexistent}/.cache")
fi
build=$(clean_path "${build_dir:-$(clean_path "$cache_home")/armistizio/install-build}")
readonly build
readonly BUILD_MARKER=.armistizio-install-build

build_tool() { python3 -B "$SCRIPT_DIR/tools/build.py" "$@"; }

build_value() { # build_value KEY -> value of KEY in the build's build-info
    [[ -f $build/build-info ]] || return 0
    sed -n "s/^$1=//p" "$build/build-info" | head -n 1
}

# The existing build belongs to this source tree.
check_build_origin() {
    [[ -f $build/build-info && -f $build/root/bin/armistizio ]] ||
        die "there is no build to reuse in $build; run the installer without --no-build"
    [[ $(build_value source) == "$SCRIPT_DIR" ]] ||
        die "$build was made from another source tree ($(build_value source)); run the installer without --no-build"
}

source_version() {
    sed -n 's/^__version__ = "\([0-9][0-9.]*\)"$/\1/p' "$SCRIPT_DIR/src/armistizio/__init__.py" | head -n 1
}

# --no-build with a build of another version than these sources: ask which one
# to install. Returns 0 to reuse the build, 1 to build.
reuse_build() {
    local built source answer=""
    built=$(build_value version)
    source=$(source_version)
    if [[ $built == "$source" ]]; then
        build_tool check "$build" ||
            die "the build in $build is not up to date with the sources; run the installer without --no-build"
        return 0
    fi
    warn "the build in $build is ARMistizio $built, these sources are ARMistizio $source"
    if [[ -t 0 ]]; then
        read -r -p "Install the previous version $built (y) or build the new version $source (N)? [y/N] " answer || answer=""
    else
        say "No terminal to ask: building the new version $source."
    fi
    [[ $answer == [yY] || $answer == [yY][eE][sS] ]]
}

# --- running instances ----------------------------------------------------

stop_timeout=${ARMISTIZIO_STOP_TIMEOUT:-10} # seconds; overridable for tests
[[ $stop_timeout =~ ^[1-9][0-9]?$ ]] || usage_error "ARMISTIZIO_STOP_TIMEOUT must be 1-99 seconds"
stopped_instances=0

# Start time (field 22 of /proc/PID/stat) tells a process apart from a later
# one that reuses its PID. A zombie has already exited: no start time.
process_start() {
    local stat
    { IFS= read -r stat < "/proc/$1/stat"; } 2> /dev/null || return 1
    stat=${stat##*) }
    local -a fields
    read -r -a fields <<< "$stat"
    [[ ${fields[0]} != Z ]] || return 1
    printf '%s\n' "${fields[19]}"
}

process_uid() {
    local key value _
    { while read -r key value _; do
        [[ $key == Uid: ]] && { printf '%s\n' "$value"; return 0; }
    done < "/proc/$1/status"; } 2> /dev/null
    return 1
}

# The real user's UID as /proc shows it. Under PRoot (ArchDroid) that is the
# Android application's UID for every user, not the UID the guest reports:
# compare /proc with /proc, never with $EUID.
real_uid=$(process_uid $$) || real_uid=$EUID
if under_sudo && [[ $real_uid == 0 ]]; then
    real_uid=$(id -u -- "$SUDO_USER")
fi

# "PID UID START" for every process running this installation's armistizio: a
# Python interpreter whose script is exactly the installed file. An editor or
# a pager showing that file is not one.
running_instances() {
    local dir pid exe uid start
    local -a command
    for dir in /proc/[0-9]*; do
        pid=${dir#/proc/}
        command=()
        { mapfile -d '' -t command < "$dir/cmdline"; } 2> /dev/null || continue
        [[ ${command[1]:-} == "$installed_bin" ]] || continue
        exe=$(readlink -- "$dir/exe" 2> /dev/null) || exe=${command[0]}
        [[ ${exe##*/} == python* ]] || continue
        uid=$(process_uid "$pid") && start=$(process_start "$pid") || continue
        printf '%s %s %s\n' "$pid" "$uid" "$start"
    done
}

describe_instances() {
    local pid uid start found=0 will="will be"
    ((dry_run)) && will="would be"
    while read -r pid uid start; do
        found=1
        if [[ $uid == "$real_uid" ]]; then
            option "running" "PID $pid, $will closed (SIGTERM, up to ${stop_timeout} s) before files change"
        else
            option "running" "PID $pid of user $uid, left running (not yours)"
        fi
    done < <(running_instances)
    ((found)) || option "running" "no instance of this installation"
}

# Close this user's running ARMistizio of this installation, or fail without
# having changed anything. Never SIGKILL, never other users, never by name.
stop_running_instances() {
    local -a pids=() starts=() others=()
    local pid uid start
    while read -r pid uid start; do
        if [[ $uid == "$real_uid" ]]; then
            pids+=("$pid")
            starts+=("$start")
        else
            others+=("$pid")
        fi
    done < <(running_instances)
    if ((${#others[@]})); then
        warn "ARMistizio is also running for other users (PID ${others[*]}); it is not stopped and keeps the version it started until it is restarted"
    fi
    ((${#pids[@]})) || return 0

    say "Closing the running ARMistizio (PID ${pids[*]}) ..."
    local i
    for i in "${!pids[@]}"; do
        kill -TERM "${pids[$i]}" 2> /dev/null || true
    done
    local waited=0 alive
    while :; do
        alive=()
        for i in "${!pids[@]}"; do
            [[ $(process_start "${pids[$i]}") == "${starts[$i]}" ]] && alive+=("${pids[$i]}")
        done
        ((${#alive[@]})) || break
        if ((waited >= stop_timeout * 10)); then
            die "ARMistizio (PID ${alive[*]}) did not exit within ${stop_timeout} s after SIGTERM; nothing was changed. Close it yourself and run the installer again."
        fi
        sleep 0.1
        waited=$((waited + 1))
    done
    stopped_instances=1
    say "ARMistizio closed."
}

# --- requirement checks ---------------------------------------------------

check_machine() {
    case $machine in
        aarch64 | arm64) ;;
        *) die "ARMistizio is for ARM64 systems; this one is $machine" ;;
    esac
}

check_build_dependencies() {
    local missing=()
    if ! command -v python3 > /dev/null; then
        missing+=("Python 3")
    elif ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
        missing+=("Python >= 3.11 (found $(python3 -V 2>&1))")
    fi
    if ((!no_build)); then
        command -v clang > /dev/null || missing+=("clang")
        command -v ld.lld > /dev/null || missing+=("lld")
    fi
    if ((${#missing[@]})); then
        local joined
        joined=$(printf '%s, ' "${missing[@]}")
        say "Missing build requirements: ${joined%, }"
        say "Detected: $os_name (family: $family). Install them with:"
        say "  $(deps_command)"
        die "missing build requirements"
    fi
}

# --- work directory -------------------------------------------------------

work=""
tmp_base=$(clean_path "${TMPDIR:-/tmp}")
cleanup() {
    local status=$?
    if [[ -n $work && -d $work && $work == "$tmp_base"/armistizio-install.* ]]; then
        rm -rf -- "$work"
    fi
    if ((status != 0 && stopped_instances)); then
        printf 'install.sh: ARMistizio was closed before the failure; start it again with: %s\n' "$installed_bin" >&2
    fi
}
trap cleanup EXIT

# --- manifest -------------------------------------------------------------

# Validate in the main shell (a "die" inside a process substitution would only
# end the subshell), then read the recorded paths.
check_manifest() {
    local first=""
    IFS= read -r first < "$manifest" || true
    [[ $first == "$MANIFEST_HEADER" ]] || die "$manifest is not an ARMistizio install manifest; nothing changed"
}

read_manifest() { # prints the recorded paths of a checked manifest
    grep -v '^#' "$manifest" | grep -v '^$' || true
}

remove_file() {
    local path=$1
    if ! safe_target "$path"; then
        warn "refusing to remove $path: outside $bindir and $datadir"
        return 0
    fi
    if [[ -d $path && ! -L $path ]]; then
        warn "refusing to remove directory $path"
        return 0
    fi
    if [[ -e $path || -L $path ]]; then
        "${SUDO[@]}" rm -f -- "$path"
    fi
}

remove_empty_dir() {
    local dir=$1
    [[ -d $dir ]] || return 0
    "${SUDO[@]}" rmdir -- "$dir" 2> /dev/null || true
}

# Empty directories that belong to ARMistizio alone, deepest first, for the
# given removed files. Shared parents (share/doc, ...) are kept.
remove_owned_dirs() {
    local f dir root
    local -a dirs=()
    for f in "$@"; do
        safe_target "$f" || continue
        for root in "$datadir/armistizio" "$datadir/doc/armistizio"; do
            [[ $f == "$root"/* ]] || continue
            dir=$(dirname -- "$f")
            while [[ $dir == "$root" || $dir == "$root"/* ]]; do
                dirs+=("$dir")
                dir=$(dirname -- "$dir")
            done
        done
    done
    ((${#dirs[@]})) || return 0
    while IFS= read -r dir; do
        remove_empty_dir "$dir"
    done < <(printf '%s\n' "${dirs[@]}" | sort -u | awk '{ print length, $0 }' | sort -rn | cut -d' ' -f2-)
}

# --- plan -----------------------------------------------------------------

option() { printf '  %-17s = %s\n' "$1" "$2"; }

# Printed first by every run (also --dry-run): the effective settings and
# where each one comes from.
print_options() {
    say "ARMistizio installer"
    if [[ $action == uninstall ]]; then option "action" "uninstall (-U)"; else option "action" "install (default)"; fi
    if [[ $scope == local ]]; then
        option "installation type" "local, current user only (--local)"
    elif ((prefix_given)); then
        option "installation type" "system-wide, all users (prefix $prefix, --prefix)"
    else
        option "installation type" "system-wide, all users (prefix $prefix, default)"
    fi
    if [[ $action == install ]]; then
        local built
        built=$(build_value version)
        if ((!no_build)); then
            option "rebuild" "true: from scratch in $build"
            option "version" "$(source_version)"
        else
            option "rebuild" "false: reuse $build (--no-build; must be up to date)"
            if [[ -z $built ]]; then
                option "version" "sources $(source_version), no build found"
            elif [[ $built == "$(source_version)" ]]; then
                option "version" "$built (build and sources)"
            else
                option "version" "build $built, sources $(source_version): you will be asked which to install"
            fi
        fi
    fi
    if ((dry_run)); then option "dry run" "true"; else option "dry run" "false"; fi
    option "command" "$installed_bin"
    option "program files" "$app_dir"
    option "manifest" "$manifest"
    if need_privileges; then option "privileges" "sudo for file copies"; else option "privileges" "none"; fi
    option "stop timeout" "${stop_timeout} s"
    option "distribution" "$os_name (family: $family), $machine"
    describe_instances
}

# A running Plasma remembers the icons it did not find: ask it to look again
# (the signal KDE itself sends when the icon theme changes). Nothing restarts.
refresh_icons() {
    [[ -n ${DBUS_SESSION_BUS_ADDRESS:-} ]] && command -v dbus-send > /dev/null || return 0
    local group
    for group in 0 1 2 3 4 5; do
        as_user env DBUS_SESSION_BUS_ADDRESS="$DBUS_SESSION_BUS_ADDRESS" dbus-send --session --type=signal \
            /KIconLoader org.kde.KIconLoader.iconChanged int32:"$group" > /dev/null 2>&1 || true
    done
}

# --- install --------------------------------------------------------------

do_build() {
    # From scratch every time, but only in a directory this installer created
    # (marker file) or an empty/missing one.
    if [[ -e $build && ! -f $build/$BUILD_MARKER && -n $(find "$build" -mindepth 1 -maxdepth 1 -print -quit 2> /dev/null) ]]; then
        die "$build exists but was not created by the ARMistizio installer; remove it yourself"
    fi
    rm -rf -- "$build"
    mkdir -p -- "$build" || die "cannot create $build"
    : > "$build/$BUILD_MARKER"
    say "Building ARMistizio $(source_version) ..."
    build_tool build "$build" > "$work/build.log" 2>&1 ||
        { tail -n 30 "$work/build.log" >&2; die "build failed (log above)"; }
}

do_install() {
    check_machine
    ((!no_build)) || check_build_origin
    check_build_dependencies
    choose_privileges
    work=$(mktemp -d "$tmp_base/armistizio-install.XXXXXX")

    if ((no_build)) && reuse_build; then
        say "Reusing the build in $build (--no-build: nothing is compiled)"
    else
        # "N" to the version question gets here with --no-build.
        no_build=0
        check_build_dependencies
        do_build
    fi

    local stage=$work/stage top
    cp -a -- "$build/root" "$stage"
    for top in "$stage"/*; do
        case ${top##*/} in
            bin | share) ;;
            *) die "unexpected built directory ${top##*/}; only bin/ and share/ can be installed" ;;
        esac
    done

    # The command finds its program files by full path (bin and share may be
    # unrelated with --local).
    python3 - "$stage/bin/armistizio" "$app_dir" "$stage/share/applications/armistizio.desktop" "$installed_bin" <<'EOF' || die "cannot set the program directory"
import re
import sys
name, app, desktop, command = sys.argv[1:]
with open(name, encoding="utf-8") as f:
    text = f.read()
if text.count("\nAPP_DIR = None\n") != 1:
    sys.exit("APP_DIR not found")
with open(name, "w", encoding="utf-8") as f:
    f.write(text.replace("\nAPP_DIR = None\n", f"\nAPP_DIR = {app!r}\n"))
# The menu may not have the command in its PATH. Quoted as the XDG desktop
# entry specification asks.
quoted = re.sub(r'(["`$\\])', r"\\\1", command).replace("\\", "\\\\").replace("%", "%%")
with open(desktop, encoding="utf-8") as f:
    text = f.read()
if text.count("\nExec=armistizio gui %f\n") != 1:
    sys.exit("Exec not found")
with open(desktop, "w", encoding="utf-8") as f:
    f.write(text.replace("\nExec=armistizio gui %f\n", f'\nExec="{quoted}" gui %f\n'))
EOF

    # Destination of every staged file.
    local -a sources=() targets=()
    local -A wanted=()
    local rel target
    while IFS= read -r -d '' rel; do
        rel=${rel#./}
        case $rel in
            bin/*) target=$bindir/${rel#bin/} ;;
            share/*) target=$datadir/${rel#share/} ;;
            *) die "unexpected built file $rel" ;;
        esac
        safe_target "$target" || die "refusing to install outside the destination: $target"
        [[ ! -d $target || -L $target ]] || die "$target is a directory; nothing was changed"
        sources+=("$stage/$rel")
        targets+=("$target")
        wanted[$target]=1
    done < <(cd "$stage" && find . -type f -print0 | sort -z)

    # Files of a previous installation that are no longer installed.
    local -a stale=()
    if [[ -f $manifest ]]; then
        check_manifest
        local old
        while IFS= read -r old; do
            [[ -n ${wanted[$old]:-} ]] || stale+=("$old")
        done < <(read_manifest)
        say "Updating the existing installation ($manifest)"
    fi

    # Last step that can still fail on its own: the sudo password, asked for
    # before the running application is closed.
    authenticate_sudo "the build in $build is kept: run the installer again with --no-build to install it without compiling"
    stop_running_instances

    say "Installing ${#targets[@]} files ..."
    local i
    for i in "${!targets[@]}"; do
        "${SUDO[@]}" install -D -m "$(stat -c %a -- "${sources[$i]}")" -- "${sources[$i]}" "${targets[$i]}"
    done
    for target in "${stale[@]}"; do remove_file "$target"; done
    remove_owned_dirs "${stale[@]}"

    {
        printf '%s\n' "$MANIFEST_HEADER"
        printf '# version: %s\n' "$(build_value version)"
        printf '# scope: %s\n' "$scope"
        printf '%s\n' "${targets[@]}"
    } > "$work/manifest"
    "${SUDO[@]}" install -D -m 0644 -- "$work/manifest" "$manifest"

    refresh_icons

    as_user "$installed_bin" --version > /dev/null || die "ARMistizio was installed, but $installed_bin does not start"
    say "Checking what ARMistizio needs to run (read-only) ..."
    if ! as_user "$installed_bin" doctor; then
        warn "something is missing (see above): ARMistizio is installed, but x86 programs will not work until it is there. Check again with: $installed_bin doctor"
    fi

    say "ARMistizio $(build_value version) is installed: $installed_bin"
    if [[ $scope == local && ":$PATH:" != *":$bindir:"* ]]; then
        warn "$bindir is not in your PATH; to run \"armistizio\" from a terminal, add it to PATH yourself."
    fi
    if ((stopped_instances)); then
        say "ARMistizio was closed for the update and is not restarted automatically."
    fi
}

# --- uninstall ------------------------------------------------------------

do_uninstall() {
    local -a files=()
    local line
    if [[ ! -f $manifest ]]; then
        if [[ -e $installed_bin ]]; then
            die "$installed_bin exists but there is no install manifest at $manifest (installed by a package or by hand?); nothing removed"
        fi
        die "no ARMistizio $scope installation found (no $manifest)"
    fi
    check_manifest
    while IFS= read -r line; do files+=("$line"); done < <(read_manifest)
    choose_privileges
    authenticate_sudo "run the uninstallation again when sudo works"
    stop_running_instances

    say "Removing ${#files[@]} files ..."
    local f
    for f in "${files[@]}"; do remove_file "$f"; done
    "${SUDO[@]}" rm -f -- "$manifest"
    remove_owned_dirs "${files[@]}" "$manifest"
    remove_empty_dir "$(dirname -- "$manifest")"

    refresh_icons

    say "ARMistizio ($scope) is uninstalled."
    if [[ -d $data_home/armistizio ]]; then
        say "Kept (delete it yourself if you no longer want it):"
        say "  x86 programs, libraries and data: $data_home/armistizio"
    fi
}

# --- main -----------------------------------------------------------------

print_options
if ((dry_run)); then
    if [[ $action == uninstall && -f $manifest ]]; then
        check_manifest
        say "Would remove:"
        read_manifest | sed 's/^/  /'
    fi
    exit 0
fi

case $action in
    install) do_install ;;
    uninstall) do_uninstall ;;
esac
