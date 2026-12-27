# memory.md — ARMistizio (AI operational memory)

State 2026-12-27 (0.5.0): installer, CLI (`gui search install import run stop list update remove recipe doctor`), import of folder/archive/.deb/AppImage and window work. Tested with Geany, KDiff3, Meld, Vivaldi, ArtCraft Launcher. Missing: Electron app, delivery through ArchDroid. Formerly named GUIBox64. Scope and acceptance: `requirements.md`. Rules: `AGENTS.md`.
Tags: [V] verified on the tablet, [P] proposal, [U] unverified.

## Goal
GUI to import and run x86-64 **Linux** programs on ARM64 through box64, with per-family recipes/fixes (winetricks-like). NOT Windows/Wine.

## Related repo: `../ArchDroid` (separate project; read its `MEMORY.md` for the platform)
- `app/src/main/assets/guest/box64-setup.sh`: builds pinned box64 0.4.4 from source on the tablet → `/usr/local/bin/box64`; done-marker `/usr/local/lib/archdroid/extras/box64`.
- the old Chromium shim source is gone from there; rewritten here as `fixes/chromiumfix.c`.
- `app/src/main/assets/guest/archdroid-env.sh`: session env (sandbox off for native browsers/Electron).
- `scripts/app-doctor.sh`: run commands in the guest over ADB (debug APK).
- Optional programs in the app: `ArchRuntime.EXTRAS` + `ID-setup.sh`: likely delivery path for ARMistizio [P].

## Test device
HONOR ROD2-W09, Snapdragon 8s Gen 3 (SM8635), Adreno 735, ~11 GiB RAM shared with Android 16, 4K pages, kernel 6.1. Arch Linux ARM + Plasma 6.8 (Wayland) under PRoot, no root.

