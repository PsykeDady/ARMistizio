# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests of the x86 environment and of the commands, without network: a small
signed repository is made in a temporary folder. Needs pacman (repo-add),
fakeroot, gpg, bsdtar, clang, lld and box64; squashfs-tools for AppImages.

Without arguments every test runs, several at once; or: test_core.py Core.NAME"""

import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(REPO, "src"))

from armistizio import cli, doctor, elf, i18n, imports, pacts, programs, runners, screen, settings, windows  # noqa: E402
from armistizio.environment import Environment, Error  # noqa: E402

CLANG = ["clang", "--target=x86_64-linux-gnu", "-O1", "-ffreestanding", "-fno-stack-protector",
         "-fuse-ld=lld", "-nostdlib"]
# Exit status 7, or a crash with an argument.
PROGRAM = """
extern void share(void);
__attribute__((naked)) void _start(void) { __asm__("mov (%rsp), %rdi\\ncall go"); }
void go(long argc) {
    share();
    if (argc > 1) *(volatile int *)8 = 1;
    __asm__ volatile("syscall" : : "a"(231L), "D"(7L));
}
"""


def sh(*command, **options):
    return subprocess.run(command, check=True, capture_output=True, **options)


def package(folder, name, version, files, depends=()):
    path = os.path.join(folder, f"{name}-{version}-x86_64.pkg.tar.gz")
    info = f"pkgname = {name}\npkgver = {version}\narch = x86_64\nsize = 1\n" + "".join(
        f"depend = {d}\n" for d in depends)
    with tarfile.open(path, "w:gz") as tar:
        for file, content in {".PKGINFO": info, ".INSTALL": "touch /tmp/never", **files}.items():
            item = tarfile.TarInfo(file)
            if isinstance(content, tuple):  # symbolic link
                item.type, item.linkname = tarfile.SYMTYPE, content[0]
                tar.addfile(item)
            else:
                content = content.encode() if isinstance(content, str) else content
                item.size, item.mode = len(content), 0o755
                tar.addfile(item, io.BytesIO(content))
    return path


class Core(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.top = tempfile.mkdtemp(prefix="armistizio-core-")
        cls.addClassCleanup(shutil.rmtree, cls.top, ignore_errors=True)
        cls.gpg = os.path.join(cls.top, "gpg")
        os.mkdir(cls.gpg, 0o700)
        cls.addClassCleanup(subprocess.run, ["gpgconf", "--homedir", cls.gpg, "--kill", "all"], check=False)
        for user in ("good", "revoked", "stranger"):
            sh("gpg", "--homedir", cls.gpg, "--batch", "--passphrase", "", "--quick-gen-key", user, "ed25519", "sign")
        cls.keyring = os.path.join(cls.top, "keyring.asc")
        with open(cls.keyring, "wb") as f:
            f.write(sh("gpg", "--homedir", cls.gpg, "--armor", "--export", "good", "revoked").stdout)
        listing = sh("gpg", "--homedir", cls.gpg, "--with-colons", "--list-keys", "revoked", text=True).stdout
        cls.revoked = os.path.join(cls.top, "revoked")
        with open(cls.revoked, "w", encoding="utf-8") as f:
            f.write(next(line for line in listing.splitlines() if line.startswith("fpr")).split(":")[9] + "\n")
        with open(cls.top + "/p.c", "w", encoding="utf-8") as f:
            f.write(PROGRAM)
        with open(cls.top + "/l.c", "w", encoding="utf-8") as f:
            f.write("void share(void) {}\n")
        sh(*CLANG, "-shared", "-fPIC", "-Wl,-soname,libshare.so.1", "-o", cls.top + "/l", cls.top + "/l.c")
        sh(*CLANG, "-pie", "-fPIE", "-Wl,-dynamic-linker,/lib64/ld-linux-x86-64.so.2",
           "-o", cls.top + "/p", cls.top + "/p.c", cls.top + "/l")
        with open(cls.top + "/p", "rb") as f:
            cls.program = f.read()
        with open(cls.top + "/l", "rb") as f:
            cls.library = f.read()

    def setUp(self):
        self.dir = tempfile.mkdtemp(dir=self.top)
        self.mirror = os.path.join(self.dir, "mirror")
        self.data = os.path.join(self.dir, "da ta")
        self.app = os.path.join(self.dir, "app")
        shutil.copytree(os.path.join(REPO, "pacts"), self.app + "/pacts")
        with open(self.app + "/pacts/default.toml", "w", encoding="utf-8") as f:
            f.write('skip_packages = ["system"]\n[env]\nBOX64_LD_LIBRARY_PATH = "{root}/usr/lib"\n')
        patch = mock.patch.dict(os.environ, {"XDG_DATA_HOME": self.data, "HOME": self.dir, "LC_ALL": "C"})
        patch.start()
        self.addCleanup(patch.stop)
        self.packages = {
            "one": ("1-1", self.files("one"), ["share", "system"]),
            "two": ("1-1", self.files("two"), ["share"]),
            "share": ("1-1", {"usr/lib/libshare.so.1.0": self.library, "usr/lib/libshare.so.1": ("libshare.so.1.0",),
                              "usr/share/share/old": "x", "usr/include/share.h": "x"}, []),
            "system": ("1-1", {"usr/lib/system": "x"}, []),
        }
        self.publish()

    def files(self, name):
        return {f"usr/bin/{name}": self.program, f"usr/share/glib-2.0/schemas/{name}.gschema.xml": "<schemalist/>", f"usr/share/{name}/data": name,
                f"usr/share/icons/hicolor/48x48/apps/{name}.png": "x",
                f"usr/share/applications/{name}.desktop":
                    f"[Desktop Entry]\nName={name}\nExec={name} %F\nIcon={name}\nType=Application\n"}

    def publish(self, signer="good"):
        shutil.rmtree(self.mirror, ignore_errors=True)
        for repo in ("core", "extra"):
            folder = os.path.join(self.mirror, repo, "os/x86_64")
            os.makedirs(folder)
            made = []
            if repo == "extra":
                for name, (version, files, depends) in self.packages.items():
                    made.append(package(folder, name, version, files, depends))
                    sh("gpg", "--homedir", self.gpg, "--batch", "-u", signer, "--detach-sign", made[-1])
            sh("repo-add", os.path.join(folder, repo + ".db.tar.gz"), *made)

    def env(self):
        return Environment(os.path.join(self.data, "armistizio"), "file://" + self.mirror, self.keyring, self.revoked)

    def do(self, action, **args):
        env = self.env()
        output = io.StringIO()
        with contextlib.redirect_stdout(output), mock.patch.object(cli, "command_path", lambda: "/x y/armistizio"):
            args = types.SimpleNamespace(yes=True, keep_data=False, **args)
            code = getattr(cli, action)(env, self.app, args)
        self.assertEqual(code, 0)
        return output.getvalue()

    def path(self, file):
        return os.path.join(self.data, "armistizio/x86/root", file)

    def run_program(self, name, *args):
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            code = programs.run(self.env(), self.app, name, list(args))
        return code, errors.getvalue()

    def test_life_cycle(self):
        output = self.do("install", name="one")
        self.assertIn("2 packages", output)
        self.assertNotIn("missing", output)
        self.assertFalse(os.path.exists(self.path("usr/lib/system")), "skipped package")
        self.assertFalse(os.path.exists(self.path("usr/include")), "unused files")
        self.assertFalse(os.path.exists(self.path(".INSTALL")))
        self.assertEqual(os.listdir(os.path.join(self.env().cache)), [])
        with open(programs.menu_file("one"), encoding="utf-8") as f:
            menu = f.read()
        self.assertIn('Exec="/x y/armistizio" run one %F\n', menu)
        self.assertIn("Name=one (x86)\n", menu)
        self.assertIn("48x48/apps/one.png\n", menu)

        code, errors = self.run_program("one")
        self.assertEqual(code, 7, errors)
        self.assertIn("ended with an error", errors)
        code, errors = self.run_program("one", "crash")
        self.assertIn("crashed", errors)

        self.assertIn("1 packages", self.do("install", name="two"))
        self.packages["share"] = ("2-1", {"usr/lib/libshare.so.1": self.library}, [])
        self.publish()
        self.do("update")
        self.assertFalse(os.path.exists(self.path("usr/share/share")), "file of the old version")
        self.assertFalse(os.path.islink(self.path("usr/lib/libshare.so.1")))
        self.assertEqual(self.run_program("two")[0], 7)

        self.do("remove", name="one")
        self.assertFalse(os.path.exists(self.path("usr/bin/one")))
        self.assertFalse(os.path.exists(programs.menu_file("one")))
        self.assertFalse(os.path.exists(os.path.join(self.data, "armistizio/programs/one")))
        self.assertTrue(os.path.exists(self.path("usr/lib/libshare.so.1")), "still used by two")
        self.assertEqual(self.run_program("two")[0], 7)
        self.do("remove", name="two")
        self.assertEqual(self.env().state, {"packages": {}, "programs": {}})
        self.assertFalse(os.path.exists(self.path("usr")), "nothing left behind")

    def test_additions(self):
        self.packages["codec"] = ("1-1", {"opt/one/libcodec.so.8": self.library}, [])
        self.publish()
        self.do("install", name="one")
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(sys, "stdin", io.StringIO("y\nn\n")), \
                mock.patch.dict(os.environ, {"ARMISTIZIO_FRONTEND": "1"}), self.assertRaisesRegex(Error, "library"):
            cli.install(self.env(), self.app, types.SimpleNamespace(name="codec", yes=False))
        self.assertFalse(os.path.exists(self.path("opt")), "declined")
        self.assertIn("is added", self.do("install", name="codec"))
        self.do("update")
        self.assertEqual((self.env().extras, list(self.env().programs)), (["codec"], ["one"]))
        with contextlib.redirect_stdout(io.StringIO()) as said:
            cli.show(self.env(), None)
        self.assertIn("codec 1-1 [addition]", said.getvalue())
        pact = {**programs.load_pact(self.app, "one"), "preload": ["{root}/opt/one/libcodec.so.*", "{root}/opt/absent*", "x.so"]}
        preload = programs.environment_of(self.env(), "/app", "one", pact)["BOX64_LD_PRELOAD"]
        self.assertEqual(preload, self.path("opt/one/libcodec.so.8") + ":/app/fixes/x.so")
        # Without them: a pact that wants it is enough.
        self.do("remove", name="codec")
        self.assertFalse(os.path.exists(self.path("opt")))
        self.assertNotIn("extras", self.env().state)
        self.assertTrue(os.path.exists(self.path("usr/bin/one")))
        path = os.path.join(self.app, "pacts/programs/one.toml")
        with open(path, "w", encoding="utf-8") as f:
            f.write('packages = ["codec"]\n')
        self.addCleanup(os.remove, path)
        self.assertIn("installed programs use it", self.do("install", name="codec"))
        self.assertEqual(self.env().extras, [])
        # Removed by the user: it stays away until it is installed again.
        self.assertIn("one uses it", self.do("remove", name="codec"))
        self.do("update")
        self.assertFalse(os.path.exists(self.path("opt")))
        self.do("install", name="codec")
        self.assertTrue(os.path.exists(self.path("opt/one/libcodec.so.8")))
        self.assertEqual((self.env().excluded, self.env().extras), ([], []))
        self.do("remove", name="codec")
        self.do("remove", name="one")
        self.assertEqual(self.env().state, {"packages": {}, "programs": {}})

    def test_full_screen_scale(self):
        """fullscreenfix.c on a connection made by hand, built for this machine."""
        import ctypes
        import socket
        import struct
        library = os.path.join(self.dir, "fix.so")
        sh("clang", "-shared", "-fPIC", "-O2", "-Wall", "-Werror", "-o", library, os.path.join(REPO, "fixes/fullscreenfix.c"))

        class Part(ctypes.Structure):
            _fields_ = [("data", ctypes.c_void_p), ("size", ctypes.c_size_t)]

        class Message(ctypes.Structure):
            _fields_ = [("name", ctypes.c_void_p), ("name_size", ctypes.c_uint), ("parts", ctypes.POINTER(Part)), ("count", ctypes.c_size_t),
                        ("control", ctypes.c_void_p), ("control_size", ctypes.c_size_t), ("flags", ctypes.c_int)]

        def text(target, op, *arguments):
            body = b"".join(a if isinstance(a, bytes) else struct.pack("I", a) for a in arguments)
            return struct.pack("II", target, (8 + len(body)) << 16 | op) + body

        def bind(name, version, new):
            data = name.encode() + b"\0"
            return text(2, 0, 9, struct.pack("I", len(data)) + data + bytes(-len(data) % 4), version, new)

        program, desktop = socket.socketpair()
        self.addCleanup(program.close)
        self.addCleanup(desktop.close)
        with mock.patch.dict(os.environ, {"ARMISTIZIO_FULLSCREEN_SCALE": "120"}):
            fix = ctypes.CDLL(library)
            for function in (fix.sendmsg, fix.recvmsg):
                function.restype, function.argtypes = ctypes.c_ssize_t, [ctypes.c_int, ctypes.c_void_p, ctypes.c_int]

            def send(data):
                buffer = ctypes.create_string_buffer(data, len(data))
                message = Message(parts=(Part * 1)(Part(ctypes.addressof(buffer), len(data))), count=1)
                self.assertEqual(fix.sendmsg(program.fileno(), ctypes.byref(message), 0), len(data))
                self.assertEqual(desktop.recv(9999), data)

            def receive(data, second=4000):
                desktop.send(data)
                buffers = [ctypes.create_string_buffer(n) for n in (5, second)]
                message = Message(parts=(Part * 2)(*(Part(ctypes.addressof(b), len(b)) for b in buffers)), count=2)
                size = fix.recvmsg(program.fileno(), ctypes.byref(message), 0)
                return b"".join(b.raw for b in buffers)[:size]

            shell = bind("xdg_wm_base", 6, 11)
            for data in (text(1, 1, 2), bind("wp_fractional_scale_manager_v1", 1, 10) + shell[:7], shell[7:],
                         text(3, 0, 20) + text(10, 1, 21, 20) + text(11, 2, 22, 20) + text(22, 1, 23)):
                send(data)
            real, low = text(21, 0, 240), text(21, 0, 120)
            window, full = text(23, 0, 1200, 960, 4, 4), text(23, 0, 1200, 960, 8, 2, 4)
            for data, added in ((real, b""), (window, b""), (full, low), (full, b""), (real, low), (window[:9], b""), (window[9:], real)):
                self.assertEqual(receive(data), data + added)
            self.assertEqual(receive(full, len(full)), full, "no room: later")
            self.assertEqual(receive(text(9, 0)), text(9, 0) + low)
            send(text(21, 0))  # destroyed
            self.assertEqual(receive(window), window)

    def test_signatures(self):
        for signer in ("revoked", "stranger"):
            self.publish(signer)
            with self.assertRaisesRegex(Error, "signature"), contextlib.redirect_stdout(io.StringIO()):
                self.do("install", name="one")
        self.publish()
        folder = os.path.join(self.mirror, "extra/os/x86_64")
        with open(folder + "/share-1-1-x86_64.pkg.tar.gz", "ab") as f:
            f.write(b"tampered")
        with self.assertRaisesRegex(Error, "signature"):
            self.do("install", name="one")
        self.assertEqual(self.env().state["packages"], {})
        self.assertFalse(os.path.exists(self.path("usr")))

    def test_hostile_package(self):
        outside = os.path.join(self.dir, "outside")
        os.mkdir(outside)
        for files in ({"usr/x": (outside,), "usr/x/file": "bad"}, {"../../../../../outside/file": "bad"}):
            self.packages["evil"] = ("1-1", files, [])
            self.publish()
            with contextlib.suppress(Error):
                self.do("install", name="evil")
            self.assertEqual(os.listdir(outside), [])
        # A link left by one package and used by another.
        self.packages["evil"] = ("1-1", {"usr/x": (outside,)}, [])
        self.packages["one"] = ("1-1", {**self.files("one"), "usr/x/deep/file": "bad"}, ["evil"])
        self.packages["one"][1]["usr/bin/one"] = self.program
        self.publish()
        self.do_refresh()
        with contextlib.suppress(Error):
            self.do("install", name="one")
        self.assertEqual(os.listdir(outside), [])

    def do_refresh(self):
        with contextlib.redirect_stdout(io.StringIO()):
            env = self.env()
            with env.lock():
                env.refresh(force=True)

    def test_interruption(self):
        real, calls = os.replace, []

        def fail(source, target):
            if "/stage/" in source:
                calls.append(source)
                if len(calls) == 3:
                    raise KeyboardInterrupt
            real(source, target)

        with mock.patch("os.replace", fail), self.assertRaises(KeyboardInterrupt):
            self.do("install", name="one")
        self.assertNotIn("one", self.env().programs)
        self.do("install", name="one")
        self.assertEqual(self.run_program("one")[0], 7)
        self.do("remove", name="one")
        self.assertFalse(os.path.exists(self.path("usr")))

    def test_not_programs(self):
        self.packages["script"] = ("1-1", {"usr/bin/script": "#!/bin/sh\n"}, [])
        self.publish()
        for name, text in (("script", "is a script for sh"), ("nothing", "not found")):
            with self.subTest(name), self.assertRaisesRegex(Error, text):
                self.do("install", name=name)
            self.assertEqual(self.env().state["packages"], {})
        for name in ("--root", "../x", "a b", ""):
            with self.subTest(name), self.assertRaisesRegex(Error, "not a package name"):
                self.do("install", name=name)

    def test_pacts(self):
        with open(self.app + "/pacts/tags/shared.toml", "w", encoding="utf-8") as f:
            f.write('preload = ["b.so"]\n[match]\nlibraries = ["libshare.so.1"]\n[env]\nA = "tag"\nB = "tag"\n')
        with open(self.app + "/pacts/tags/other.toml", "w", encoding="utf-8") as f:
            f.write('[match]\nlibraries = ["libother.so"]\n[env]\nC = "other"\n')
        with open(self.app + "/pacts/programs/one.toml", "w", encoding="utf-8") as f:
            f.write('packages = ["extra"]\npreload = ["c.so"]\n[env]\nB = "program {root}"\n')
        with open(self.app + "/pacts/programs/two.toml", "w", encoding="utf-8") as f:
            f.write('tags = ["other"]\n')
        self.packages["extra"] = ("1-1", {"usr/lib/extra": "x"}, [])
        self.publish()
        self.assertIn("default, shared", self.do("install", name="one"))
        self.assertIn("default, other, shared", self.do("install", name="two"))
        self.assertTrue(os.path.exists(self.path("usr/lib/extra")), "extra package of the pact")
        one = programs.pact_of(self.env(), self.app, "one")
        self.assertEqual((one["tags"], one["preload"]), (["shared"], ["b.so", "c.so"]))
        variables = programs.environment_of(self.env(), self.app, "one", one)
        self.assertEqual((variables["A"], variables["B"]), ("tag", "program " + self.env().root))
        self.assertNotIn("C", variables)
        env = self.env()  # as installed by version 0.2
        del env.programs["one"]["libraries"]
        self.assertEqual(programs.pact_of(env, self.app, "one")["tags"], ["shared"])
        self.do("remove", name="one")
        self.assertFalse(os.path.exists(self.path("usr/lib/extra")))

    def test_shipped_pacts(self):
        for files in (["chrome_crashpad_handler"], ["opt/x/chrome_crashpad_handler"]):
            self.assertEqual(programs.load_pact(REPO, "x", files=files)["tags"], ["chromium"])
        electron = programs.load_pact(REPO, "x", files=["opt/x/chrome_crashpad_handler", "opt/x/resources/app.asar"])
        self.assertEqual((electron["tags"], electron["env"]["BOX64_MALLOC_HACK"]), (["chromium", "electron"], "1"))
        self.assertEqual(programs.load_pact(REPO, "vivaldi-stable")["executable"], "opt/vivaldi/vivaldi-bin")
        with open(self.dir + "/rust", "wb") as f:
            f.write(b"..XcmsAddColorSpace..")
        self.assertEqual(programs.load_pact(REPO, "x", binary=self.dir + "/rust")["tags"], ["winit"])
        pacts = os.path.join(REPO, "pacts")
        names = [f[:-5] for f in os.listdir(pacts + "/programs")]
        libraries = ["libgtk-3.so.0", "libQt6Core.so.6"]
        with open(os.path.join(REPO, "tools/build.py"), encoding="utf-8") as f:
            build = f.read()
        for name in names:
            found = programs.load_pact(REPO, name, libraries)
            self.assertLessEqual({"gtk3", "qt6"}, set(found["tags"]))
            for library in found["preload"]:
                if not library.startswith("{root}/"):  # from a package
                    self.assertIn(f'"{library}"', build)
            for fix in found["fix"]:
                self.assertEqual(set(fix), {"symptom", "cause", "solution"})

    def test_catalogue(self):
        env = self.env()
        env.programs["vivaldi-stable"] = {"imported": True, "version": "1", "executable": "v", "desktop": None, "files": [],
                                          "packages": [], "libraries": ["libgtk-3.so.0"], "folders": []}
        found = {p["id"]: p for p in pacts.catalogue(env, REPO)}
        tags = {p["name"] for p in found.values() if p["kind"] == "tag"}
        for id_, pact in found.items():
            with self.subTest(id_):
                self.assertTrue(pact["about"])
                self.assertIn("about = ", pact["toml"])
                self.assertLessEqual(set(pact["tags"]), tags)  # none misspelt
                self.assertIn(pact["runner"], ("box64", "proton"))
                if pact["kind"] == "program":
                    self.assertTrue(pact["tested"])
        self.assertTrue(found["programs/vivaldi"]["installed"])  # also under its other name
        self.assertFalse(found["programs/geany"]["installed"])
        for used in ("tags/gtk3", "tags/chromium", "default"):
            self.assertEqual(len(found[used]["used"]), 1)
        self.assertEqual(found["proton"]["used"], [])
        self.assertEqual(found["programs/might-and-magic-6-the-mandate-of-heaven"]["runner"], "proton")

    def test_missing_library(self):
        self.packages["one"] = ("1-1", self.files("one"), [])
        self.publish()
        self.assertIn("may be missing: libshare.so.1", self.do("install", name="one"))

    # --- import of files ------------------------------------------------------

    def tree(self, files):
        folder = tempfile.mkdtemp(dir=self.dir)
        for file, content in files.items():
            path = os.path.join(folder, file)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if isinstance(content, tuple):
                os.symlink(content[0], path)
                continue
            with open(path, "wb") as f:
                f.write(content.encode() if isinstance(content, str) else content)
            os.chmod(path, 0o755)
        return folder

    def tar(self, name, files):
        path = os.path.join(self.dir, name)
        sh("bsdtar", "-caf", path, "-C", self.tree(files), ".")
        return path

    def deb(self, name, files, architecture="amd64"):
        work = tempfile.mkdtemp(dir=self.dir)
        control = {"control": f"Package: {name}\nVersion: 2.0-1\nArchitecture: {architecture}\n",
                   "postinst": f"#!/bin/sh\ntouch {self.dir}/never\n"}
        sh("bsdtar", "-czf", work + "/control.tar.gz", "-C", self.tree(control), ".")
        sh("bsdtar", "-cJf", work + "/data.tar.xz", "-C", self.tree(files), ".")
        with open(work + "/debian-binary", "w", encoding="utf-8") as f:
            f.write("2.0\n")
        path = os.path.join(self.dir, name + ".deb")
        sh("bsdtar", "-cf", path, "--format", "ar", "-C", work, "debian-binary", "control.tar.gz", "data.tar.xz")
        return path

    def load(self, file, **options):
        return self.do("import_", **{"file": file, "name": None, "executable": None, **options})

    def program_file(self, name, file=""):
        return os.path.join(self.data, "armistizio/programs", name, "files", file)

    def test_import_deb(self):
        path = self.deb("tool", {
            "opt/Tool/tool": self.program, "opt/Tool/crash-reporter": self.program,
            "usr/bin/tool": ("/opt/Tool/tool",), "usr/share/icons/hicolor/64x64/apps/tool.png": "x",
            "usr/share/applications/tool.desktop": "[Desktop Entry]\nName=My Tool\nExec=/usr/bin/tool %U\nIcon=tool\n"})
        output = self.load(path)
        self.assertIn("tool 2.0-1 (opt/Tool/tool)", output)
        self.assertNotIn("missing", output)
        self.assertFalse(os.path.exists(self.dir + "/never"), "install scripts never run")
        self.assertTrue(os.path.exists(self.path("usr/lib/libshare.so.1")), "library found in the repositories")
        self.assertEqual(os.readlink(self.program_file("tool", "usr/bin/tool")), "../../opt/Tool/tool")
        with open(programs.menu_file("tool"), encoding="utf-8") as f:
            menu = f.read()
        self.assertIn("Name=My Tool (x86)\n", menu)
        self.assertIn('run tool %U\n', menu)
        self.assertIn("files/usr/share/icons/hicolor/64x64/apps/tool.png\n", menu)
        self.assertEqual(self.run_program("tool")[0], 7)
        self.assertIn("crashed", self.run_program("tool", "crash")[1])

        settings = os.path.join(self.data, "armistizio/programs/tool/config/mine")
        with open(settings, "w", encoding="utf-8"):
            pass
        self.assertIn("It replaces version 2.0-1", self.load(path))
        self.assertTrue(os.path.exists(settings), "data kept when importing again")
        self.do("install", name="two")
        self.do("remove", name="two")
        self.assertEqual(self.run_program("tool")[0], 7, "its libraries stay when another program goes")
        self.do("update")
        self.assertEqual(self.run_program("tool")[0], 7)
        self.do("remove", name="tool")
        self.assertEqual(self.env().state, {"packages": {}, "programs": {}})
        self.assertEqual(os.listdir(os.path.join(self.data, "armistizio/programs")), [])
        self.assertFalse(os.path.exists(programs.menu_file("tool")))
        with self.assertRaisesRegex(Error, "already for ARM"):
            self.load(self.deb("arm", {"usr/bin/arm": "x"}, "arm64"))

    def test_import_archive(self):
        files = {"Tool-1.2/tool": self.program, "Tool-1.2/lib/libshare.so.1": self.library}
        output = self.load(self.tar("Tool-1.2-linux-x64.tar.zst", files))
        self.assertIn("tool 1.2 (Tool-1.2/tool)", output)
        self.assertEqual(self.env().state["packages"], {}, "it brings its library")
        self.assertEqual(self.run_program("tool")[0], 7)
        self.assertTrue(os.path.exists(programs.menu_file("tool")), "menu entry also without one of its own")
        self.packages["tool"] = self.packages["one"]
        self.assertIn("folder", self.load(self.tree(files), name="folder"))
        # A program of the repositories with the same name is not replaced.
        self.do("install", name="one")
        self.assertIn("one-file is installed", self.load(self.tar("one-3.0.tar.gz", files)))
        self.assertIn("one", self.env().programs)

        several = self.tar("many.tar.gz", {"a": self.program, "b": self.program, "x.so": self.library})
        with self.assertRaisesRegex(Error, "--executable"), mock.patch("sys.stdin", io.StringIO()):
            self.load(several)
        self.assertNotIn("many", self.env().programs)
        self.assertIn("(b)", self.load(several, executable="b"))
        with mock.patch.dict(os.environ, {"ARMISTIZIO_FRONTEND": "1"}), mock.patch("sys.stdin", io.StringIO("2\n")):
            self.assertIn("\x1fchoose\t", self.load(several))

    @unittest.skipUnless(shutil.which("mksquashfs"), "needs squashfs-tools")
    def test_import_appimage(self):
        folder = self.tree({
            "AppRun": "#!/bin/sh\ntouch never\n", "usr/bin/my-tool": self.program, "usr/bin/other": self.program,
            "tool.desktop": "[Desktop Entry]\nName=My Tool\nExec=AppRun %F\nIcon=tool\n", "tool.png": "x"})
        image = os.path.join(self.dir, "image")
        sh("mksquashfs", folder, image, "-quiet", "-no-progress", "-comp", "zstd")
        runtime = bytearray(self.program)
        runtime[8:11] = b"AI\x02"
        path = os.path.join(self.dir, "My_Tool-4.5-x86_64.AppImage")
        with open(image, "rb") as f, open(path, "wb") as out:
            out.write(runtime + f.read())
        self.assertIn("my_tool 4.5 (usr/bin/my-tool)", self.load(path))
        with open(programs.menu_file("my_tool"), encoding="utf-8") as f:
            self.assertIn("files/tool.png\n", f.read())
        self.assertEqual(self.run_program("my_tool")[0], 7)
        with open(path, "r+b") as f:
            f.truncate(os.path.getsize(path) - 4096)
        with self.assertRaisesRegex(Error, "damaged"):
            self.load(path)
        self.assertEqual(self.run_program("my_tool")[0], 7, "the old one still works")

    def appimage(self, name, files):
        image = os.path.join(self.dir, "image")
        sh("mksquashfs", self.tree(files), image, "-quiet", "-no-progress", "-noappend", "-comp", "zstd")
        path = os.path.join(self.dir, name)
        with open(image, "rb") as f, open(path, "wb") as out:
            out.write(self.program[:8] + b"AI\x02" + self.program[11:] + f.read())
        os.chmod(path, 0o755)
        return path

    def open_file(self, path, *args):
        """(exit status, what was imported, messages) of "armistizio open"."""
        with (contextlib.redirect_stdout(io.StringIO()) as output, contextlib.redirect_stderr(io.StringIO()) as errors,
              mock.patch.object(cli, "command_path", lambda: "/x/armistizio"), mock.patch("shutil.which", self.which)):
            code = cli.open_(self.env(), self.app, types.SimpleNamespace(file=path, args=list(args)))
        return code, output.getvalue(), errors.getvalue()

    @staticmethod
    def which(name, _real=shutil.which, **options):
        return None if name == "notify-send" else _real(name, **options)

    @unittest.skipUnless(shutil.which("mksquashfs"), "needs squashfs-tools")
    def test_open(self):
        path = self.appimage("Tool-1.0.AppImage", {"usr/bin/tool": self.program})
        code, output, errors = self.open_file(path)
        self.assertEqual(code, 7, errors)
        self.assertIn("tool 1.0", output)
        self.assertIn("only the first time", errors)
        code, output, errors = self.open_file(path, "crash")
        self.assertEqual((output, "crashed" in errors), ("", True), "not imported again, arguments passed")
        self.appimage("Tool-1.0.AppImage", {"usr/bin/tool": self.program, "new": "x"})
        self.assertIn("It replaces", self.open_file(path)[1])
        self.assertTrue(os.path.exists(self.program_file("tool", "new")))
        self.assertEqual(list(self.env().programs), ["tool"])
        for wrong in ("/absent", self.top + "/p.c"):
            self.assertEqual(self.open_file(wrong)[0], 1)

    def test_started_by_program(self):
        """An x86 program that starts an AppImage: ARMistizio gets it, with the
        environment of the desktop. Other files are started as always."""
        sys.path.insert(0, os.path.join(REPO, "tools"))
        import build
        with open(self.dir + "/c.c", "w", encoding="utf-8") as f:
            f.write("int execv(const char *p, char **a) { return 0; }\n")
        sh(*CLANG, "-shared", "-fPIC", "-Wl,-soname,libc.so.6", "-o", self.dir + "/libc.so.6", self.dir + "/c.c")
        with open(self.dir + "/e.c", "w", encoding="utf-8") as f:
            f.write("""extern int execv(const char *, char **);
