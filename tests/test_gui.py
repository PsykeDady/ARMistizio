# SPDX-License-Identifier: GPL-3.0-or-later
"""Test of the window, without a display: real clicks on the real QML, with a
stand-in for the command. Needs PySide6 and Kirigami.

test_gui.py [FOLDER]: also saves pictures of the window in FOLDER."""

import os
import re
import shutil
import sys
import tempfile
import time
import warnings as python_warnings

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(REPO, "src"))
python_warnings.simplefilter("ignore", DeprecationWarning)  # constructors of the drop events
top = tempfile.mkdtemp(prefix="armistizio-gui-")
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", LC_ALL="it_IT.UTF-8", LANGUAGE="it",
                  XDG_DATA_HOME=top, XDG_CONFIG_HOME=top + "/config", QT_QUICK_CONTROLS_STYLE="org.kde.desktop",
                  XDG_CURRENT_DESKTOP="KDE", QT_QPA_PLATFORMTHEME="")

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from armistizio import gui, programs  # noqa: E402
from armistizio.environment import Environment  # noqa: E402

# Behaves like the real command: ui.py and the messages are the real ones.
FAKE = f"""
import json, os, sys, time
sys.path.insert(0, {os.path.join(REPO, 'src')!r})
from armistizio.ui import choose, confirm, progress
from armistizio.environment import Environment, Error
env = Environment({top!r} + "/armistizio")
word, *rest = sys.argv[1:]
try:
    if word == "search":
        print("abc 1.0\\n    Un editor\\neditor 2.0\\n    L'editor perfetto è questo")
    if word == "inside":
        prepare = "--prepare" in sys.argv
        if prepare:
            confirm("Aprire editor.exe?")
        with open({top!r} + "/inside", "a") as f:
            f.write("prepared " if prepare else "opened ")
        sys.exit(0)
    if word == "import":
        if "tools" in rest[-1]:
            from armistizio.doctor import advice
            raise Error(advice("unsquashfs"))
        if "bad" in rest[-1]:
            print("riga del log")
            raise Error("il file è danneggiato")
        print("Leggo il file")
        path = choose("Quale?", ["bin/a", "bin/b"])
        confirm("Importare prova?")
        for i in range(5):
            progress("Scaricati", i + 1, 5)
        with env.lock():
            env.programs["prova"] = dict(imported=True, version="1.5", executable=path, desktop=None, files=[],
                                         packages=[], libraries=["libc.so.6"], folders=[])
            env.save()
        print("prova è installato")
    if word == "remove":
        print("Verranno rimossi: prova")
        confirm("Rimuovere prova?")
        with env.lock():
            del env.programs["prova"]
            env.save()
    if word == "run":
        print("prova è andato in crash (SIGSEGV)", file=sys.stderr)
        sys.exit(139)
    if word == "runner":
        path = os.path.join({top!r}, "armistizio/runners", "GE-Proton11-20-aarch64")
        if rest[0] == "install":
            os.makedirs(path)
            open(path + "/proton", "w").close()
            print("runner pronto")
        else:
            confirm("Rimuovere il runner?")
            os.remove(path + "/proton")
            os.rmdir(path)
    if word == "update":
        time.sleep(60)
except Error as e:
    print("armistizio:", e, file=sys.stderr)
    sys.exit(1)
except KeyboardInterrupt:
    sys.exit(130)
"""