## Code map
- `install.sh`: adapted from `../AQtRunCat/install.sh` (keep its guarantees: build before touching anything, manifest, never delete user data, SIGTERM only to own exact processes, no package installs). Options: `--local --prefix= --no-build --build-dir= -U --dry-run`. Left out: autostart, plasmoid, D-Bus. Menu entry and icon in `data/`; install.sh rewrites `Exec` with the full command path and sends `KIconLoader.iconChanged` (running Plasma caches missing icons).
- `tools/build.py`: decides what is installed (`OUT/root/{bin,share}`), compiles the fixes, freshness by source digest.
- `src/armistizio.in`: entry script; install.sh writes `APP_DIR` in it. Version in `src/armistizio/__init__.py`.
- `src/armistizio/environment.py`: x86 environment `~/.local/share/armistizio/x86/` (root, db, cache, state.json). pacman only lists/resolves; own download, gpgv + revoked list, bsdtar into a stage folder, move with path checks. `apply(wanted)` = make the environment exactly that package set; installing a program re-resolves ALL programs together (no mixed library ages).
- `src/armistizio/programs.py`: recipe merge, main executable/desktop detection, menu entry, env, run, log. HOME stays the user's; XDG_*_HOME point to `programs/NAME/`. `elf.py`: NEEDED reader. `cli.py`: commands.
- `src/armistizio/imports.py`: import, everything untrusted. Type from content, not extension (bsdtar only on known magics: its mtree format could read any file). AppImage = squashfs after the ELF part, `unsquashfs`. `clean()`: absolute links rewritten inside, links leading outside removed. `find_main()`: recipe/user → desktop Exec → name match → `Choice`. Files in `programs/NAME/files`; state entry has `imported`, `files`, `packages`, `folders` (of bundled libs). Importing again replaces files, keeps data.
- Imported programs: `packages_for` maps needed libraries to Arch packages (`pacman -F`, 60 MB list downloaded only when needed), all from outside the program as for repository ones. Libraries opened while running are invisible: put their packages in the tag (`packages`, used for imports only).
- `doctor.py`: single list `NEEDS` (purpose, package, essential or optional) for doctor, installer, errors (`advice()`) and window. Suggests the command, never installs (operator: same approach as AQtRunCat's Dependency Advisor). Optional missing = exit 0, no banner.
- `ui.py`: questions/progress; with `ARMISTIZIO_FRONTEND=1` as `\x1f`-lines on stdout, answers on stdin. `gui.py`+`gui.qml`: runs the same command as child process, never changes anything itself. Two sections (operator's design): installed programs / install (drop, file, folder, path, repository search). `i18n.py`: `_("English {x}", x=...)`, Italian dict; tests check placeholders.
- `programs.processes()`: running programs = `/proc/PID/exe` is box64 and `ARMISTIZIO_PROGRAM`/`ROOT` in its environ (cmdline is rewritten by box64).
- Recipes (operator's decision: name "ricette", tags shared by several programs): `recipes/default.toml` → `recipes/tags/TAG.toml` (automatic when the program uses a library in `[match]`, or named in `tags = []` of the program's recipe) → `recipes/programs/NAME.toml` (`packages`, `args`, `env`, `preload`, `[tested]`). Lists add up, later env wins. Put a correction at the widest level where it is true; each needs a `[[fix]]` with symptom/cause/solution. `[match]` takes patterns on `libraries` and `files`, and `contents` = texts inside the executable. `names = []` in a program recipe: other package names. Empty env value = variable removed. `executable =` overrides the program found in the package. Scripts run through the x86 interpreter of their `#!` (`binary_of`). Tags: gtk3, qt6, python, winit, chromium (tried with Vivaldi only). To do: electron, gtk4, personal recipes in the user's folder.
- `tests/test_core.py`: offline, makes a signed repo; tests run in parallel, ~40 s; one: `Core.NAME`. `tests/test_gui.py [DIR]`: offscreen real clicks with a fake command, screenshots in DIR.
- Program files: `share/armistizio/app/`. User data: rest of `~/.local/share/armistizio/`, never touched by install.sh.
- `fixes/`: compatibility sources (see Geany case). `tests/test_install.sh [options|cycle|running|system]`: 4 parallel groups, ~12 s, temp dirs only.

## Platform constraints
- PRoot fakes UIDs: `id -u`=1001 but `/proc/PID/status` shows the Android app UID for everyone. Compare /proc with /proc [V]. `/usr/local` is writable by the session user: no sudo needed there [V].
- No binfmt_misc: x86 ELF cannot be executed directly; always `box64 PROGRAM`. box64 carries itself over to x86 child processes [V, Chromium children].
- No namespaces → Chromium/Electron need `--no-sandbox`; no bwrap, Flatpak, Snap. No FUSE → AppImage must be extracted, not mounted [V].
- No systemd. PRoot (ptrace) makes syscalls slow.
- No GPU buffers from KWin yet: Vulkan (Turnip) works for rendering, not for zero-copy presentation.
- X11: Xwayland runs. Programs from the Plasma menu lacked `DISPLAY` until ArchDroid's session.sh exported it (2026-12-22; verified: Steam starts from the menu).

## box64 0.4.4 facts
- System rc: `/etc/box64.box64rc`, sections per process name (`[chrome]` has `BOX64_MALLOC_HACK=2`; none for `vivaldi-bin`).
- Useful env: `BOX64_NOBANNER=1`, `BOX64_LD_PRELOAD` (x86 lib), `BOX64_MALLOC_HACK`, `BOX64_SHOWSEGV=1`, `BOX64_SHOWBT=1`, `BOX64_LOG=2` (every wrapped call: how the strdup bug was found), `BOX64_DYNAREC=0` (interpreter: tells translator bugs from wrapper bugs).
- Native ARM libs are wrapped (glibc, GTK, NSS, X11, ...): x86 copies are needed only for unwrapped ones.

## Case study: Vivaldi 8.3.4191.64-1 from Arch repos [V 2026-12-27]
Wayland, page shown at ~28 s, 9 pages in a row, HTTPS, Web Audio, file dialog request reaches the KDE portal, `Browser.close` rc 0. Not tested: video playback, downloads, accounts, long use. GPU: see below. Old trial by hand: `~/vivaldi-x86` (operator's, do not delete).

| Symptom | Cause | Fix |
|---|---|---|
| SIGTRAP at `vivaldi-bin+0x3e11515`, 1 s after start or at the first HTTPS page | Chromium's `free` (PartitionAlloc) rejects memory allocated inside native libc (`strdup`; `reallocarray` in p11-kit-trust) | `fixes/chromiumfix.c`: every libc function returning malloc memory, redone with the program's malloc. Not covered: scandirat |
| PNGs written by the browser have a bad Adler-32 | AVX2 computation wrong in box64; ok with `BOX64_AVX` 1 or 0. Single instructions tested are right: culprit unknown | `BOX64_AVX=1` in default.toml |

| GPU process exits: `pcilib: Cannot open /proc/bus/pci/devices` | libpci calls exit without a PCI bus | `chromiumfix.c`: `dlopen("libpci.so*")` returns NULL |
| GPU process SIGSEGV in `vkGetInstanceProcAddr` | box64 `resolveSymbol` (wrappedvulkan.c) dereferences NULL for functions without wrapper (here `vkCmdCopyMemoryIndirectKHR`) | `chromiumfix.c`: 72 names reported as missing (headers 1.4.370 + strings of vivaldi-bin, minus `wrappedvulkan_private.h`); redo the list when box64 changes |
| rare SIGSEGV at start in `my_mmap64` → `MmaplistName` (3 seen) | box64 `RecordEnvMappings` (tools/env.c): static buffers used before the lock, mapping used after unlock, for DynaCache | `BOX64_DYNACACHE=0` in default.toml |

Import [V 2026-12-27]: official .deb and folder `~/vivaldi-x86` import, start and load a page (title read over the debugging port) in a virtual KWin. OPEN: intermittent abort at start, `malloc(): corrupted top size`, 3 seen, all on the folder import (same binary and packages as the .deb); then 0 in 12 starts of 30 s (6 each). Cause unknown.

GPU [V 2026-12-27]: `--use-gl=angle --use-angle=vulkan` on Wayland → "Turnip Adreno 735", WebGL works (11 fps with a heavy 720p shader). It does NOT speed up the rest: Chromium still composes pages on the CPU on Wayland (needs dma-buf), and KWin too. Measured with / without GPU: scroll 17.5 / 18.9 fps; VP8 1080p30 dropped 162 of 241 / 179 of 249 frames. No hardware video decoding (VAAPI needs /dev/dri).
- Dead ends: `--use-angle=gl-egl` + zink (no EGL display); `--ozone-platform=x11` crashes: libxcb replies are native memory freed by Chromium and by its Qt theme (tried covering xcb_wait/poll/typed replies and `--ui-toolkit=gtk`: still SIGTRAP).
- Real improvement needs GPU buffers in the KWin of ArchDroid. Untried: lower page scale, `h264ify`-like lower resolutions.
- x86 GTK (`PREFER_EMULATED`) removed the old need to block GTK. `BOX64_MALLOC_HACK`: 0 and 2 not compared with the final fix; 2 kept.
- New SIGTRAP at the same address = another allocating function: preload a probe that dumps stack and maps on signal 5, find the library calling `free`.
- Drive it with `--remote-debugging-pipe` (fd 3/4). Kill leftovers by pid.

Harmless log lines: `CPUID command 80000021 unsupported`, `Failed to initialize a udev monitor`, `drmGetDevices2() has not found any devices`, `inotify/max_user_watches`, missing `SEC_PKCS12Decoder*` symbols (PKCS12 import may fail).
Crash markers: SIGSEGV, SIGILL, SIGTRAP / "Trace/breakpoint", rc 132/133/139.

Test runs over ADB: run as the session user (`runuser -u USER`) with the session's `XDG_RUNTIME_DIR`, `WAYLAND_DISPLAY`, `DBUS_SESSION_BUS_ADDRESS`; another uid is refused by D-Bus.

## Case study: ArtCraft Launcher 0.21.3 AppImage (Rust, winit/egui) [V 2026-12-27]
Imported in a fresh environment (7 s), window at <14 s, catalogue loads, wgpu on Turnip Vulkan, `stop` works (X11). It also has a native ARM build.
- No window on X11: x11-dl needs every libX11 function; box64 lacks Xcms*, XESet*, XGetPixel... → `fixes/x11fix.c` (dlsym). No window on Wayland: raw `ppoll` syscall (271) unsupported in box64 → X11.
- AppRun is a shell script: never run; its x86 child could not start without binfmt anyway.

## Case study: Geany 2.1-2 x86-64 from Arch repos [V 2026-12-26]
Tested on the tablet, 30 s runs. X11: window with `prova.c` open at ~6 s, no crash. Wayland: alive 30 s, window not seen by any check. Also OK on X11: typing, saving, menus, View options, open/preferences/find dialogs, close. Not tested: keyboard shortcuts, plugins, printing, long use.
- ARM pacman reads x86-64 repos: own config (`Architecture = x86_64`, own RootDir/DBPath/CacheDir/GPGDir, `Server = https://geo.mirror.pkgbuild.com/$repo/os/$arch`). `fakeroot pacman --config F -Sy`, then `-Sp --print-format` (no root). Packages extracted with bsdtar, never `-S` (no scriptlets/hooks).
- Signatures: `gpgv` with `/usr/share/pacman/keyrings/archlinux.gpg` after `gpg --dearmor` (file is armored). Revoked list checked by our code; owner-trust list is not (keyring content is trusted).
- Full closure 161 pkgs/172 MiB; used 128 (89 MB download, 428 MB extracted). Skipped: glibc, mesa, llvm-libs, icon themes, base tools...

| Symptom | Cause | Fix |
|---|---|---|
| `Global Symbol ... not found`, SIGSEGV RIP=nil, with only 3 x86 pkgs | box64 GTK3/GLib wrappers incomplete (14 symbols, e.g. `g_tree_search`) | x86 GTK stack + `BOX64_PREFER_EMULATED=1` (glibc, X11, GL stay native) |
| same, `free_sized`/`free_aligned_sized` | x86 GLib 2.90 uses C23 functions unknown to box64 0.4.4 | `fixes/box64fix.c` preload |
| `/usr/share/geany/geany.glade` missing | hardcoded /usr paths | `fixes/redirect.c` preload: missing /usr path → `$ARMISTIZIO_ROOT/usr/...` (reads; not exec, dlopen, realpath) |
| abort in `ensure_surface_for_gicon` | gdk-pixbuf uses glycin, which runs loaders in bwrap (no namespaces) | `fixes/bwrap` first in the program's PATH: runs the native ARM loader directly. Removes the image-decoder sandbox |

- Shims build ON the tablet: `clang --target=x86_64-linux-gnu -shared -fPIC -O2 -ffreestanding -fno-builtin -fno-stack-protector -nostdlib -fuse-ld=lld`. No x86 toolchain or PC needed.
- Preload several libs: `BOX64_LD_PRELOAD=a.so:b.so`. Other env used: `GTK_PATH`, `GIO_MODULE_DIR` → x86 dirs, `GTK_IM_MODULE_FILE=/dev/null`, `GTK_USE_PORTAL=0`.
- Harmless: `__memset_explicit_chk not found` (gnutls), `Failed to load module "...-gtk-module"`.
- Geany may hang, segfault or corrupt memory on SIGTERM: use `timeout -k`; to judge crashes stop it with SIGKILL or WM_DELETE_WINDOW.
- box64 0.4.4 bugs behind the crashes (both also in its main branch, 2026-12-26; not reported upstream yet), fixed by `fixes/box64fix.c` [V]: (1) `__cxa_thread_atexit_impl` appends to a list shared by all threads without lock (`src/tools/cleanup.c`), glycin threads corrupt the heap: `free(): invalid next size`; (2, `fixes/gtk3fix.c`) `my__XDeqAsyncHandler` wraps its Display argument as a callback: SIGSEGV when GTK 3 menus are used. Before: crash within 1-9 menus, 3/3; after: 126 menus, 0 crashes.
- "Missing library" is rarely the cause of a crash: rerun with `BOX64_SHOWSEGV=1 BOX64_SHOWBT=1`, read `EmulatedBT`, then box64's wrapper source.
- Drag from Dolphin [V log 2026-12-27]: Qt uses the document portal, which dies here (likely no FUSE); `urls` is empty though `hasUrls`. `importDropped` reads `application/x-kde4-urilist`: confirmed by the operator. Other Qt programs may be hit too: to fix in ArchDroid. Window messages: `/tmp/archdroid-run/plasmashell.log`.
- NEVER start `kwin_wayland --virtual` (or other KDE parts) with the user's config: it overwrote `kwinrc` `[Xwayland] Scale`, `kwinoutputconfig.json`, and kded then set GTK/xsettings to scale 1: every GTK/X11 program tiny (2026-12-27, repaired). Use a private `XDG_CONFIG_HOME` AND a private bus (`dbus-run-session`).
- GUI tests without touching the session: rootful `Xwayland :7N -geometry 1000x700` + XTest and XGetImage through ctypes. There Ctrl/Shift/Alt are not seen, by native programs either: use mouse and menus.
- Translations: native libc opens .mo files, so `fixes/redirect.c` also redirects `bindtextdomain`.
- Wayland verified with `WAYLAND_DEBUG=client` (`wl_surface.enter`).
- KDiff3 1.12.6-1 [V]: default + qt6 are enough. Exit code 1 on closing.
- Meld 3.24.1-1 [V]: needs `tags = ["gtk3"]` (GTK loaded by Python). ~20 s until ready: until then text is pale and not editable (its worker process starts slowly). Single instance over D-Bus: parallel tests need `dbus-run-session`, which is slower.
- breeze icons are excluded at extraction (tens of thousands of files, very slow under PRoot).

## Next steps
State at the end of 2026-12-27: 0.5.0 installed on the tablet, icon and drag from Dolphin confirmed by the operator; all three test suites pass. Work may still be uncommitted: check `git status` (commits belong to the operator).
1. Ask the operator how it went: import and start of ArtCraft from the window and the menu, use with fingers, GTK/X11 programs (Geany) at the right size after the scale repair. If all is well they can delete `~/.config/armistizio-backup-scala`.
2. An Electron app: the operator has to choose it; write its tag (`chromium` already matches those with chrome_crashpad_handler).
3. Delivery through ArchDroid, installing every package of `doctor.NEEDS` too (tablet-only rule: no manual commands).
4. Vivaldi: intermittent `malloc(): corrupted top size` at start (see its case study).
5. Offered, no answer yet: "Install" button that opens a terminal with the pacman command; "Try without installing" from a path; report of the box64 bugs to its authors (thread_atexit, XDeqAsyncHandler, AVX2, Vulkan resolveSymbol, RecordEnvMappings race, missing libX11 functions, ppoll syscall).
6. SuperTuxKart later. Open decisions: `requirements.md` §7.