__attribute__((naked)) void _start(void) { __asm__("mov %rsp, %rdi\\nand $-16, %rsp\\ncall go"); }
void go(char **stack) { execv(stack[2], stack + 2); __asm__ volatile("syscall" : : "a"(231L), "D"(9L)); }
""")
        sh(*CLANG, "-pie", "-fPIE", "-Wl,-dynamic-linker,/lib64/ld-linux-x86-64.so.2",
           "-o", self.dir + "/e", self.dir + "/e.c", self.dir + "/libc.so.6")
        os.mkdir(self.app + "/fixes")
        sh(*build.CLANG, "-o", self.app + "/fixes/libexecfix.so", os.path.join(REPO, "fixes/execfix.c"))
        with open(self.app + "/pacts/programs/launcher.toml", "w", encoding="utf-8") as f:
            f.write('preload = ["libexecfix.so"]\n[env]\nPYTHONHOME = "{root}/usr"\nGI_TYPELIB_PATH = "{root}/x"\n')
        with open(self.dir + "/e", "rb") as f:
            self.load(self.tar("launcher.tar.gz", {"launcher": f.read()}))
        report = self.dir + "/report"
        for name in ("command", "other"):
            with open(os.path.join(self.dir, name), "w", encoding="utf-8") as f:
                f.write(f'#!/bin/sh\nprintf "%s\\n" "$0" "$@" "$XDG_DATA_HOME" > "{report}"\n'
                        f'printf %s "$ARMISTIZIO_SESSION" > "{report}.session"\n'
                        f'echo "$PYTHONHOME,$GI_TYPELIB_PATH,$ARMISTIZIO_PROGRAM" > "{report}.python"\n')
            os.chmod(os.path.join(self.dir, name), 0o755)
        # A helper with a fixed path, only in the x86 environment.
        helper = "/usr/lib/webkit-test/helper"
        root = os.path.join(self.data, "armistizio/x86/root")
        os.makedirs(os.path.dirname(root + helper), exist_ok=True)
        shutil.copy(self.dir + "/other", root + helper)
        image = os.path.join(self.dir, "x.AppImage")
        with open(image, "wb") as f:
            f.write(self.program[:8] + b"AI\x02" + self.program[11:])
        inside = os.path.join(self.data, "armistizio/programs/launcher/data")
        with mock.patch("sys.argv", [self.dir + "/command"]):
            for file, expected in ((image, [self.dir + "/command", "open", image, "a b", inside]),
                                   (helper, [root + helper, "a b", inside]),
                                   (self.dir + "/other", [self.dir + "/other", "a b", inside])):
                self.assertEqual(self.run_program("launcher", file, "a b")[0], 0)
                with open(report, encoding="utf-8") as f:
                    self.assertEqual(f.read().splitlines(), expected)
                with open(report + ".python", encoding="utf-8") as f:  # meant for the x86 Python only
                    self.assertEqual(f.read(), ",,launcher\n")
        with open(report + ".session", encoding="utf-8") as f:
            saved = f.read()
        with mock.patch.dict(os.environ, {"ARMISTIZIO_SESSION": saved, "XDG_DATA_HOME": inside, "BOX64_NOBANNER": "1"}):
            programs.restore_session()
            self.assertEqual(os.environ["XDG_DATA_HOME"], self.data)
            self.assertNotIn("BOX64_NOBANNER", os.environ)
            self.assertNotIn("ARMISTIZIO_SESSION", os.environ)

    def test_zenity(self):
        """The options of rfd, given to a KDialog that writes down its own."""
        folder = os.path.join(self.dir, "bin")
        os.mkdir(folder)
        with open(folder + "/kdialog", "w", encoding="utf-8") as f:
            f.write(f'#!/bin/sh\nprintf "%s\\n" "$@" > {self.dir}/said\nprintf "$ANSWER"\nexit $CODE\n')
        os.chmod(folder + "/kdialog", 0o755)

        def ask(*args, answer="", code=0):
            result = subprocess.run([sys.executable, os.path.join(REPO, "fixes/zenity"), *args], capture_output=True, text=True,
                                    check=False, env={**os.environ, "PATH": folder + ":/usr/bin", "ANSWER": answer, "CODE": str(code)})
            with open(self.dir + "/said", encoding="utf-8") as f:
                return result.returncode, result.stdout, f.read().splitlines()

        self.assertEqual(ask("--file-selection", "--directory", "--title", "T", answer="/a b\\n"),
                         (0, "/a b\n", ["--title", "T", "--getexistingdirectory", self.dir]))
        self.assertEqual(ask("--file-selection", "--multiple", "--separator=|", "--file-filter", "Images | *.png *.jpg",
                             "--filename=/x", answer="/a\\n/b\\n"),
                         (0, "/a|/b\n", ["--multiple", "--separate-output", "--getopenfilename", "/x", "Images (*.png *.jpg)"]))
        self.assertEqual(ask("--file-selection", "--save", "--confirm-overwrite", code=1)[:2], (1, ""))
        self.assertEqual(ask("--question", "--text", "Q", "--ok-label", "Yes", "--extra-button", "No", code=1)[:2], (1, "No\n"))
        self.assertEqual(ask("--error", "--no-markup", "--text", "E")[2], ["--error", "E"])

    def test_import_refused(self):
        arm = bytearray(self.program)
        arm[18] = 183
        i386 = b"\x7fELF\x01\x01" + bytes(12) + b"\x03\x00"
        good = self.tar("good.tar.gz", {"p": self.program * 50})
        with open(good, "rb") as f:
            half = f.read()[:200]
        for name, content, text in (
                ("arm", bytes(arm), "already for ARM"), ("x.exe", b"MZ" + bytes(99), "Windows"),
                ("i386", i386, "another kind of processor"), ("text.deb", b"hello", "damaged"),
                ("mtree.tar", b"#mtree\n./x type=file contents=/etc/passwd\n", "damaged"),
                ("empty.AppImage", b"", "damaged"), ("half.tar.gz", half, "damaged"),
                ("single", self.program, "single program file")):
            path = os.path.join(self.dir, name)
            with open(path, "wb") as f:
                f.write(content)
            with self.subTest(name), self.assertRaisesRegex(Error, text):
                self.load(path)
        for content, text in ((bytes(arm), "already for ARM"), (b"MZ" + bytes(99), "Windows"), ("x", "no x86-64 program")):
            with self.subTest(text), self.assertRaisesRegex(Error, text):
                self.load(self.tar("inside.tar.gz", {"bin/p": content}))
        with self.assertRaisesRegex(Error, "cannot read"):
            self.load(self.dir + "/absent")
        self.assertEqual(self.env().state, {"packages": {}, "programs": {}})
        self.assertEqual(os.listdir(os.path.join(self.data, "armistizio/programs")), [])

    def installer(self, name, internal="", company="GOG.com", inno=True):
        path = os.path.join(self.dir, name)
        fields = {"CompanyName": company, "InternalName": internal, "ProductName": "Old - Game 2  ", "ProductVersion": "1.5 "}
        text = "VS_VERSION_INFO\0" + "".join(f"{k}\0\0{v}\0\0" for k, v in fields.items())
        with open(path, "wb") as f:
            f.write(b"MZ" + bytes(58) + b"\x40\0\0\0PE\0\0\x4c\x01" + bytes(30) + (b"Inno Setup Setup Data (5.5.0)" if inno else b"") + text.encode("utf-16le"))
        return path

    def test_windows_game(self):
        proton = os.path.join(self.dir, "Steam/steamapps/common/Proton 11.0 (ARM64)")
        os.makedirs(proton)
        with open(proton + "/version", "w", encoding="utf-8") as f:
            f.write("1770000000 proton-11")
        # In place of Proton: "installs" a game, or says how it was started.
        with open(proton + "/proton", "w", encoding="utf-8") as f:
            f.write("""#!/bin/bash
