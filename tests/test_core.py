# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests of the x86 environment and of the commands, without network: a small
signed repository is made in a temporary folder. Needs pacman (repo-add),
fakeroot, gpg, bsdtar, clang, lld and box64."""

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import types
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(REPO, "src"))

from armistizio import cli, elf, programs  # noqa: E402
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
        shutil.copytree(os.path.join(REPO, "recipes"), self.app + "/recipes")
        with open(self.app + "/recipes/default.toml", "w", encoding="utf-8") as f:
            f.write('skip_packages = ["system"]\n[env]\nBOX64_LD_LIBRARY_PATH = "{root}/usr/lib"\n')
        patch = mock.patch.dict(os.environ, {"XDG_DATA_HOME": self.data, "HOME": self.dir})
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
        for name, text in (("share", "no program"), ("script", "is a script for sh"), ("nothing", "not found")):
            with self.subTest(name), self.assertRaisesRegex(Error, text):
                self.do("install", name=name)
            self.assertEqual(self.env().state["packages"], {})
        for name in ("--root", "../x", "a b", ""):
            with self.subTest(name), self.assertRaisesRegex(Error, "not a package name"):
                self.do("install", name=name)

    def test_recipes(self):
        with open(self.app + "/recipes/tags/shared.toml", "w", encoding="utf-8") as f:
            f.write('preload = ["b.so"]\n[match]\nlibraries = ["libshare.so.1"]\n[env]\nA = "tag"\nB = "tag"\n')
        with open(self.app + "/recipes/tags/other.toml", "w", encoding="utf-8") as f:
            f.write('[match]\nlibraries = ["libother.so"]\n[env]\nC = "other"\n')
        with open(self.app + "/recipes/programs/one.toml", "w", encoding="utf-8") as f:
            f.write('packages = ["extra"]\npreload = ["c.so"]\n[env]\nB = "program {root}"\n')
        with open(self.app + "/recipes/programs/two.toml", "w", encoding="utf-8") as f:
            f.write('tags = ["other"]\n')
        self.packages["extra"] = ("1-1", {"usr/lib/extra": "x"}, [])
        self.publish()
        self.assertIn("default, shared", self.do("install", name="one"))
        self.assertIn("default, other, shared", self.do("install", name="two"))
        self.assertTrue(os.path.exists(self.path("usr/lib/extra")), "extra package of the recipe")
        one = programs.recipe_of(self.env(), self.app, "one")
        self.assertEqual((one["tags"], one["preload"]), (["shared"], ["b.so", "c.so"]))
        variables = programs.environment_of(self.env(), self.app, "one", one)
        self.assertEqual((variables["A"], variables["B"]), ("tag", "program " + self.env().root))
        self.assertNotIn("C", variables)
        env = self.env()  # as installed by version 0.2
        del env.programs["one"]["libraries"]
        self.assertEqual(programs.recipe_of(env, self.app, "one")["tags"], ["shared"])
        self.do("remove", name="one")
        self.assertFalse(os.path.exists(self.path("usr/lib/extra")))

    def test_shipped_recipes(self):
        recipes = os.path.join(REPO, "recipes")
        names = [f[:-5] for f in os.listdir(recipes + "/programs")]
        libraries = ["libgtk-3.so.0", "libQt6Core.so.6"]
        with open(os.path.join(REPO, "tools/build.py"), encoding="utf-8") as f:
            build = f.read()
        for name in names:
            found = programs.load_recipe(REPO, name, libraries)
            self.assertEqual(found["tags"], ["gtk3", "qt6"])
            for library in found["preload"]:
                self.assertIn(f'"{library}"', build)
            for fix in found["fix"]:
                self.assertEqual(set(fix), {"symptom", "cause", "solution"})

    def test_missing_library(self):
        self.packages["one"] = ("1-1", self.files("one"), [])
        self.publish()
        self.assertIn("may be missing: libshare.so.1", self.do("install", name="one"))

    def test_elf(self):
        self.assertEqual(elf.machine(self.top + "/p"), elf.X86_64)
        self.assertEqual(elf.needed(self.top + "/p"), ["libshare.so.1"])
        broken = os.path.join(self.dir, "broken")
        for size in range(0, 600, 7):
            with open(broken, "wb") as f:
                f.write(self.program[:size])
            self.assertEqual(elf.needed(broken), [])


if __name__ == "__main__":
    unittest.main()