def main():
    command = os.path.join(top, "armistizio-fake")
    with open(command, "w", encoding="utf-8") as f:
        f.write(FAKE)
    # The style of the desktop needs QApplication, as in gui.main.
    app = QApplication([command])
    backend = gui.Backend(Environment(top + "/armistizio"), REPO, command)
    engine = QQmlApplicationEngine()
    warnings = []
    engine.warnings.connect(lambda items: warnings.extend(i.toString() for i in items))
    engine.setInitialProperties({"backend": backend})
    engine.load(QUrl.fromLocalFile(os.path.join(REPO, "src/armistizio/gui.qml")))
    assert engine.rootObjects(), warnings
    window = engine.rootObjects()[0]
    pictures = sys.argv[1] if len(sys.argv) > 1 else None

    def items(parent=None):
        parent = parent or window.contentItem().parentItem() or window.contentItem()
        for child in parent.childItems():
            if child.isVisible():
                yield child
                yield from items(child)

    def shown(text):
        return [i for i in items() if text in str(i.property("text") or "") and i.width() > 0]

    def wait(condition, what):
        end = time.monotonic() + 10
        while not condition():
            assert time.monotonic() < end, f"timeout: {what}; {warnings}"
            QTest.qWait(30)

    def readable(*texts):
        """The texts are one under the other, above the button of the dialog."""
        def ordered():
            places = [shown(text)[-1] for text in (*texts, "Chiudi") if shown(text)]
            tops = [i.mapToScene(QPointF(0, 0)).y() for i in places]
            return len(places) == len(texts) + 1 and all(
                top + item.height() <= after + 1 for top, item, after in zip(tops, places, tops[1:]))
        wait(ordered, f"{texts} readable")

    def picture(name):
        if pictures:
            QTest.qWait(300)
            window.grabWindow().save(os.path.join(pictures, name + ".png"))

    def click(text):
        wait(lambda: shown(text), f'"{text}" on the screen')
        # End of the animations: opaque, and in the same place twice.
        places = []

        def still():
            found = [i for i in shown(text) if re.search("Button|Delegate|MenuItem", i.metaObject().className())]
            if not found:
                return False
            item, opacity = found[-1], 1
            places.append(item.mapToScene(QPointF(0, 0)))
            while item:
                opacity, item = opacity * item.opacity(), item.parentItem()
            return opacity > 0.99 and len(places) > 4 and places[-1] == places[-4]
        wait(still, f'"{text}" still')
        # The last one is on top: dialogs come after the page they cover.
        buttons = [i for i in shown(text) if re.search("Button|Delegate|MenuItem", i.metaObject().className())]
        assert buttons, text
        button = buttons[-1]
        assert button.height() > 10, text
        point = button.mapToScene(QPointF(button.width() / 2, button.height() / 2))
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(int(point.x()), int(point.y())))

    wait(lambda: shown("Nessun programma"), "empty list")
    picture("1-empty")
    backend.importUrl(QUrl.fromLocalFile("/x/bad.deb"))
    wait(lambda: shown("danneggiato"), "message of a failed import")
    wait(lambda: not backend.busy and shown("riga del log"), "log of a failed import")
    readable("il file è danneggiato", "riga del log")
    texts = {i.property("text") for i in shown("danneggiato")}
    assert texts == {"il file è danneggiato"}, texts
    picture("2-error")
    click("Chiudi")
    wait(lambda: not shown("danneggiato"), "message closed")

    backend.importUrl(QUrl.fromLocalFile("/x/tools.AppImage"))
    wait(lambda: shown("squashfs-tools"), "what to install")
    click("Copia comando")
    picture("2-missing")
    assert app.clipboard().text() == "sudo pacman -S --needed squashfs-tools"
    click("Chiudi")
    wait(lambda: not shown("squashfs-tools"), "message closed")

    backend.importUrl(QUrl.fromLocalFile("/x/good.deb"))
    wait(lambda: shown("bin/b"), "choice")
    picture("3-choice")
    click("bin/b")
    wait(lambda: not shown("bin/b"), "choice closed")
    wait(lambda: shown("Leggo il file"), "confirmation with its details")
    picture("4-confirm")
    click("Annulla")
    wait(lambda: not backend.busy, "end after a refusal")
    assert not backend.programs
    QTest.qWait(400)
    assert not shown("Qualcosa non ha funzionato"), "a refusal is not an error"

    click("Installa un programma")
    wait(lambda: shown("Installa dal percorso"), "page to install")
    picture("6-install")
    asked = []
    execute, backend.execute = backend.execute, lambda title, *a: asked.append(a[-1])
    for text in ("~/a b.deb", " '/x/a b.deb' ", "file:///x/a%20b.deb"):
        backend.importPath(text)
    # Real drop events: a normal one, and one as Qt gives it when the portal
    # of the desktop fails (list of files empty, names in the KDE format).
    asked_by_path, asked = asked, []
    backend.execute = lambda title, *a: asked.append(a[-1])

    def drop(formats, y):
        data = QMimeData()
        for name, content in formats.items():
            data.setData(name, content)
        for event in (QDragEnterEvent, QDragMoveEvent, QDropEvent):
            place = QPointF(300, y) if event is QDropEvent else QPoint(300, y)
            app.sendEvent(window, event(place, Qt.CopyAction | Qt.MoveAction, data, Qt.LeftButton, Qt.NoModifier))

    good = b"file:///x/a%20b.deb\r\nfile:///x/c.deb\r\n"
    drop({"text/uri-list": good}, 100)
    drop({"text/uri-list": b"", "application/x-kde4-urilist": good}, 270)
    assert asked == ["/x/a b.deb"] * 2, (asked, warnings)
    drop({"text/uri-list": b""}, 400)
    click("Chiudi")
    wait(lambda: not shown("non è leggibile"), "message closed")
    asked = asked_by_path
    backend.execute = execute
    assert asked == [os.path.expanduser("~/a b.deb"), "/x/a b.deb", "/x/a b.deb"], asked
    field = next(i for i in items() if i.objectName() == "pathField")
    field.setProperty("text", "/x/good.deb")
    click("Installa dal percorso")
    click("bin/b")
    wait(lambda: not shown("bin/b"), "choice closed")
    click("Sì")
    wait(lambda: backend.programs, "program in the list")
    assert backend.env.programs["prova"]["executable"] == "bin/b"
    wait(lambda: shown("prova è installato"), "log of the import")
    readable("Importa good.deb", "prova è installato")
    picture("4-done")
    click("Chiudi")
    wait(lambda: shown("Avvia"), "back to the installed programs")
    picture("5-list")

    wait(lambda: not shown("prova è installato"), "message closed")
    assert "Patti: default" in backend.pact("prova") and "Ancora nessun log" in backend.log("prova")
    click("Avvia")
    wait(lambda: shown("SIGSEGV"), "message of a crash")
    click("Chiudi")

    # A program added from outside, as "armistizio open" does for a launcher:
    # it appears by itself, its icon too, which is written after the state.
    outside = Environment(top + "/armistizio")
    outside.programs["fuori"] = dict(outside.programs["prova"])
    outside.save()
    wait(lambda: shown("fuori"), "program added from outside")
    entry = programs.menu_file("fuori")
    os.makedirs(os.path.dirname(entry), exist_ok=True)
    with open(entry, "w", encoding="utf-8") as f:
        f.write("[Desktop Entry]\nType=Application\nIcon=accessories-text-editor\n")
    wait(lambda: "accessories-text-editor" in [p["icon"] for p in backend.programs], "icon of the program added from outside")
    picture("8-outside")
    backend.timer.stop()  # now only the button can show the change
    del outside.programs["fuori"]
    outside.save()
    os.remove(entry)
    QTest.qWait(2500)
    assert shown("fuori")
    click("Ricarica elenco")
    wait(lambda: not shown("fuori"), "list reloaded with the button")
    backend.timer.start()

    backend.search("editor")
    wait(lambda: backend.results, "results")
    assert [r["name"] for r in backend.results] == ["editor", "abc"]
    assert "è" in backend.results[0]["text"]
    click("Installa un programma")
    wait(lambda: shown("perfetto"), "results")
    picture("7-search")

    click("Patti")
    wait(lambda: shown("artcraft-launcher") and shown("Programmi e giochi"), "pacts")
    picture("11-pacts")
    chip = next(i for i in items() if i.property("text") == "winit" and "Chip" in i.metaObject().className())
    point = chip.mapToScene(QPointF(chip.width() / 2, chip.height() / 2))
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(int(point.x()), int(point.y())))
    wait(lambda: not shown("ferdium") and shown("photocraft"), "only the pacts with a tag")
    picture("12-tag")
    row = shown("photocraft")[0]
    point = row.mapToScene(QPointF(5, row.height() / 2))
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(int(point.x()), int(point.y())))
    wait(lambda: shown("about = "), "file of a pact")
    readable("Runner: box64", "about = ")
    picture("13-pact")
    click("Chiudi")
    wait(lambda: not shown("about = "), "pact closed")

    click("Impostazioni")
    wait(lambda: shown("GE-Proton11-20") and shown("box64"), "runners")
    wait(lambda: shown("Grandezza di testi e finestre"), "scale")
    picture("9-settings")
    box = next(i for i in items() if i.objectName() == "scale")
    assert box.property("currentIndex") == 0 and "Automatica" in box.property("currentText")
    point = box.mapToScene(QPointF(box.width() / 2, box.height() / 2))
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(int(point.x()), int(point.y())))
    QTest.qWait(500)
    picture("15-scale")
    choice = next(i for i in shown("125%") if i.property("text") == "125%")
    point = choice.mapToScene(QPointF(choice.width() / 2, choice.height() / 2))
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(int(point.x()), int(point.y())))
    wait(lambda: backend.scale == 2 and box.property("currentText") == "125%", "scale chosen")
    backend.reload()
    click("Patti")
    wait(lambda: shown("Cerca nei patti"), "another page")
    click("Impostazioni")
    wait(lambda: next((i for i in items() if i.objectName() == "scale"), None) is not None, "Settings again")
    box = next(i for i in items() if i.objectName() == "scale")
    wait(lambda: box.property("currentText") == "125%", "scale kept")
    switch = next(i for i in items() if i.objectName() == "copyFirst")
    assert not switch.property("checked") and not backend.copyFirst
    point = switch.mapToScene(QPointF(switch.width() / 2, switch.height() / 2))
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(int(point.x()), int(point.y())))
    wait(lambda: backend.copyFirst and switch.property("checked"), "copies turned on")
    install = next(i for i in shown("Installa") if i.property("text") == "Installa")  # not the tab
    point = install.mapToScene(QPointF(install.width() / 2, install.height() / 2))
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(int(point.x()), int(point.y())))
    wait(lambda: shown("runner pronto"), "runner installed")
    click("Chiudi")
    wait(lambda: shown("Nessun programma lo usa"), "runner in the list")
    wait(lambda: not shown("runner pronto"), "message closed")
    picture("10-runner")
    click("Rimuovi")
    wait(lambda: shown("Rimuovere il runner"), "confirmation")
    click("Sì")
    wait(lambda: not backend.busy and shown("da scaricare"), "runner removed")
    QTest.qWait(400)
    click("Chiudi")
    outside.programs["gioco"] = {"imported": True, "runner": "proton", "proton": "GE-Proton11-20-aarch64", "title": "Gioco", "version": "1", "executable": "a"}
    outside.save()
    wait(lambda: shown("Usato da: Gioco"), "runner in use")
    assert not next(p for p in backend.programs if p["name"] == "gioco")["copied"]
    outside.state["extras"] = ["codec"]
    outside.state["packages"]["codec"] = {"version": "8.3", "files": []}
    outside.programs["gioco"]["patches"] = ["ita.exe"]
    outside.programs["gioco"]["tools"] = [[os.path.abspath(__file__), 1, 1], ["/absent/x.exe", 1, 1]]
    outside.save()
    wait(lambda: next(p for p in backend.programs if p["name"] == "gioco")["copied"], "copied game")
    click("Installati")
    wait(lambda: shown("Gioco"), "game in the list")
    # A library of the user, and one that the pact of a program brings.
    outside.state["packages"]["vivaldi-ffmpeg-codecs"] = {"version": "156", "files": []}
    outside.programs["vivaldi"] = {"imported": True, "version": "8", "executable": "a", "desktop": None, "files": [],
                                   "packages": [], "libraries": [], "folders": []}
    outside.save()
    wait(lambda: shown("aggiunta da te") and shown("usata da vivaldi") and shown("Gioco"), "programs and libraries")
    click("Librerie (2)")
    wait(lambda: not shown("Gioco") and shown("codec"), "libraries alone")
    assert len([i for i in shown("Rimuovi") if i.property("text") == "Rimuovi" and i.isVisible()]) == 2
    picture("16-libraries")
    click("Programmi (")
    wait(lambda: shown("Gioco") and not shown("aggiunta da te"), "programs alone")
    click("Tutti")
    wait(lambda: shown("aggiunta da te"), "everything")
    del outside.programs["vivaldi"], outside.state["packages"]["vivaldi-ffmpeg-codecs"]
    outside.save()
    wait(lambda: not shown("usata da vivaldi"), "back")
    button = next(i for i in items() if i.objectName() == "menu-gioco")
    point = button.mapToScene(QPointF(button.width() / 2, button.height() / 2))
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(int(point.x()), int(point.y())))
    wait(lambda: shown("Torna alla copia") and shown("Elimina la copia") and shown("Apri un programma in questo ambiente"), "copy in the menu")
    assert shown("Apri test_gui.py") and not shown("x.exe")
    QTest.qWait(300)
    picture("14-undo")
    QTest.keyClick(window, Qt.Key_Escape)
    wait(lambda: not shown("Torna alla copia"), "menu closed")
    for answer, result in (("Annulla", None), ("Sì", "prepared opened ")):
        backend.openInside("gioco", "/x/editor.exe")
        wait(lambda: shown("Aprire editor.exe?"), "question before opening")
        QTest.qWait(300)
        click(answer)
        wait(lambda: not backend.busy, "answered")
        path = os.path.join(top, "inside")
        if result:
            wait(lambda: os.path.exists(path) and open(path).read() == result, "opened after the question")
        else:
            assert not os.path.exists(path) and not backend.started
        wait(lambda: not shown("Aprire editor.exe?") and not backend.started, "nothing left")
        QTest.qWait(300)
    click("Impostazioni")
    wait(lambda: shown("Usato da: Gioco"), "back to the runners")
    del outside.programs["gioco"], outside.state["extras"], outside.state["packages"]["codec"]
    outside.save()
    wait(lambda: not shown("Usato da: Gioco"), "game removed")

    backend.update()
    wait(lambda: backend.busy, "operation")
    QTest.qWait(500)
    backend.cancel()
    wait(lambda: not backend.busy, "cancelled")

    backend.remove("prova")
    wait(lambda: shown("Verranno rimossi"), "confirmation of the removal")
    click("Sì")
    wait(lambda: not backend.programs, "removed")
    assert backend.pact("prova") == ""
    serious = [w for w in warnings if re.search(r"Error|undefined|Could not convert|not a function|Unable to assign", w)]
    assert not serious, serious
    print("window: all checks passed")
    backend.timer.stop()
    del engine
    app.quit()


try:
    main()
finally:
    shutil.rmtree(top, ignore_errors=True)