game="$STEAM_COMPAT_DATA_PATH/pfx/drive_c/Game"
if [[ $2 == *.exe && $3 == /VERYSILENT ]]; then
    [[ $2 == *broken* ]] && { echo no luck; exit 3; }
    mkdir -p "$game/Saves"; echo first >"$STEAM_COMPAT_DATA_PATH/pfx/system.reg"
    mkdir -p "$game/Bin"; echo MZ >"$game/Bin/GAME.EXE"; echo i >"$game/goggame-7.ico"
    echo '{"playTasks": [{"type": "FileTask", "path": "../../x.exe", "isPrimary": true},
        {"type": "FileTask", "path": "bin\\\\game.exe", "workingDir": "bin", "arguments": "-a \\"b c\\""}]}' >"$game/goggame-7.info"
elif [[ $2 == *app-*.exe ]]; then
    disk="$STEAM_COMPAT_DATA_PATH/pfx/drive_c"; mkdir -p "$disk/windows"; echo MZ >"$disk/windows/regedit.exe"
    [[ $2 == *app-none* ]] && exit 0
    mkdir -p "$disk/Program Files/An App"; cd "$disk/Program Files/An App"
    echo MZ >app.exe; echo MZ >unins000.exe; echo MZ >second.exe; ln -s /absent proton.exe
    [[ $2 == *app-link* ]] && printf 'L\0C:\\Program Files\\An App\\App.exe\0x' >"$disk/An App.lnk"
