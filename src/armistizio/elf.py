# SPDX-License-Identifier: GPL-3.0-or-later
"""Minimal reader for 64-bit little-endian ELF files. Input is untrusted."""

import struct

X86_64 = 62
ARM64 = 183
PT_LOAD, PT_DYNAMIC = 1, 2
DT_NEEDED, DT_STRTAB = 1, 5


def machine(path):
    """e_machine of a 64-bit little-endian ELF file, else None."""
    try:
        with open(path, "rb") as f:
            head = f.read(20)
    except OSError:
        return None
    if len(head) < 20 or head[:6] != b"\x7fELF\x02\x01":
        return None
    return struct.unpack_from("<H", head, 18)[0]


def architecture(path):
    """What an executable file is for: "x86-64", "arm64", "other" (Linux),
    "windows", or None when it is not an executable."""
    try:
        with open(path, "rb") as f:
            head = f.read(20)
    except OSError:
        return None
    if head[:2] == b"MZ":
        return "windows"
    if head[:4] != b"\x7fELF" or len(head) < 20:
        return None
    return {X86_64: "x86-64", ARM64: "arm64"}.get(machine(path), "other")


def is_program(path):
    """An x86-64 file that can be started: libraries have no entry point."""
    if machine(path) != X86_64:
        return False
    with open(path, "rb") as f:
        head = f.read(32)
    return len(head) == 32 and struct.unpack_from("<Q", head, 24)[0] != 0


def needed(path):
    """Names of the libraries an ELF file asks for ([] when unreadable)."""
    if machine(path) is None:
        return []
    try:
        with open(path, "rb") as f:
            data = f.read()
        offset, = struct.unpack_from("<Q", data, 32)
        size, count = struct.unpack_from("<HH", data, 54)
        loads, dynamic = [], None
        for i in range(count):
            kind, _, start, address, _, length = struct.unpack_from("<IIQQQQ", data, offset + i * size)
            if kind == PT_LOAD:
                loads.append((address, start, length))
            elif kind == PT_DYNAMIC:
                dynamic = (start, length)
        if dynamic is None:
            return []
        entries = list(struct.iter_unpack("<qQ", data[dynamic[0]:dynamic[0] + dynamic[1] // 16 * 16]))
        table = next(value for tag, value in entries if tag == DT_STRTAB)
        base = next(start + table - address for address, start, length in loads
                    if address <= table < address + length)
        names = []
        for tag, value in entries:
            if tag == DT_NEEDED:
                begin = base + value
                names.append(data[begin:data.index(b"\0", begin)].decode())
        return names
    except (OSError, struct.error, StopIteration, ValueError):
        return []
