# memory.md — ARMistizio (AI operational memory)

State 2026-12-28 (0.8.0 in development; 0.6.1 + GOG games installed on the tablet): installer, CLI (`gui search install import open run stop list update remove pact doctor`), import of folder/archive/.deb/AppImage and window work. Tested with Geany, KDiff3, Meld, Vivaldi, ArtCraft Launcher + PhotoCraft/WordCraft, Ferdium (Electron). Missing: delivery through ArchDroid. Formerly named GUIBox64. Scope and acceptance: `requirements.md`. Rules: `AGENTS.md`.
Tags: [V] verified on the tablet, [P] proposal, [U] unverified.

## Goal
GUI to import and run x86-64 **Linux** programs on ARM64 through box64, with per-family pacts/fixes (winetricks-like). Windows x86 programs and games too, through ARM Proton (experimental).

## Related repo: `../ArchDroid` (separate project; read its `MEMORY.md` for the platform)
- `app/src/main/assets/guest/box64-setup.sh`: builds pinned box64 0.4.4 from source on the tablet → `/usr/local/bin/box64`; done-marker `/usr/local/lib/archdroid/extras/box64`.
- the old Chromium shim source is gone from there; rewritten here as `fixes/chromiumfix.c`.
- `app/src/main/assets/guest/archdroid-env.sh`: session env (sandbox off for native browsers/Electron).
- `scripts/app-doctor.sh`: run commands in the guest over ADB (debug APK).
- Optional programs in the app: `ArchRuntime.EXTRAS` + `ID-setup.sh`: likely delivery path for ARMistizio [P].

