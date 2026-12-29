# SPDX-License-Identifier: GPL-3.0-or-later
"""The x86-64 environment: packages from the official Arch Linux repositories,
resolved by the native pacman and extracted in a folder of the user.

pacman never installs anything here: it only reads the package lists and
resolves dependencies. Install scripts and hooks are never run.
"""

import contextlib
import fcntl
import json
import os
import shutil
import stat
import subprocess
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from .doctor import advice
from .i18n import _

MIRROR = "https://geo.mirror.pkgbuild.com"
KEYRING = "/usr/share/pacman/keyrings/archlinux.gpg"
REVOKED = "/usr/share/pacman/keyrings/archlinux-revoked"
LISTS_MAX_AGE = 24 * 3600
# Only useful for compiling or reading documentation. The Breeze icons are tens
# of thousands of small files: programs use those of the ARM system, or the
# copy inside the KDE library.
UNUSED = ("usr/include/", "usr/share/man/", "usr/share/info/", "usr/share/gtk-doc/",
          "usr/share/gir-1.0/", "usr/share/vala/", "usr/lib/pkgconfig/", "usr/share/pkgconfig/",
          "usr/lib/cmake/", "usr/share/icons/breeze/", "usr/share/icons/breeze-dark/")


# Given by the ARM system through box64, always.
NATIVE = {"libc.so.6", "libm.so.6", "libdl.so.2", "libpthread.so.0", "librt.so.1", "libutil.so.1", "libresolv.so.2"}
FILES_MAX_AGE = 30 * 24 * 3600


class Error(Exception):
    """A problem to show to the user."""


class Package:
    def __init__(self, name, version, size, url):
        self.name, self.version, self.size, self.url = name, version, size, url
        self.file = urllib.request.url2pathname(url.rsplit("/", 1)[1])


