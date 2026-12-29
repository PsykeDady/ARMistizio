# SPDX-License-Identifier: GPL-3.0-or-later
"""Window of ARMistizio (PySide6 and Kirigami).

Changes are made by the same command used in a terminal, run as a child
process: the window only shows its messages and answers its questions (ui.py).
"""

import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

from PySide6.QtCore import Property, QObject, QProcess, QProcessEnvironment, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QIcon
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication

from . import doctor, pacts, programs, runners, screen, settings
from .environment import Environment, Error
from .i18n import _
from .ui import MARK

LOG_SHOWN = 64 << 10
# box64 needs some seconds before the program shows a window.
STARTING = 8


class Backend(QObject):
    changed = Signal()
    workChanged = Signal()
    resultsChanged = Signal()
    runnersChanged = Signal()
    pactsChanged = Signal()
    scaleChanged = Signal()
    copyFirstChanged = Signal()
    confirmRequested = Signal(str, str)         # question, details
    choiceRequested = Signal(str, list)         # question, options
    finished = Signal(bool, str)                # success, text
    installed = Signal()
    message = Signal(str, str)                  # title, text
    forceRequested = Signal(str, str)           # program, question

    def __init__(self, env, app_dir, command):
        super().__init__()
        self.env, self.app_dir, self.command = env, app_dir, command
        self._programs, self._results, self._pacts = [], [], None
        self._work = self._status = self._output = self._buffer = ""
        self._progress = -1.0
        self._kind = ""
        self.process = self.tool = None
        self.started = {}   # program: (process, its messages, start time)
        self.stopping = {}  # program: when to offer to end it
        self.running = {}
        self.timer = QTimer(self, interval=2000)
        self.timer.timeout.connect(self.poll)
        self.timer.start()
        self.reload()

    # --- what the window shows ---------------------------------------------

    def read_runners(self):
        """The runners for the Settings page."""
        box64 = shutil.which(programs.RUNNER)
        found = [{"id": "box64", "title": "box64", "installed": bool(box64), "action": "",
                  "text": _("Runs Linux programs for PC.") + " " + (_("Installed in the system.") if box64 else doctor.box64_advice())}]
        ge, here = runners.GE, runners.own()
        for name in {ge["folder"]: None, **here}:
            used = [programs.title_of(self.env, n) for n in runners.users(self.env, name)]
            text = _("Runs Windows programs and games.") + " "
            if used:
                text += _("Used by: {games}", games=", ".join(used))
            elif name in here:
                text += _("No program uses it.")
            else:
                text += _("{size} to download, {unpacked} on disk.", size=f"{ge['size'] >> 20} MB", unpacked=f"{ge['unpacked'] / (1 << 30):.1f} GB")
            found.append({"id": name, "title": ge["name"] if name == ge["folder"] else name, "installed": name in here,
                          "action": "" if used else "remove" if name in here else "install", "text": text})
        if runners.of_steam():
            found.append({"id": "steam", "title": "Proton (Steam)", "installed": True, "action": "",
                          "text": _("Runs Windows programs and games.") + " " + _("Managed by Steam; used for new programs only without GE-Proton.")})
        return found

    def read_pacts(self):
        if self._pacts is None:
            sections = {"program": _("Programs and games"), "tag": _("Tags: shared by several programs"),
                        "runner": _("Runners: for every program")}
            self._pacts = [{**pact, "section": sections[pact["kind"]], "text": self.pact_text(pact)}
                           for pact in pacts.catalogue(self.env, self.app_dir)]
        return self._pacts

    def read_scales(self):
        """The sizes for Windows programs, as the Settings page shows them."""
        automatic = _("Automatic ({scale}%)", scale=round(screen.dpi() * 100 / 96))
        return [f"{scale}%" if scale else automatic for scale in settings.SCALES]

    @Slot(int)
    def setScale(self, index):
        try:
            settings.write("windows_scale", settings.SCALES[index])
        except OSError as e:
            self.message.emit(_("Something went wrong"), str(e))
        self.scaleChanged.emit()

    @Slot(bool)
    def setCopyFirst(self, on):
        try:
            settings.write("copy_first", on)
        except OSError as e:
            self.message.emit(_("Something went wrong"), str(e))
        self.copyFirstChanged.emit()

    def pact_text(self, pact):
        """What is said above the file of a pact."""
        lines = [pact["about"], ""]
        if pact["kind"] == "program":
            lines.append(_("Runner:") + " " + pact["runner"])
            if pact["tags"]:
                lines.append(_("Tags:") + " " + ", ".join(pact["tags"]))
            lines.append(_("Tested: {version} on {device}: {result}.", **pact["tested"]) if pact["tested"]
                         else _("Nobody has recorded a test of this program: it may not work."))
            lines.append(_("Installed") if pact["installed"] else _("Not installed"))
        else:
            lines.append(_("Used by: {games}", games=", ".join(pact["used"])) if pact["used"] else _("No installed program uses it."))
        return "\n".join(lines).strip()

    scales = Property(list, read_scales, constant=True)  # a new list would lose the choice shown
    scale = Property(int, lambda self: settings.SCALES.index(settings.windows_scale()), notify=scaleChanged)
    copyFirst = Property(bool, lambda self: settings.copy_first(), notify=copyFirstChanged)
    pacts = Property(list, read_pacts, notify=pactsChanged)
    runners = Property(list, read_runners, notify=runnersChanged)
    programs = Property(list, lambda self: self._programs, notify=changed)
    results = Property(list, lambda self: self._results, notify=resultsChanged)
    busy = Property(bool, lambda self: self.process is not None, notify=workChanged)
    work = Property(str, lambda self: self._work, notify=workChanged)
    status = Property(str, lambda self: self._status, notify=workChanged)
    progress = Property(float, lambda self: self._progress, notify=workChanged)

    @Slot(str, result=str)
    def tr_(self, text):
        return _(text)

    def stamps(self):
        """Changes when a program is added, updated or removed, also from outside
        this window: a launcher or a terminal. The menu entry, which gives
        the icon, is written after the state: it counts too."""
        def stamp(path):
            try:
                found = os.stat(path)
                return found.st_mtime_ns, found.st_ino, found.st_size
            except OSError:
                return None
        return [stamp(self.env.state_file), stamp(runners.folder()), *(stamp(programs.menu_file(name)) for name in self.env.programs)]

    @Slot()
    def reload(self):
        """Read the state again and rebuild the list."""
        before = self.stamps()
        try:
            self.env = Environment(self.env.data)
            # The state as it was before reading: a later change is seen by poll.
            before = [before[0], *self.stamps()[1:]]
            self.runnersChanged.emit()
            self._pacts = None  # read when the page is opened
            self.pactsChanged.emit()
        except Error as e:
            self.seen = before
            self.message.emit(_("Something went wrong"), str(e))
            return
        self.seen = before
        self.info = {}
        for name, program in self.env.programs.items():
            entry = programs.read_desktop(programs.menu_file(name))
            icon = entry.get("Icon", "application-x-executable")
            try:
                tested = programs.load_pact(self.app_dir, name)["tested"]
            except Error:
                tested = None
            self.info[name] = {
                "name": name, "title": programs.title_of(self.env, name),
                "version": programs.version_of(self.env, name),
                "icon": QUrl.fromLocalFile(icon).toString() if icon.startswith("/") else icon,
                "imported": bool(program.get("imported")),
                "windows": programs.is_windows(self.env, name), "copied": bool(program.get("patches")),
                "tools": [{"title": os.path.basename(t[0]), "path": t[0]} for t in program.get("tools", []) if os.path.isfile(t[0])],
                "tested": tested["result"] if tested else "", "extra": False}
        for name, users in {**{n: [] for n in self.env.extras}, **programs.additions(self.env, self.app_dir)}.items():
            package = self.env.state["packages"].get(name)
            if package and name not in self.info:
                self.info[name] = {"name": name, "title": name, "version": package["version"] or "",
                                   "icon": "application-x-sharedlib", "imported": False, "windows": False, "copied": False,
                                   "tools": [], "tested": "-", "extra": True,
                                   "use": _("used by {programs}", programs=", ".join(programs.title_of(self.env, n) for n in users)) if users else _("added by you")}
        self.running = None
        self.poll()

    @Slot()
    def poll(self):
        # During an operation of this window the list is read at its end.
        if not self.process and self.stamps() != self.seen:
            self.reload()
            return
        for name, (process, output, _begin) in list(self.started.items()):
            if process.poll() is not None:
                del self.started[name]
                output.seek(0)
                text = output.read().decode(errors="replace").strip()
                output.close()
                if text and process.returncode and name not in self.stopping:
                    self.message.emit(self.info.get(name, {}).get("title", name), text)
        running = programs.processes(self.env)
        for name, limit in list(self.stopping.items()):
            if name not in running:
                del self.stopping[name]
            elif time.monotonic() > limit:
                del self.stopping[name]
                self.forceRequested.emit(name, _("{name} did not close. End it now? Unsaved work is lost.", name=name))
        states = {name: "starting" if name in self.started and time.monotonic() - self.started[name][2] < STARTING
                  else "running" if name in running or name in self.started else "" for name in self.info}
        if states != self.running:
            self.running = states
            self._programs = sorted(({**info, "state": states[name]} for name, info in self.info.items()),
                                    key=lambda p: p["title"].lower())
            self.changed.emit()

    @Slot(str, result=str)
    def log(self, name):
        try:
            with open(os.path.join(programs.folder(self.env, name), "log.txt"), "rb") as f:
                f.seek(max(0, os.fstat(f.fileno()).st_size - LOG_SHOWN))
                return f.read().decode(errors="replace").strip()
        except OSError:
            return _("No log yet: start the program first.")

    @Slot(str, result=str)
    def pact(self, name):
        if name not in self.env.programs:
            return ""
        try:
            pact = programs.pact_of(self.env, self.app_dir, name)
        except Error as e:
            return str(e)
        lines = [_("Pacts:") + " " + ", ".join([pact["base"], *pact["tags"]])]
        lines.append(_("Tested: {version} on {device}: {result}.", **pact["tested"]) if pact["tested"]
                     else _("Nobody has recorded a test of this program: it may not work."))
        for fix in pact["fix"]:
            lines.append(f"\n• {fix['symptom']}\n{_('cause:')} {fix['cause']}\n{_('solution:')} {fix['solution']}")
        return "\n".join(lines)

    @Slot(result=str)
    def check(self):
        return doctor.summary(doctor.missing())

    @Slot(result=bool)
    def blocked(self):
        """Whether something essential is missing."""
        return any(doctor.NEEDS[name][2] for name in doctor.missing())

    @Slot(str, result=str)
    def commandIn(self, text):
        """The install command in a message, for the button that copies it."""
        found = re.search(r"^sudo pacman -S --needed .+$", text, re.M)
        return found[0] if found else ""

    @Slot(str)
    def copy(self, text):
        QApplication.clipboard().setText(text)

    # --- programs ------------------------------------------------------------

    @Slot(str)
    def start(self, name):
        self.launch(name, "run", name)

    def launch(self, name, *arguments):
        output = tempfile.TemporaryFile()
        # On its own: the program stays open when this window is closed.
        process = subprocess.Popen([sys.executable, self.command, *arguments], stdin=subprocess.DEVNULL,
                                   stdout=output, stderr=output, start_new_session=True,
                                   env={**os.environ, "ARMISTIZIO_FRONTEND": "1"})
        self.started[name] = (process, output, time.monotonic())
        self.poll()

    @Slot(str, bool)
    def stop(self, name, force):
        for pid in programs.processes(self.env).get(name, []):
            try:
                os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)
            except ProcessLookupError:
                pass
        self.stopping[name] = time.monotonic() + 10
        self.poll()

    # --- changes ---------------------------------------------------------------

    @Slot(str)
    def search(self, text):
        if text.split():
            self.execute(_("Search"), "search", "--", *text.split())

    @Slot(str)
    def install(self, name):
        self.execute(_("Install") + " " + name, "install", name)

    @Slot(QUrl)
    def importUrl(self, url):
        if url.isLocalFile():
            path = url.toLocalFile().rstrip("/")
            self.execute(_("Import") + " " + os.path.basename(path), "import", "--", path)
        else:
            self.message.emit(_("Import"), _("Only local files can be imported."))

    @Slot(list)
    def importDropped(self, lists):
        """The first file of a drop. Qt asks the desktop portal for the files
        dragged from KDE programs; without FUSE (Android) the portal fails and
        Qt gives an empty list, but the same names are in other formats too."""
        for line in "\n".join(lists).replace("\0", "").splitlines():
            url = QUrl(line.strip())
            if url.isLocalFile():
                self.importUrl(url)
                return
        self.message.emit(_("Import"), _("The dropped file could not be read: use its path or \"Choose file\"."))

    @Slot(str)
    def importPath(self, text):
        """A path as people write or paste it: with ~, quotes or file://."""
        text = text.strip().strip("'\"")
        url = QUrl(text)
        self.importUrl(url if url.scheme() == "file" else QUrl.fromLocalFile(os.path.abspath(os.path.expanduser(text))))

    @Slot(str)
    def remove(self, name):
        self.execute(_("Remove") + " " + name, "remove", name)

    @Slot(str, QUrl)
    def openFileInside(self, name, url):
        self.openInside(name, url.toLocalFile())

    @Slot(str, str)
    def openInside(self, name, path):
        """Questions and copy first, as an operation; then it runs on its own, as any program (see end)."""
        if not self.process:
            self.tool = name, path
        self.execute(_("Open {file}", file=os.path.basename(path)), "inside", "--prepare", "--", name, path)

    @Slot(str)
    def undoCopy(self, name):
        self.execute(_("Go back to the copy") + " " + name, "inside", "--undo", name)

    @Slot(str)
    def dropCopy(self, name):
        self.execute(_("Delete the copy") + " " + name, "inside", "--drop", name)

    @Slot(str)
    def installRunner(self, title):
        self.execute(_("Install") + " " + title, "runner", "install")

    @Slot(str)
    def removeRunner(self, name):
        self.execute(_("Remove") + " " + name, "runner", "remove", name)

    @Slot()
    def update(self):
        self.execute(_("Update all"), "update")

    def execute(self, title, *arguments):
        if self.process:
            self.message.emit(title, _("Another operation is in progress: wait for it to finish."))
            return
        self._work, self._kind = title, arguments[0]
        self._status, self._output, self._buffer, self._progress = _("Working ..."), "", "", -1.0
        self.process = QProcess(self)
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("ARMISTIZIO_FRONTEND", "1")
        environment.insert("PYTHONUNBUFFERED", "1")
        self.process.setProcessEnvironment(environment)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.read)
        self.process.finished.connect(self.end)
        self.process.start(sys.executable, [self.command, *arguments])
        self.workChanged.emit()

    @Slot()
    def read(self):
        # Whole lines only: a character may be split between two readings.
        self._pending = getattr(self, "_pending", b"") + bytes(self.process.readAllStandardOutput())
        *lines, self._pending = self._pending.split(b"\n")
        for line in lines:
            self.line(line.decode(errors="replace"))

    def line(self, line):
        if not line.startswith(MARK):
            self._output += line + "\n"
            if line.strip():
                self._status = line.strip()
                self.workChanged.emit()
            return
        kind, *parts = line[1:].split("\t")
        if kind == "progress":
            self._status = f"{parts[0]}: {parts[1]}/{parts[2]}"
            self._progress = int(parts[1]) / max(1, int(parts[2]))
            self.workChanged.emit()
        elif kind == "confirm":
            self.confirmRequested.emit(parts[0], self._output.strip())
        elif kind == "choose":
            self.choiceRequested.emit(parts[0], parts[1:])

    @Slot(str)
    def answer(self, text):
        if self.process:
            self.declined = text == "n"
            self.process.write(text.encode() + b"\n")

    @Slot()
    def cancel(self):
        if self.process:
            self.declined = True
            os.kill(self.process.processId(), signal.SIGINT)

    def end(self, code, _status):
        self.read()
        rest, self._pending = getattr(self, "_pending", b""), b""
        if rest:
            self.line(rest.decode(errors="replace"))
        kind, output = self._kind, self._output.strip()
        self.process.deleteLater()
        self.process = None
        declined, self.declined = getattr(self, "declined", False), False
        self.workChanged.emit()
        if kind == "search" and (code == 0 or output.endswith(_("Nothing found."))):
            self.show_results(output)
            return
        self.reload()
        if code == 0 and kind in ("import", "install"):
            self.installed.emit()
        tool, self.tool = self.tool, None
        if tool and code == 0:
            self.launch(tool[0], "inside", "--yes", "--", *tool)
        elif not declined:
            self.finished.emit(code == 0, output)

    def show_results(self, output):
        results, lines = [], output.splitlines()
        for title, text in zip(lines, lines[1:]):
            if text.startswith("    ") and not title.startswith(" "):
                name, version = title.split()[:2]
                results.append({"name": name, "version": version, "text": text.strip(),
                                "installed": name in self.info})
        self._results = results[::-1][:200]  # the best matches are the last
        self.resultsChanged.emit()


def main(env, app_dir, command, file=None):
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "org.kde.desktop")
    app = QApplication([command])  # the Plasma style needs more than QGuiApplication
    app.setApplicationName("armistizio")
    app.setApplicationDisplayName("ARMistizio")
    app.setDesktopFileName("armistizio")
    app.setWindowIcon(QIcon.fromTheme("armistizio"))
    QQuickStyle.setFallbackStyle("Fusion")
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    backend = Backend(env, app_dir, command)
    engine = QQmlApplicationEngine()
    engine.setInitialProperties({"backend": backend})
    engine.load(QUrl.fromLocalFile(os.path.join(os.path.dirname(os.path.realpath(__file__)), "gui.qml")))
    if not engine.rootObjects():
        return 1
    if file:
        QTimer.singleShot(0, lambda: backend.importUrl(QUrl.fromLocalFile(os.path.abspath(file))))
    code = app.exec()
    if backend.process:  # a change in progress: let it undo and stop
        backend.process.finished.disconnect()
        os.kill(backend.process.processId(), signal.SIGINT)
        backend.process.waitForFinished(20000)
    del engine
    return code