## Related repo: `../box64_ARMistizio` (operator's fork, github PsykeDady/box64_ARMistizio, branch main = 0.4.5 development)
- Versions our box64 changes; no upstream pull request (operator, 2026-12-27; upstream refuses AI-written code). Renamed 2026-12-28; README opens with our section crediting ptitSeb's box64 (MIT, keep LICENSE). Its README.md has CRLF line ends: keep them. Has its own `AGENTS.md` and `MEMORY.md` (2026-12-28): list box64 changes there.
- 2026-12-27: xattr + ppoll lines added in `src/emu/x64syscall.c`, pushed 2026-12-28 (`f0832e6db`). ArchDroid still builds the official 0.4.4; the switch is a TODO in `../ArchDroid/MEMORY.md`, done by the operator's other PC: do not do it here.
- main replaced `BOX64_MALLOC_HACK` with another allocator model (#4728): the variable is ignored there. Tried 2026-12-27 [V, scratch build, not installed], ctest 63/63, one or two starts of 20-42 s each, no crash: Geany, WordCraft (paste), PhotoCraft (overwrites its settings), Ferdium, Vivaldi (page, WebGL). So main can be the base. Not tried: which of our fixes are now superfluous, long use, KDiff3, Meld.
- Building regenerates `src/wrapped/generated/functions_list.txt` in the sources: not a change to commit.

## Test device
HONOR ROD2-W09, Snapdragon 8s Gen 3 (SM8635), Adreno 735, ~11 GiB RAM shared with Android 16, 4K pages, kernel 6.1. Arch Linux ARM + Plasma 6.8 (Wayland) under PRoot, no root.

## Code map
- `install.sh`: adapted from `../AQtRunCat/install.sh` (keep its guarantees: build before touching anything, manifest, never delete user data, SIGTERM only to own exact processes, no package installs). Options: `--local --prefix= --no-build --build-dir= -U --dry-run`. Left out: autostart, plasmoid, D-Bus. Menu entry and icon in `data/`; install.sh rewrites `Exec` with the full command path and sends `KIconLoader.iconChanged` (running Plasma caches missing icons).
- `tools/build.py`: decides what is installed (`OUT/root/{bin,share}`), compiles the fixes, freshness by source digest.
- `src/armistizio.in`: entry script; install.sh writes `APP_DIR` in it. Version in `src/armistizio/__init__.py`.
- `src/armistizio/environment.py`: x86 environment `~/.local/share/armistizio/x86/` (root, db, cache, state.json). pacman only lists/resolves; own download, gpgv + revoked list, bsdtar into a stage folder, move with path checks. `apply(wanted)` = make the environment exactly that package set; installing a program re-resolves ALL programs together (no mixed library ages).
- `src/armistizio/programs.py`: pact merge, main executable/desktop detection, menu entry, env, run, log. HOME stays the user's; XDG_*_HOME point to `programs/NAME/`. `elf.py`: NEEDED reader. `cli.py`: commands.
- `src/armistizio/imports.py`: import, everything untrusted. Type from content, not extension (bsdtar only on known magics: its mtree format could read any file). AppImage = squashfs after the ELF part, `unsquashfs`. `clean()`: absolute links rewritten inside, links leading outside removed. `find_main()`: pact/user → desktop Exec → name match → `Choice`. Files in `programs/NAME/files`; state entry has `imported`, `files`, `packages`, `folders` (of bundled libs). Importing again replaces files, keeps data.
- Imported programs: `packages_for` maps needed libraries to Arch packages (`pacman -F`, 60 MB list downloaded only when needed), all from outside the program as for repository ones. Libraries opened while running are invisible: put their packages in the tag (`packages`, used for imports only).
- `doctor.py`: single list `NEEDS` (purpose, package, essential or optional) for doctor, installer, errors (`advice()`) and window. Suggests the command, never installs (operator: same approach as AQtRunCat's Dependency Advisor). Optional missing = exit 0, no banner.
- `ui.py`: questions/progress; with `ARMISTIZIO_FRONTEND=1` as `\x1f`-lines on stdout, answers on stdin. `gui.py`+`gui.qml`: runs the same command as child process, never changes anything itself. List reloads by itself when `state.json` or a menu entry changes (`Backend.stamps`, checked by the 2 s poll, not during its own operation), or with "Reload list"/F5. Two sections (operator's design): installed programs / install (drop, file, folder, path, repository search). `i18n.py`: `_("English {x}", x=...)`, Italian dict; tests check placeholders.
- `programs.processes()`: running programs = `/proc/PID/exe` is box64 and `ARMISTIZIO_PROGRAM`/`ROOT` in its environ (cmdline is rewritten by box64).
- Pacts (operator's decision: name "patti", English "pacts": the agreement between an x86 program and ARM; called recipes/ricette until 2026-12-28, tags shared by several programs): `pacts/default.toml` → `pacts/tags/TAG.toml` (automatic when the program uses a library in `[match]`, or named in `tags = []` of the program's pact) → `pacts/programs/NAME.toml` (`packages`, `args`, `env`, `preload`, `[tested]`). Lists add up, later env wins. Put a correction at the widest level where it is true; each needs a `[[fix]]` with symptom/cause/solution. `[match]` takes patterns on `libraries` and `files`, and `contents` = texts inside the executable. `names = []` in a program pact: other package names. Empty env value = variable removed. `executable =` overrides the program found in the package. Scripts run through the x86 interpreter of their `#!` (`binary_of`). Tags: gtk3, qt6, python, winit, chromium, electron (loaded after chromium: wins). To do: gtk4, personal pacts in the user's folder.
- `tests/test_core.py`: offline, makes a signed repo; tests run in parallel, ~40 s; one: `Core.NAME`. `tests/test_gui.py [DIR]`: offscreen real clicks with a fake command, screenshots in DIR.
- Program files: `share/armistizio/app/`. User data: rest of `~/.local/share/armistizio/`, never touched by install.sh.
- AppImages started by x86 programs: `fixes/execfix.c` (default preload, hooks exec*/posix_spawn*) → `armistizio open FILE` → import on first use or when path/size/mtime (`origin` in the state) changed, without questions, then run. `ARMISTIZIO_SESSION` (JSON) holds the desktop's own values of the variables changed for a program: `restore_session()` puts them back in nested commands.
- `fixes/zenity`: zenity options → KDialog. rfd (Rust) falls back to zenity because the portal refuses every program ("Unable to open /proc/PID/root").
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
- Its apps [V, real click on Open, 2026-12-27]: PhotoCraft 0.24.6 opens in <5 s import included; PNG chosen through the KDE dialog opens. Launcher installs as Flatpak unless a custom folder is set (then AppImage): Flatpaks cannot run here.
- OPEN: box64 0.4.4 lacks raw syscalls 188-193, 197-199 (xattr) and 271 (ppoll), but has listxattr: rustix calls them inline, so no preload can help. Effect: no clipboard (WordCraft says it cannot read the picture, whatever is copied), PhotoCraft cannot overwrite files (each has `security.selinux`), no pen/Caps Lock, no Wayland for winit.
  Fix [V 2026-12-27, scratch build, not installed]: 10 lines in `syscallwrap[]` of box64 `src/emu/x64syscall.c`: `[N] = {__NR_name, ARGS}`, args 5 for set*, 4 for get*, 2 for remove*, 5 for ppoll. With it: paste of text in WordCraft and overwriting PhotoCraft's settings work, X server errors gone. Pasting a picture works with the fork [V 2026-12-28], fails with 0.4.4. Not tried: copying out, pen. To put in ArchDroid's `box64-setup.sh` (new stamp value, or it will not rebuild): needs the operator's consent. Report upstream too. Build ~5 min with -j3.
- Single instance by local port: a second copy for tests needs a preload changing the port in `bind`.
- AppRun is a shell script: never run; its x86 child could not start without binfmt anyway.

## Case study: Ferdium 7.2.3 .deb (Electron, Chrome 150) [V 2026-12-27, virtual KWin]
- SIGILL ~12 s after start in PartitionAlloc's `free` with `BOX64_MALLOC_HACK` 2 (2/2) and SIGSEGV with 0 (1/1); with 1 no crash (8/8 runs of 24-45 s) → tag electron. 1 not tried with Vivaldi (might also help its `corrupted top size`).
- First use without account: "cannot connect" because the internal server is still creating its database (timeout inside Ferdium); second start fine.
- Test by `--remote-debugging-port` + node WebSocket, `--user-data-dir` for parallel profiles. SIGILL after "D-Bus connection was disconnected" is only the end of the test's bus.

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
- Lutris 0.5.23-2 [V 2026-12-28, box64 fork, private Xwayland]: `/usr/bin/lutris` drops `/home*` from `sys.path` → "No module named 'lutris'"; `LUTRIS_ALLOW_LOCAL_PYTHON_PACKAGES=1` + `tags = ["gtk3"]`. Window at ~30 s (41 s seen), runtime downloads. [U]: sign-in, games, runners; Epic's page stops at its security check (cause unknown). It logs x86_64 libGL/libvulkan/gnutls as missing (asks the native `ldconfig`): effect on games unknown. The native ARM Lutris (pacman) is separate and aborts on bwrap/glycin.
- WebKitGTK 4.1 [V 2026-12-28, box64 0.4.5, GOG login page]: tag `webkitgtk`. SIGSEGV in libjavascriptcoregtk+0x2568fef (libpas, NULL page header) when a WebContext is created, also with the interpreter → `Malloc=1` AND `JSC_useJIT=0` (each alone crashes); root cause in box64 not found. Helpers started from fixed `/usr/lib/webkit*` → `execfix.c` runs the ARM ones of the host if the full library names (`readlink`) are equal in host and environment (IPC needs the same version), without the x86 variables; else the x86 ones, very slow. Measured on the GOG page: 0.1 s per key against 0.5-8.7 s. ARM `webkit2gtk-4.1` is optional in `doctor.NEEDS`; when the ARM repository lags behind, pages are slow again. "zero trusted certificates": p11-kit opens the ARM plugin → `dlopen` in `redirect.c` retries in the x86 environment.
  `fixes/webkitfix.c` [V]: box64 `my_pthread_getattr_np` (`src/libtools/threads.c`) handles only the calling thread; for another one it returns the native stack → WebKit (asks for each thread it creates) crashes in `JSC::VM::create` in workers, page turns grey (only WebKitNetworkProcess left). To fix in our box64 fork: then drop that half. Other half: no GStreamer plugins in WebKitWebProcess (first scan froze the page ~2 min). `Malloc=1`+`JSC_useJIT=0` still needed with it.
  Known: no EGL display → WebKit aborts if a page uses WebGL (Lutris turns WebGL off); with the x86 processes typing is seconds late and the page stays white after a window switch.
- breeze icons are excluded at extraction (tens of thousands of files, very slow under PRoot).

## Windows games with ARM Proton [V 2026-12-28, experimental]
Stages: (1) by hand, done; (2) GOG offline installers, done: `src/armistizio/windows.py` (detection, install, start), `cli.import_game`, `runner = "proton"` in the state entry, `pacts/proton.toml` instead of default+tags, `desktop` key in program pacts; (3) TODO Lutris: hand `umu-run` to our runner. Then: other installers, plain `.exe`, several setup files (`-1.bin`) and DLCs untested.
- Prefix `programs/NAME/proton/pfx`, game in `drive_c/Game` WITH ITS SAVES: so no reinstall over it and no `--keep-data`. Needs Steam's "Proton * (ARM64)"; ArchDroid shims used if present. Detection: Inno marker + version fields (CompanyName GOG*); GOG Galaxy stub refused with instructions.
- Verified in a scratch library with Xwayland: import of M&M VI 71 s, start, stop, restart. 
- Runners [0.7.0]: `src/armistizio/runners.py`, `armistizio runner list|install|remove`, Settings page (`settingsPage` in `gui.qml`). GE-Proton pinned (URL, size, SHA-512 in `runners.GE`), unpacked in `<data>/runners/`; preferred for new games, else Steam's; none: the import offers it. Each game keeps its own (`proton` in its entry; absent = "steam"); in use = not removable.
- GE-Proton11-20 aarch64 verified with M&M VI (download, install, start, stop; ArchDroid shims work with it too). Needs `PROTONFIXES_DISABLE=1`: its check reads `/proc/sys/fs/file-max`, forbidden by Android. Moving a game to another Proton: not offered.
- Pacts page [0.8.0]: `src/armistizio/pacts.py` (`catalogue`) → `pactsPage` in `gui.qml`, read-only (operator: editing later; texts stay in English). Every pact needs `about`; program pacts also `tags` (all of them, also those recognised by themselves: they are shown before installing) and `runner = "proton"` for Windows games; checked by `test_catalogue`. QML here has no `flatMap`, nor ListView sections on lists of objects.
- x86 `PYTHONHOME`/`GI_TYPELIB_PATH` no longer reach ARM programs [0.8.0]: `through_env` in `fixes/execfix.c` starts them with `env -u` (ARM ELF, or script with an ARM interpreter). Do NOT pass a filtered copy of the environment: box64 updates it only when it recognises its address (variables set by the program were lost); `environ` is not usable in the preloaded libraries.
- Proton exits with 256-N when ended by signal N.
- Proton starts without Steam: `LD_PRELOAD` = ArchDroid's `proton-shim.so:steam-shim.so`, `STEAM_COMPAT_DATA_PATH`, `STEAM_COMPAT_CLIENT_INSTALL_PATH`, `SteamAppId=0`. New prefix 24 s. Working example: `~/Games/mm6/gioca.sh` (operator's folder).
- `FEX_X87REDUCEDPRECISION=0` REQUIRED for Inno Setup/Delphi: Proton's default rounds text copied through x87 ("C:\\inst\\setup.exe" → "D:\\inst\\setup0exe", "path not found").
- GOG installer: `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /DIR=...`, 54 s for 532 MB; `goggame-ID.info` in the game folder names the executable (`playTasks`, `isPrimary`).
- Old full-screen games: pact key `fullscreen = "640x480"` → `src/armistizio/screen.py`: own rootful `Xwayland -fullscreen` of that size (widened to the shape of the screen), Wine desktop inside, window centred by a thread; KWin enlarges it with the GPU. Measured in the real session with M&M VI: 123% CPU in videos, 191% in 3D, ~30 frames/s, clicks exact. Fallback without Wayland: Proton full screen.
- Why not Proton's own enlarging: Xwayland has no GPU here (`MESA_VK_WSI_DEBUG=sw`), each 2400x1920 picture is copied by the CPU: 345%, jerky, crackling sound. `PROTON_ENABLE_WAYLAND=1`: stops after a few frames. `desktop` key: fixed small window, never enlarged.
- Testing under KWin without the session: `dbus-run-session kwin_wayland --virtual --width --height --scale 2 --xwayland --exit-with-session SCRIPT`; screenshots through KWin crash it (read the window with XGetImage); XTest keys need `[Xwayland] XwaylandEisNoPrompt=true` in kwinrc, the pointer does not move.
- Operator played M&M VI (GE-Proton): sound, saves, keys work; the I key does not in the English game; it does with the Italian patch.
- `waitforexitandrun` waits for the prefix's old wineserver: end it with `wineserver -k` (own WINEPREFIX only).
- Lutris' own way fails: umu-run got the native python3 with our x86 `PYTHONHOME` (fixed in 0.8.0); then it wants a container (no namespaces).

## Next steps
State at the end of 2026-12-28: 0.6.1 installed; the operator confirmed the list reloads by itself; all three suites pass. Work since 6498d6c (0.6.0 + 0.6.1) not committed when this was written: check `git status`. The operator is about to restart the tablet and install a new ArchDroid; box64 was still the official 0.4.4. `./install.sh` closes running ARMistizio programs: the operator runs it. They can delete `~/.config/armistizio-backup-scala`.
1. Operator: try Ferdium with real services (WordCraft started from the launcher).
2. The fork IS installed (checked 2026-12-28: 0.4.5, stamp `0.4.5-armistizio-f0832e6`); the "If fork" part below is still to do. How to check: `box64 --version` (fork = 0.4.5; `/usr/local/lib/archdroid/extras/box64`). If still 0.4.4: box64 must be installed again from the panel, or the APK does not have the switch yet (TODO in `../ArchDroid/MEMORY.md`, the other PC's job).
   If fork: operator tries paste in WordCraft, saving over a file in PhotoCraft, copying out, pen. Then start every pact's program, drop superfluous fixes one at a time (`BOX64_MALLOC_HACK` is ignored there; candidates: thread_atexit in `box64fix.c`, Vulkan names in `chromiumfix.c`), and update the box64 version in the pacts' `[tested]`.
3. Delivery through ArchDroid, installing every package of `doctor.NEEDS` too (tablet-only rule: no manual commands).
4. Vivaldi: intermittent `malloc(): corrupted top size` at start; try `BOX64_MALLOC_HACK=1`.
5. Offered, no answer yet: "Install" button that opens a terminal with the pacman command; "Try without installing" from a path. Box64 bugs are fixed in our fork, no pull requests upstream (still there: XDeqAsyncHandler, RecordEnvMappings race; AVX2 and missing libX11 functions to check).
6. SuperTuxKart later. Open decisions: `requirements.md` §7.
- Other programs (patch, editor, tool) in the environment of an installed Windows program [V 2026-12-28 with MM6CHE.EXE, a save editor; 0.8.0; replaces "Apply a patch"]: menu "Open a program in this environment", `armistizio inside NAME FILE` → `programs.run_inside`; it runs as the program itself (same `ARMISTIZIO_PROGRAM`: state, stop, log), one at a time. `tools` in the state: last 4 (origin), no question when unchanged. The window calls it twice: `--prepare` (question, copy), then on its own. Copy OPTIONAL, off (`copy_first` in settings; operator: a game may take tens of GB): `copies.py`, one per program in `programs/NAME/unpatched`, `patches` in the state = opened since; `--undo` (keeps pact `saves`), `--drop`.
- Might and Magic VI in Italian (OGI 1.1 GOG, "Visual Patch"; includes GrayFace's MM6patch.dll) [V, real shape 640x512]: start it from the game folder, else it asks for CD 2; `startinwindow=1` in the registry → ends with EEDFADE (16 bit screen refused); I key works with it.
- Any other Windows x86 `.exe` [V 2026-12-28, Notepad++; operator: an .exe is by default a program to install, never a patch]: `windows.install_program` runs it with its windows, then `installed_in` finds the program (shortcuts `.lnk` first, else choose; symlinks are Proton's own). Nothing installed and no known installer → kept as a portable program in `C:\Program`. State entry has `base: ""` (paths from C:; GOG games have none → `C:\Game`): `programs.is_game`. Icon taken by `pe.py`. Proton waits for the program opened by the installer too: the user has to close it. File arguments become `Z:\...`.
- Scale [V 2026-12-28, scale 2; Settings page → `settings.py`, `<data>/settings.json`, `windows_scale` in %, 0 = desktop]: KWin gives X11 programs `Xft.dpi` (192), Wine ignores it → `windows.set_dpi` writes `LogPixels` in `user.reg` (Windows stopped) before each start of a non-game, before installers, and for programs opened in a game (its own start puts 96 back). Test displays need `Xwayland -noreset`, else `xrdb` values are lost.