class Environment:
    def __init__(self, data, mirror=MIRROR, keyring=KEYRING, revoked=REVOKED):
        self.data = data
        self.base = os.path.join(data, "x86")
        self.root = os.path.join(self.base, "root")
        self.cache = os.path.join(self.base, "cache")
        self.config = os.path.join(self.base, "pacman.conf")
        self.state_file = os.path.join(self.base, "state.json")
        self.mirror, self.keyring, self.revoked = mirror, keyring, revoked
        try:
            with open(self.state_file, encoding="utf-8") as f:
                self.state = json.load(f)
        except FileNotFoundError:
            self.state = {"packages": {}, "programs": {}}
        except ValueError as e:
            raise Error(_("{file} is damaged ({reason}); nothing was changed", file=self.state_file, reason=e)) from e

    @property
    def programs(self):
        return self.state["programs"]

    @property
    def extras(self):
        """Packages without programs, kept because the user wants them."""
        return self.state.get("extras", [])

    @property
    def excluded(self):
        """Packages that a pact brings and the user removed."""
        return self.state.get("excluded", [])

    def keep_list(self, key, names):
        """Set extras or excluded; an empty one is not written."""
        self.state.pop(key, None)
        if names:
            self.state[key] = sorted(names)

    def save(self):
        temporary = self.state_file + ".new"
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump(self.state, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, self.state_file)

    @contextlib.contextmanager
    def lock(self):
        """One change at a time; the state is read again once we hold it."""
        os.makedirs(self.base, exist_ok=True)
        with open(os.path.join(self.base, "lock"), "w", encoding="utf-8") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Error(_("another ARMistizio is changing the x86 environment; wait for it to finish")) from None
            self.__init__(self.data, self.mirror, self.keyring, self.revoked)
            yield

    # --- pacman -----------------------------------------------------------

    def _pacman(self, *args, root=False):
        command = ["pacman", "--config", self.config, *args]
        if root:
            command.insert(0, "fakeroot")
        try:
            return subprocess.run(command, capture_output=True, text=True, check=False,
                                  env={**os.environ, "LC_ALL": "C.UTF-8"})
        except FileNotFoundError as e:
            raise Error(advice(e.filename)) from e

    def refresh(self, force=False):
        """Update the package lists when they are missing or old."""
        for folder in ("root", "db", "gnupg", "cache", "unused"):
            os.makedirs(os.path.join(self.base, folder), exist_ok=True)
        with open(self.config, "w", encoding="utf-8") as f:
            f.write(f"""[options]
Architecture = x86_64
RootDir = {self.root}
DBPath = {self.base}/db
CacheDir = {self.base}/unused
GPGDir = {self.base}/gnupg
LogFile = {self.base}/pacman.log
HookDir = {self.base}/unused
SigLevel = Required DatabaseOptional
DisableSandboxFilesystem
DisableSandboxSyscalls
[core]
Server = {self.mirror}/$repo/os/$arch
[extra]
Server = {self.mirror}/$repo/os/$arch
""")
        stamp = os.path.join(self.base, "lists-updated")
        with contextlib.suppress(FileNotFoundError):
            if not force and 0 <= time.time() - os.stat(stamp).st_mtime < LISTS_MAX_AGE:
                return
        print(_("Updating the x86-64 package lists ..."), flush=True)
        result = self._pacman("-Sy", "--noconfirm", root=True)
        if result.returncode:
            raise Error(_("cannot update the package lists:") + "\n" + result.stderr.strip())
        with open(stamp, "w", encoding="utf-8"):
            pass

    def search(self, words):
        """[(name, version, description)] matching every word."""
        result = self._pacman("-Ss", "--color", "never", "--", *words)
        lines = result.stdout.splitlines()
        if result.returncode and result.stderr.strip():
            raise Error(result.stderr.strip())
        found = []
        for title, text in zip(lines[::2], lines[1::2]):
            name, version = title.split()[:2]
            found.append((name.split("/", 1)[1], version, text.strip()))
        return found

    def resolve(self, targets, skip):
        """Every package needed by targets, except the skipped ones."""
        if not targets:
            return {}
        result = self._pacman("-Sp", "--noconfirm", "--print-format", "%n\t%v\t%s\t%l", "--", *targets)
        if result.returncode:
            raise Error(result.stderr.strip() or _("pacman cannot resolve the dependencies"))
        packages = {}
        for line in result.stdout.splitlines():
            if line.count("\t") == 3:
                name, version, size, url = line.split("\t")
                if name in targets or name not in skip:
                    packages[name] = Package(name, version, int(size), url)
        return packages

    def owners(self, libraries):
        """{library: package} for the libraries that some package provides."""
        found = {}
        for name, package in self.state["packages"].items():
            for file in package["files"]:
                if file.startswith("usr/lib/") and file[8:] in libraries:
                    found[file[8:]] = name
        for library, name in (("libgcc_s.so.1", "libgcc"), ("libstdc++.so.6", "libstdc++")):
            if library in libraries:
                found[library] = name
        unknown = sorted(set(libraries) - set(found) - NATIVE)
        if not unknown:
            return found
        lists = os.path.join(self.base, "db/sync/extra.files")
        try:
            old = not 0 <= time.time() - os.stat(lists).st_mtime < FILES_MAX_AGE
        except FileNotFoundError:
            old = True
        if old:
            print(_("Downloading the list of the files of every package (about 60 MB) ..."), flush=True)
            result = self._pacman("-Fy", "--noconfirm", root=True)
            if result.returncode:
                raise Error(_("cannot update the package lists:") + "\n" + result.stderr.strip())
            os.utime(lists)
        result = self._pacman("-F", "--machinereadable", "--", *("usr/lib/" + n for n in unknown))
        choices = {}
        for line in result.stdout.splitlines():
            parts = line.split("\0")
            if len(parts) == 4:
                choices.setdefault(os.path.basename(parts[3]), []).append(parts[1])
        for library, names in choices.items():
            found[library] = min(names, key=lambda n: (n not in self.state["packages"], len(n), n))
        return found

    # --- download and verification ------------------------------------------

    def _fetch(self, url, target):
        if os.path.exists(target):
            return
        for attempt in (1, 2, 3):
            try:
                with urllib.request.urlopen(url, timeout=30) as reply, open(target + ".part", "wb") as f:
                    shutil.copyfileobj(reply, f, 1 << 20)
                    expected = reply.headers.get("Content-Length")
                    if expected and f.tell() != int(expected):
                        raise OSError("incomplete download")
                os.replace(target + ".part", target)
                return
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    raise Error(_('{url} is no longer available: the package lists are old, run "armistizio update" and try again', url=url)) from e
                error = e
            except OSError as e:
                error = e
            if attempt < 3:
                time.sleep(attempt)
        raise Error(_("cannot download {url}: {reason}", url=url, reason=error))

    def _verify(self, path, keyring, revoked):
        """Require a valid signature by a key of the Arch keyring that is not revoked."""
        result = subprocess.run(["gpgv", "--status-fd", "1", "--keyring", keyring, path + ".sig", path],
                                capture_output=True, text=True, check=False)
        status = [line.split()[1:] for line in result.stdout.splitlines() if line.startswith("[GNUPG:] ")]
        words = [s[0] for s in status]
        # Like pacman: a key that expired after signing is accepted.
        good = words.count("VALIDSIG") == 1 and ("GOODSIG" in words or "EXPKEYSIG" in words)
        bad = {"BADSIG", "ERRSIG", "EXPSIG", "REVKEYSIG"} & set(words)
        signers = {word for s in status if s[0] == "VALIDSIG" for word in (s[1], s[-1])}
        if not good or bad or signers & revoked:
            for name in (path, path + ".sig"):
                os.remove(name)
            hint = " " + _("(unknown key: update the archlinux-keyring package)") if "NO_PUBKEY" in words else ""
            raise Error(_("the signature of {file} is not valid; it was discarded", file=os.path.basename(path)) + hint)

    def download(self, packages):
        """Download and verify every package before anything is changed."""
        from .ui import progress  # not at the top: it uses Error
        keyring = os.path.join(self.base, "keyring.gpg")
        result = subprocess.run(["gpg", "--homedir", os.path.join(self.base, "gnupg"), "--batch", "--yes",
                                 "--dearmor", "-o", keyring, self.keyring], capture_output=True, text=True, check=False)
        if result.returncode:
            raise Error(_("cannot read the Arch Linux signing keys:") + "\n" + result.stderr.strip())
        with open(self.revoked, encoding="utf-8") as f:
            revoked = {line.strip().split(":")[0] for line in f if line.strip()}
        done = 0

        def one(package):
            path = os.path.join(self.cache, package.file)
            self._fetch(package.url + ".sig", path + ".sig")
            self._fetch(package.url, path)
            self._verify(path, keyring, revoked)

        with ThreadPoolExecutor(8) as pool:
            jobs = [pool.submit(one, p) for p in packages]
            try:
                for job in jobs:
                    job.result()
                    done += 1
                    progress(_("Downloaded and verified"), done, len(jobs))
            except BaseException:
                pool.shutdown(cancel_futures=True)
                raise

    # --- files -----------------------------------------------------------------

    def _path(self, relative):
        """Absolute path of a file of the environment; its folder may not lead outside."""
        path = os.path.join(self.root, relative)
        folder = os.path.realpath(os.path.dirname(path))
        root = os.path.realpath(self.root)
        if folder != root and not folder.startswith(root + os.sep) or os.path.basename(path) in ("", ".", ".."):
            raise Error(f"{relative} would be outside the x86 environment")
        return path

    def _extract(self, package):
        """Extract in an own folder: bsdtar refuses paths and links that leave it."""
        stage = os.path.join(self.base, "stage", package.name)
        os.makedirs(stage)
        excluded = [f"--exclude=^{path.rstrip('/')}" for path in UNUSED]
        result = subprocess.run(["bsdtar", "-xf", os.path.join(self.cache, package.file), "-C", stage, *excluded],
                                capture_output=True, text=True, check=False)
        if result.returncode:
            raise Error(f"cannot extract {package.file}:\n{result.stderr.strip()}")
        files = []
        for folder, folders, names in os.walk(stage):
            for name in list(folders):
                path = os.path.join(folder, name)
                if os.path.islink(path):
                    names.append(name)
                else:
                    os.chmod(path, 0o755)
            for name in names:
                relative = os.path.relpath(os.path.join(folder, name), stage)
                if "/" not in relative and name.startswith("."):
                    continue  # package metadata and install script
                if relative.endswith(".a"):
                    continue
                files.append(relative)
        return package, stage, files

    def _forget_files(self, files):
        """Delete files of removed packages, then the folders left empty."""
        folders = set()
        for relative in files:
            path = self._path(relative)
            with contextlib.suppress(FileNotFoundError):
                if not stat.S_ISDIR(os.lstat(path).st_mode):
                    os.remove(path)
            while relative := os.path.dirname(relative):
                folders.add(relative)
        for relative in sorted(folders, key=len, reverse=True):
            with contextlib.suppress(OSError):
                os.rmdir(self._path(relative))

    def apply(self, wanted):
        """Make the environment contain exactly the wanted packages."""
        installed = self.state["packages"]
        changed = [p for p in wanted.values() if installed.get(p.name, {}).get("version") != p.version]
        if changed:
            self.download(changed)
        stage = os.path.join(self.base, "stage")
        shutil.rmtree(stage, ignore_errors=True)
        obsolete = []
        try:
            with ThreadPoolExecutor(4) as pool:
                for package, folder, files in pool.map(self._extract, changed):
                    old = installed.get(package.name, {}).get("files", [])
                    # Recorded first, without a version: after an interruption
                    # every file is known and the package is installed again.
                    installed[package.name] = {"version": None, "files": sorted({*old, *files})}
                    self.save()
                    folders = {}  # checked once per package: moving its files cannot change them
                    for relative in files:
                        parent, name = os.path.split(relative)
                        if parent not in folders:
                            folders[parent] = os.path.dirname(self._path(relative))
                            os.makedirs(folders[parent], exist_ok=True)
                        os.replace(os.path.join(folder, relative), os.path.join(folders[parent], name))
                    installed[package.name] = {"version": package.version, "files": files}
                    obsolete += set(old) - set(files)
                    shutil.rmtree(folder)
        finally:
            shutil.rmtree(stage, ignore_errors=True)
        for name in [n for n in installed if n not in wanted]:
            obsolete += installed[name]["files"]
            del installed[name]
        kept = {f for p in installed.values() for f in p["files"]}
        self._forget_files([f for f in obsolete if f not in kept])
        self.save()
        self._after_change()
        # Also what an interrupted run left behind.
        for name in os.listdir(self.cache):
            os.remove(os.path.join(self.cache, name))

    def _after_change(self):
        """What a package hook would do and programs cannot start without."""
        schemas = os.path.join(self.root, "usr/share/glib-2.0/schemas")
        if os.path.isdir(schemas):
            if any(n.endswith(".xml") for n in os.listdir(schemas)):
                if shutil.which("glib-compile-schemas"):
                    subprocess.run(["glib-compile-schemas", schemas], capture_output=True, check=False)
            else:
                shutil.rmtree(schemas)  # only the compiled file is left
                self._forget_files(["usr/share/glib-2.0/schemas/gschemas.compiled"])
