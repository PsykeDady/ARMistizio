# SPDX-License-Identifier: GPL-3.0-or-later
"""Size of what Windows programs show: the scale of the desktop, and a small X
display of its own for an old full-screen game.

The desktop enlarges it to the whole screen with the GPU. Proton can enlarge a
game too, but where Xwayland works without GPU (Android) every enlarged picture
is then copied by the processor: slow, and the sound crackles.
"""

import contextlib
import ctypes
import os
import re
import select
import shutil
import subprocess
import threading


class Attributes(ctypes.Structure):  # beginning of XWindowAttributes
    _fields_ = [("x", ctypes.c_int), ("y", ctypes.c_int), ("width", ctypes.c_int), ("height", ctypes.c_int), ("rest", ctypes.c_char * 512)]


ERRORS = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
ignore = ERRORS(lambda _display, _error: 0)  # a window may end while it is looked at


def x11():
    lib = ctypes.CDLL("libX11.so.6")
    window, pointer = ctypes.c_ulong, ctypes.c_void_p
    lib.XOpenDisplay.restype, lib.XOpenDisplay.argtypes = pointer, [ctypes.c_char_p]
    lib.XDefaultRootWindow.restype, lib.XDefaultRootWindow.argtypes = window, [pointer]
    lib.XGetWindowAttributes.argtypes = [pointer, window, pointer]
    lib.XQueryTree.argtypes = [pointer, window, pointer, pointer, pointer, pointer]
    lib.XMoveWindow.argtypes = [pointer, window, ctypes.c_int, ctypes.c_int]
    lib.XSync.argtypes, lib.XCloseDisplay.argtypes, lib.XFree.argtypes = [pointer, ctypes.c_int], [pointer], [pointer]
    lib.XResourceManagerString.restype, lib.XResourceManagerString.argtypes = ctypes.c_char_p, [pointer]
    lib.XSetErrorHandler(ignore)
    return lib


def size_of_screen():
    """(width, height) of the desktop, or None."""
    with contextlib.suppress(OSError):
        lib = x11()
        display = lib.XOpenDisplay(None)
        if display:
            found = Attributes()
            lib.XGetWindowAttributes(display, lib.XDefaultRootWindow(display), ctypes.byref(found))
            lib.XCloseDisplay(display)
            if found.width > 0 and found.height > 0:
                return found.width, found.height
    return None


def dpi():
    """Dots per inch the desktop asks X11 programs to draw for (96: scale 1). Wine does not read it."""
    with contextlib.suppress(OSError):
        lib = x11()
        display = lib.XOpenDisplay(None)
        if display:
            text = (lib.XResourceManagerString(display) or b"").decode(errors="replace")
            lib.XCloseDisplay(display)
            found = re.search(r"^Xft\.dpi:\s*(\d+)", text, re.M)
            if found:
                return min(480, max(96, int(found[1])))
    return 96


def around(width, height, screen):
    """The smallest size with the shape of the screen that contains the game."""
    if not screen:
        return width, height
    return max(width, round(height * screen[0] / screen[1])), max(height, round(width * screen[1] / screen[0]))


def center(name, width, height, outer, ended):
    """Without a window manager the window of the game stays in a corner: move it."""
    lib = x11()
    display = lib.XOpenDisplay(name.encode())
    if not display:
        return
    place = (outer[0] - width) // 2, (outer[1] - height) // 2
    while not ended.wait(0.5):
        root, parent, count = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_uint()
        children = ctypes.POINTER(ctypes.c_ulong)()
        lib.XQueryTree(display, lib.XDefaultRootWindow(display), ctypes.byref(root), ctypes.byref(parent),
                       ctypes.byref(children), ctypes.byref(count))
        for i in range(count.value):
            found = Attributes()
            lib.XGetWindowAttributes(display, children[i], ctypes.byref(found))
            if (found.width, found.height) == (width, height) and (found.x, found.y) != place:
                lib.XMoveWindow(display, children[i], *place)
        if children:
            lib.XFree(children)
        lib.XSync(display, 0)
    lib.XCloseDisplay(display)


@contextlib.contextmanager
def dedicated(size):
    """Name of a new display enlarged to the whole screen; None when it cannot be made."""
    found = re.fullmatch(r"(\d+)x(\d+)", size or "")
    if not found or not os.environ.get("WAYLAND_DISPLAY") or not shutil.which("Xwayland"):
        yield None
        return
    width, height = map(int, found.groups())
    outer = around(width, height, size_of_screen())
    reading, writing = os.pipe()
    server = subprocess.Popen(["Xwayland", "-displayfd", str(writing), "-geometry", f"{outer[0]}x{outer[1]}", "-fullscreen"],
                              pass_fds=[writing], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.close(writing)
    ended, helper = threading.Event(), None
    try:
        ready = select.select([reading], [], [], 15)[0]
        number = os.read(reading, 16).decode().strip() if ready else ""
        if number:
            helper = threading.Thread(target=center, args=(f":{number}", width, height, outer, ended), daemon=True)
            helper.start()
        yield f":{number}" if number else None
    finally:
        os.close(reading)
        ended.set()  # before the end of the server: losing it would end this process too
        if helper:
            helper.join(3)
        server.terminate()
        try:
            server.wait(5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