elif [[ $2 == *patch-none.exe ]]; then exit 0
elif [[ $2 == *patch-bad.exe ]]; then rm "$game/Bin/GAME.EXE"
elif [[ $2 == *patch*.exe ]]; then echo "$2" >>"$game/italian"; echo patched >"$STEAM_COMPAT_DATA_PATH/pfx/system.reg"
else
    echo "$PWD|$*|$FEX_X87REDUCEDPRECISION|$PYTHONHOME|$ARMISTIZIO_PROGRAM"
fi
""")
        os.chmod(proton + "/proton", 0o755)
        good = self.installer("setup_old.exe")
        with mock.patch.object(runners, "STEAM", (self.dir + "/Steam",)), mock.patch.object(windows, "SHIMS", ("/absent",)), \
                mock.patch.dict(os.environ, {"PYTHONHOME": "/x"}):
            for path, text in ((self.installer("galaxy.exe", "GOG Galaxy - Game Installer.exe", inno=False), "offline installer"),
                               (self.installer("setup_broken.exe"), "status 3")):
                with self.subTest(path), self.assertRaisesRegex(Error, text):
                    self.load(path)
            self.assertEqual(self.env().programs, {})
            said = self.load(good)
            self.assertIn("There is no pact", said)
            self.assertNotIn("GOG", said)
            env = self.env()
            game = env.programs["old-game-2"]
            self.assertEqual(game["proton"], "steam")
            self.assertEqual((game["title"], game["version"], game["executable"], game["directory"], game["arguments"]),
                             ("Old - Game 2", "1.5", "Bin/GAME.EXE", "Bin", ["-a", "b c"]))
            with open(programs.menu_file("old-game-2"), encoding="utf-8") as f:
                menu = f.read()
            self.assertIn("Name=Old - Game 2", menu)
            self.assertIn("goggame-7.ico", menu)
            self.assertEqual(programs.run(env, self.app, "old-game-2", ["-z"]), 0)
            with open(os.path.join(programs.folder(env, "old-game-2"), "log.txt"), encoding="utf-8") as f:
                log = f.read()
            self.assertIn("/drive_c/Game/Bin|waitforexitandrun C:\\Game\\Bin\\GAME.EXE -a b c -z|0||old-game-2", log)
            self.patch_game()
            self.windows_program()
            with self.assertRaisesRegex(Error, "already installed"):  # its saves are never replaced
                self.load(good)
            with self.assertRaisesRegex(Error, "saves"):
                cli.remove(env, self.app, types.SimpleNamespace(name="old-game-2", yes=True, keep_data=True))
            cli.remove(env, self.app, types.SimpleNamespace(name="old-game-2", yes=True, keep_data=False))
            self.assertFalse(os.path.exists(programs.folder(env, "old-game-2")))
            self.assertFalse(os.path.exists(programs.menu_file("old-game-2")))

    def windows_program(self):
        """Any other installer: the program to start is found among what it installed."""
        with self.assertRaisesRegex(Error, "installed nothing"):
            self.load(self.installer("app-none.exe", company="Someone"), name="none")
        with self.assertRaisesRegex(Error, "choose one"), mock.patch.object(sys, "stdin", io.StringIO()):
            self.load(self.installer("app-two.exe", company="Someone"), name="two")
        self.assertEqual(list(self.env().programs), ["old-game-2"])
        said = self.load(self.installer("app-link.exe", company="Someone"), name="app")
        self.assertIn("A Windows program is about", said)
        self.assertIn("Open a program in this environment", said)  # a game is installed
        env = self.env()
        self.assertEqual((env.programs["app"]["executable"], programs.is_game(env, "app")), ("Program Files/An App/app.exe", False))
        self.load(self.installer("app-two.exe", company="Someone"), name="two", executable="SECOND.exe")
        self.assertEqual(self.env().programs["two"]["executable"], "Program Files/An App/second.exe")
        self.load(self.installer("app-none.exe", company="Someone", inno=False), name="alone")
        self.assertEqual(self.env().programs["alone"]["executable"], "Program/app-none.exe")
        env = self.env()
        self.assertEqual(programs.run(env, self.app, "app", [self.dir + "/app-two.exe", "-x"]), 0)
        with open(os.path.join(programs.folder(env, "app"), "log.txt"), encoding="utf-8") as f:
            self.assertIn("drive_c/Program Files/An App|waitforexitandrun C:\\Program Files\\An App\\app.exe Z:"
                          + self.dir.replace("/", "\\") + "\\app-two.exe -x|", f.read())
        # Also for programs that are not games: their whole disk C: is copied.
        settings.write("copy_first", True)
        disk = programs.base_of(env, "app")
        for options in ({"file": self.dir + "/app-none.exe"}, {"file": None, "undo": True}):
            with contextlib.redirect_stdout(io.StringIO()):
                cli.inside(self.env(), self.app, types.SimpleNamespace(**{"name": "app", "undo": False, "drop": False, "prepare": False, "yes": True, **options}))
            self.assertTrue(os.path.isfile(os.path.join(disk, "Program Files/An App/app.exe")))
        settings.write("copy_first", False)
        for name in ("app", "two", "alone"):
            cli.remove(self.env(), self.app, types.SimpleNamespace(name=name, yes=True, keep_data=False))

    def test_scale(self):
        with mock.patch.object(screen, "dpi", lambda: 192), mock.patch.object(runners, "folder", lambda: self.dir + "/new/runners"):
            self.assertEqual(settings.windows_dpi(), 192)
            settings.write("windows_scale", 150)
            self.assertEqual(settings.windows_dpi(), 144)
            for wrong in ('{"windows_scale": 7}', "[]", "{"):
                with open(settings.path(), "w", encoding="utf-8") as f:
                    f.write(wrong)
                self.assertEqual(settings.windows_dpi(), 192)

    def test_dpi(self):
        os.mkdir(self.dir + "/pfx")
        registry = self.dir + "/pfx/user.reg"
        head, after = '[Control Panel\\\\Desktop] 17\n#time=1\n', '\n[Fonts] 17\n"LogPixels"=dword:00000060\n'
        for before, wanted in ((head + '"A"="0"\n"LogPixels"=dword:00000060\n"Z"="1"\n' + after, head + '"LogPixels"=dword:000000c0\n"A"="0"\n"Z"="1"\n' + after),
                               (head + '"A"="0"\n' + after, head + '"LogPixels"=dword:000000c0\n"A"="0"\n' + after),
                               (after, after + '\n[Control Panel\\\\Desktop]\n"LogPixels"=dword:000000c0\n')):
            with open(registry, "w", encoding="utf-8") as f:
                f.write(before)
            for _time in range(2):  # the second time nothing changes
                with mock.patch.object(windows, "settle"):
                    windows.set_dpi("x", self.dir, 192)
                with open(registry, encoding="utf-8") as f:
                    self.assertEqual(f.read(), wanted)

    def patch_game(self):
        """Other programs in the environment of the game: with and without a copy."""
        name, inside = "old-game-2", os.path.join(programs.base_of(self.env(), "old-game-2"), "")
        own = programs.folder(self.env(), name)
        pact, registry = os.path.join(self.app, "pacts/programs/old-game-2.toml"), own + "/proton/pfx/system.reg"

        def content(path):
            with open(path, encoding="utf-8") as f:
                return f.read()

        def call(file=None, yes=True, **options):
            args = types.SimpleNamespace(**{"name": name, "file": file, "undo": False, "drop": False, "prepare": False, "yes": yes, **options})
            with contextlib.redirect_stdout(io.StringIO()) as said:
                cli.inside(self.env(), self.app, args)
            return said.getvalue()

        def exe(file):
            return self.installer(file, company="Someone", inno=False)

        editor = exe("patch1.exe")
        with self.assertRaisesRegex(Error, "no terminal"), mock.patch.object(sys, "stdin", io.StringIO()):
            call(editor, yes=False)
        self.assertNotIn("tools", self.env().programs[name])
        self.assertIn("No copy is made", call(editor, prepare=True))
        self.assertFalse(os.path.exists(inside + "italian"))
        self.assertEqual(call(editor, yes=False), "")  # known: no more questions
        self.assertEqual(content(inside + "italian"), editor + "\n")
        self.assertFalse(os.path.exists(own + "/unpatched"))
        with self.assertRaisesRegex(Error, "no copy"):
            call(undo=True)
        os.remove(inside + "italian")
        with open(registry, "w", encoding="utf-8") as f:
            f.write("first\n")

        settings.write("copy_first", True)
        self.assertIn("copied first", call(editor))
        self.assertIn("already a copy", call(exe("patch2.exe")))
        with self.assertRaisesRegex(Error, "removed the program"):
            call(exe("patch-bad.exe"))
        program = self.env().programs[name]
        self.assertEqual(program["patches"], ["patch1.exe", "patch2.exe", "patch-bad.exe"])
        self.assertEqual([os.path.basename(t[0]) for t in program["tools"]], ["patch-bad.exe", "patch2.exe", "patch1.exe"])
        self.assertEqual((len(content(inside + "italian").splitlines()), content(registry)), (2, "patched\n"))
        with open(inside + "Saves/new", "w", encoding="utf-8") as f:
            f.write("progress")
        with open(pact, "w", encoding="utf-8") as f:
            f.write('saves = ["saves"]\n')
        call(undo=True)
        os.remove(pact)
        self.assertFalse(os.path.exists(inside + "italian"))
        self.assertTrue(os.path.isfile(inside + "Bin/GAME.EXE"))
        self.assertEqual((content(registry), content(inside + "Saves/new")), ("first\n", "progress"))
        self.assertNotIn("patches", self.env().programs[name])
        self.assertFalse(os.path.exists(own + "/unpatched"))
        call(editor)
        self.assertIn("Copy deleted", call(drop=True))
        self.assertFalse(os.path.exists(own + "/unpatched"))
        self.assertTrue(os.path.exists(inside + "italian"))
        settings.write("copy_first", False)

    def test_screen(self):
        for shape, size in (((2400, 1920), (640, 512)), ((1920, 1080), (853, 480)), ((1600, 1200), (640, 480)), (None, (640, 480))):
            self.assertEqual(screen.around(640, 480, shape), size)
        # Without a Wayland desktop, or without the setting: as before.
        with mock.patch.dict(os.environ), screen.dedicated(None) as none:
            os.environ.pop("WAYLAND_DISPLAY", None)
            self.assertIsNone(none)
            with screen.dedicated("640x480") as display:
                self.assertIsNone(display)
        # In place of Xwayland: says its number, and has to be ended.
        fake = os.path.join(self.dir, "bin")
        os.mkdir(fake)
        with open(fake + "/Xwayland", "w", encoding="utf-8") as f:
            f.write(f'#!/bin/bash\necho "$*" >{self.dir!r}/said; echo 77 >&$2; exec sleep 60\n')
        os.chmod(fake + "/Xwayland", 0o755)
        with mock.patch.dict(os.environ, {"WAYLAND_DISPLAY": "x", "PATH": fake + ":" + os.environ["PATH"]}), \
                mock.patch.object(screen, "size_of_screen", lambda: (2400, 1920)), mock.patch.object(screen, "center"):
            begin = time.monotonic()
            with screen.dedicated("640x480") as display:
                self.assertEqual(display, ":77")
            self.assertLess(time.monotonic() - begin, 10)
        with open(self.dir + "/said", encoding="utf-8") as f:
            self.assertIn("-geometry 640x512 -fullscreen", f.read())
        pact = {"desktop": None, "fullscreen": "640x480", "args": []}
        program = {"executable": "A.exe", "arguments": []}
        self.assertIn("/desktop=g,640x480", windows.command(program, "g", pact, [], ":77"))
        self.assertNotIn("explorer.exe", windows.command(program, "g", pact, []))

    def test_runner(self):
        import hashlib
        archive = os.path.join(self.dir, "ge.tar.gz")
        script = "#!/bin/bash\n[[ $3 == /VERYSILENT ]] && mkdir -p \"$STEAM_COMPAT_DATA_PATH/pfx/drive_c/Game\"\nexit 9\n"
        with tarfile.open(archive, "w:gz") as tar:
            item = tarfile.TarInfo("GE-Test/proton")
            item.size, item.mode = len(script), 0o755
            tar.addfile(item, io.BytesIO(script.encode()))
        with open(archive, "rb") as f:
            data = f.read()
        ge = {"name": "GE-Test", "folder": "GE-Test", "url": "file://" + archive, "size": len(data), "unpacked": 1,
              "sha512": hashlib.sha512(data).hexdigest()}

        def runner(action, name=None):
            return cli.runner(self.env(), self.app, types.SimpleNamespace(action=action, name=name, yes=True))

        with mock.patch.object(runners, "STEAM", ()):
            with mock.patch.object(runners, "GE", {**ge, "sha512": "0"}), self.assertRaisesRegex(Error, "checksum"):
                runner("install")
            self.assertEqual((os.listdir(runners.folder()), runners.protons()), ([], {}))
            with mock.patch.object(runners, "GE", ge):
                # The first game brings the runner with it, also when the game then fails.
                with self.assertRaisesRegex(Error, "status 9"):
                    self.load(self.installer("setup_old.exe"))
                self.assertEqual(list(runners.protons()), ["GE-Test"])
                self.assertEqual(os.listdir(runners.folder()), ["GE-Test"])
                runner("install")
                env = self.env()
                env.programs["g"] = {"runner": "proton", "proton": "GE-Test", "title": "A Game"}
                env.save()
                with self.assertRaisesRegex(Error, "A Game"):
                    runner("remove")
                del env.programs["g"]
                env.save()
                with self.assertRaisesRegex(Error, "not installed"):
                    runner("remove", "../x86")
                runner("remove")
                self.assertEqual(os.listdir(runners.folder()), [])
            with self.assertRaisesRegex(Error, "install it again"):
                windows.environment("GE-Test", self.dir, {})

    def test_import_hostile(self):
        outside = os.path.join(self.dir, "outside")
        os.mkdir(outside)
        with open(outside + "/secret", "w", encoding="utf-8") as f:
            f.write("x")
        files = {"p": self.program, "absolute": (outside + "/secret",), "relative": ("../" * 12 + outside[1:],),
                 "a": ("b",), "b": ("../../..",), "loop": ("loop",)}
        self.load(self.tar("evil.tar.gz", files))
        base = os.path.realpath(self.program_file("evil"))
        for folder, folders, names in os.walk(base):
            for name in folders + names:
                self.assertTrue(os.path.realpath(os.path.join(folder, name)).startswith(base + "/"), name)
        path = os.path.join(self.dir, "worse.tar")
        with tarfile.open(path, "w") as tar:
            for name, link in (("p", None), ("d", outside), ("d/bad", None), ("../../../../../outside/bad", None)):
                item = tarfile.TarInfo(name)
                if link:
                    item.type, item.linkname = tarfile.SYMTYPE, link
                    tar.addfile(item)
                else:
                    item.size, item.mode = len(self.program), 0o4755
                    tar.addfile(item, io.BytesIO(self.program))
        with contextlib.suppress(Error):
            self.load(path)
        self.assertEqual(os.listdir(outside), ["secret"])
        for name in ("../../x", "/", "..", "a b;c"):
            self.assertRegex(imports.identifier(name), r"^[a-z0-9][a-z0-9+_.-]*$")

    def test_names(self):
        for file, name, version in (("artcraft-launcher-0.21.3-linux-x86_64.AppImage", "artcraft-launcher", "0.21.3"),
                                    ("Obsidian-1.8.10.AppImage", "obsidian", "1.8.10"), ("tool.tar.xz", "tool", "?"),
                                    ("VSCode-linux-x64.tar.gz", "vscode", "?"), ("blender-4.2-linux-x64.tar.xz", "blender", "4.2")):
            target, work = tempfile.mkdtemp(dir=self.dir), tempfile.mkdtemp(dir=self.dir)
            with mock.patch.object(imports, "_bsdtar"):
                self.assertEqual(imports.unpack("archive", "/x/" + file, target, work), {"name": name, "version": version})

    def test_stop(self):
        with open(self.dir + "/s.c", "w", encoding="utf-8") as f:
            f.write('__attribute__((naked)) void _start(void) { __asm__("1: mov $34, %eax\\nsyscall\\njmp 1b"); }\n')
        sh(*CLANG, "-static-pie", "-fPIE", "-o", self.dir + "/s", self.dir + "/s.c")
        with open(self.dir + "/s", "rb") as f:
            self.load(self.tar("sleeper.tar.gz", {"sleeper": f.read()}))
        with self.assertRaisesRegex(Error, "not running"):
            self.do("stop", name="sleeper", force=False)
        for force in (False, True):
            thread = threading.Thread(target=self.run_program, args=("sleeper",))
            thread.start()
            end = time.monotonic() + 10
            while "sleeper" not in programs.processes(self.env()) and time.monotonic() < end:
                time.sleep(0.05)
            with self.assertRaisesRegex(Error, "is running"):
                self.do("remove", name="sleeper")
            self.do("stop", name="sleeper", force=force)
            thread.join(10)
            self.assertFalse(thread.is_alive())

    def test_missing_requirements(self):
        real = shutil.which
        without = lambda *names: mock.patch("shutil.which", lambda n, *a, **k: None if n in names else real(n))  # noqa: E731
        output = io.StringIO()
        fixes = mock.patch.object(doctor, "FIXES", ())
        with fixes, without("unsquashfs"), contextlib.redirect_stdout(output):
            self.assertEqual(doctor.doctor(self.app), 0, "an optional feature is not a failure")
        self.assertIn("squashfs-tools: needed to import AppImage files", output.getvalue())
        self.assertRegex(output.getvalue(), r"(?m)^sudo pacman -S --needed .*squashfs-tools$")
        with fixes, without("gpg", "gpgv", "box64"), contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(doctor.doctor(self.app), 1)
        self.assertIn("gnupg", output.getvalue())
        self.assertIn("ArchDroid", output.getvalue())
        self.assertEqual(doctor.install_command(["gpg", "gpgv"]), "sudo pacman -S --needed gnupg")
        path = os.path.join(self.dir, "x.AppImage")
        with open(path, "wb") as f:
            f.write(self.program[:8] + b"AI\x02" + self.program[11:] + b"hsqs" + bytes(99))
        with mock.patch.dict(os.environ, {"PATH": self.dir}), self.assertRaisesRegex(Error, "sudo pacman -S --needed squashfs-tools$"):
            imports._appimage(path, self.dir, "x")

    def test_language(self):
        for locale, language in (({"LC_ALL": "it_IT.UTF-8"}, "it"), ({"LC_ALL": "", "LANG": "it_IT"}, "it"),
                                 ({"LC_ALL": "C.UTF-8", "LANGUAGE": "it"}, "en"), ({"LC_ALL": "de_DE", "LANGUAGE": ""}, "en")):
            with mock.patch.dict(os.environ, locale):
                self.assertEqual(i18n._("{name} is not running", name="x"),
                                 "x non è in esecuzione" if language == "it" else "x is not running")
        for english, italian in i18n.ITALIAN.items():
            self.assertEqual(set(re.findall(r"{\w+}", english)), set(re.findall(r"{\w+}", italian)), english)

    def test_elf(self):
        self.assertEqual(elf.machine(self.top + "/p"), elf.X86_64)
        self.assertEqual(elf.needed(self.top + "/p"), ["libshare.so.1"])
        broken = os.path.join(self.dir, "broken")
        for size in range(0, 600, 7):
            with open(broken, "wb") as f:
                f.write(self.program[:size])
            self.assertEqual(elf.needed(broken), [])


def run_all():
    """Every test in its own process, a few at a time: each has its own folders."""
    names = unittest.TestLoader().getTestCaseNames(Core)
    waiting, active, failed = list(names), {}, []
    while waiting or active:
        while waiting and len(active) < min(6, os.cpu_count() or 1):
            name = waiting.pop(0)
            active[name] = subprocess.Popen([sys.executable, __file__, "Core." + name], stdin=subprocess.DEVNULL,
                                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        name, process = next(iter(active.items()))
        output = process.communicate()[0]
        del active[name]
        skipped = " (skipped)" if "skipped=" in output else ""
        print(f"{'FAIL' if process.returncode else 'ok  '} {name}{skipped}", flush=True)
        if process.returncode:
            failed.append(name)
            print(output)
    print(f"{len(names)} tests, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    if len(sys.argv) == 1:
        sys.exit(run_all())
    unittest.main()
