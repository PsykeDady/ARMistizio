# memory.md — GUIBox64 (AI operational memory)

State 2026-12-22: design only, no code. Scope and acceptance: `requirements.md`. Rules: `AGENTS.md`.
Tags: [V] verified on the tablet, [P] proposal, [U] unverified.

## Goal
GUI to import and run x86-64 **Linux** programs on ARM64 through box64, with per-family recipes/fixes (winetricks-like). NOT Windows/Wine.

## Related repo: `../ArchDroid` (separate project; read its `MEMORY.md` for the platform)
- `app/src/main/assets/guest/box64-setup.sh`: builds pinned box64 0.4.4 from source on the tablet → `/usr/local/bin/box64`; done-marker `/usr/local/lib/archdroid/extras/box64`.
- `diagnostics/box64-chromium-shim.c`: source of the Chromium fix (below). To be moved/copied here when code starts.
- `app/src/main/assets/guest/archdroid-env.sh`: session env (sandbox off for native browsers/Electron).
- `scripts/app-doctor.sh`: run commands in the guest over ADB (debug APK).
- Optional programs in the app: `ArchRuntime.EXTRAS` + `ID-setup.sh`: likely delivery path for GUIBox64 [P].

## Test device
HONOR ROD2-W09, Snapdragon 8s Gen 3 (SM8635), Adreno 735, ~11 GiB RAM shared with Android 16, 4K pages, kernel 6.1. Arch Linux ARM + Plasma 6.8 (Wayland) under PRoot, no root.

## Platform constraints
- No binfmt_misc: x86 ELF cannot be executed directly; always `box64 PROGRAM`. box64 carries itself over to x86 child processes [V, Chromium children].
- No namespaces → Chromium/Electron need `--no-sandbox`; no bwrap, Flatpak, Snap. No FUSE → AppImage must be extracted, not mounted (`squashfs-tools` in ALARM extra) [U].
- No systemd. PRoot (ptrace) makes syscalls slow.
- No GPU buffers from KWin yet: `--disable-gpu` used for Chromium.
- X11: Xwayland runs. Programs from the Plasma menu lacked `DISPLAY` until ArchDroid's session.sh exported it (2026-12-22; verified: Steam starts from the menu).

## box64 0.4.4 facts
- System rc: `/etc/box64.box64rc`, sections per process name (`[chrome]` has `BOX64_MALLOC_HACK=2`; none for `vivaldi-bin`).
- Useful env: `BOX64_NOBANNER=1`, `BOX64_LD_PRELOAD` (x86 lib), `BOX64_MALLOC_HACK`, `BOX64_SHOWSEGV=1`, `BOX64_SHOWBT=1`, `BOX64_LOG=2` (every wrapped call: how the strdup bug was found), `BOX64_DYNAREC=0` (interpreter: tells translator bugs from wrapper bugs).
- Native ARM libs are wrapped (glibc, GTK, NSS, X11, ...): x86 copies are needed only for unwrapped ones.

## Case study: Vivaldi 8.3.4191.64 x86-64 [V]
PC's `/opt/vivaldi` copied to `~/vivaldi-x86` (478 MB) on the tablet; `avvia.sh` + `libdup.so` there. UI in Italian, archlinux.org rendered, no crash in a 50 s run. Start slow: splash still at 25 s, page shown at 45 s. Fresh profile. Not tested: file dialogs, audio/video, downloads, GPU, long use.

Command: `BOX64_NOBANNER=1 BOX64_MALLOC_HACK=2 BOX64_LD_PRELOAD=$PWD/libdup.so box64 ./vivaldi-bin --no-sandbox --no-first-run --ozone-platform=wayland --disable-gpu --user-data-dir=$PWD/profilo`

| Symptom | Cause | Fix |
|---|---|---|
| SIGTRAP (rc 133) ~1 s after start, any MALLOC_HACK, also with DYNAREC=0 | native `strdup` returns glibc memory; Chromium's own `free` (PartitionAlloc) rejects foreign pointers | x86 preload reimplementing strdup, strndup, asprintf family, getline/getdelim with the program's `malloc` |
| then SIGILL (rc 132) in `gtk_init_check` | Chromium patches a GtkSettings class method with an x86 pointer that native GTK calls | same preload: `dlopen` of `libgtk-3/4.so` returns NULL → no GTK theme/dialogs. `--gtk-version`, `--ui-toolkit=qt` do not help |

- The shim also makes `g_log_set_writer_func`/`g_log_set_default_handler` no-ops (precaution; not the cause).
- Not covered by the shim: other allocating functions Vivaldi imports (`realpath`, `getcwd`, `open_memstream`).
- `BOX64_MALLOC_HACK=2` was set in the working run; whether it is needed with the shim is [U].
- Generality to other Chromium/Electron programs [U].
- Shim is x86-64 code: built on the PC with `gcc -shared -fPIC -O2 -fno-builtin -U_FORTIFY_SOURCE`. On ARM, clang+lld could target x86-64 [U]; else ship it prebuilt from our own source.

Harmless log lines: `CPUID command 80000021 unsupported`, `Failed to initialize a udev monitor`, `drmGetDevices2() has not found any devices`, `inotify/max_user_watches`, missing `SEC_PKCS12Decoder*` symbols (PKCS12 import may fail).
Crash markers: SIGSEGV, SIGILL, SIGTRAP / "Trace/breakpoint", rc 132/133/139.

Test runs over ADB: run as the session user (`runuser -u USER`) with the session's `XDG_RUNTIME_DIR`, `WAYLAND_DISPLAY`, `DBUS_SESSION_BUS_ADDRESS`; another uid is refused by D-Bus.

## Design [P]
- Python + PySide6 + Kirigami; in ALARM repos 2026-12-22: pyside6 6.12.1, kirigami 6.33, squashfs-tools, libarchive, patchelf, python-pyelftools, clang, lld 23.1.
- Core (import, detect, recipe, launch, log) as a library + CLI, GUI on top: testable without a display.
- Import: read ELF header (e_machine 62 = x86-64), `.deb`/tar via libarchive, AppImage via unsquashfs. Never run maintainer scripts.
- Detection: Electron = `resources/app.asar` or `chrome_100_percent.pak` + ELECTRON strings; Chromium = `*.pak` + `icudtl.dat`.
- Recipe = data (TOML): match rules, env, args, fixes, tested versions/devices. No arbitrary shell.
- Per-program dir: program, data, log; generated `.desktop` in `~/.local/share/applications`.

## Next steps
1. Operator confirms the open decisions in `requirements.md` §7 and picks 2-3 test programs.
2. CLI core with Vivaldi as first case; then GUI; then delivery through ArchDroid.
