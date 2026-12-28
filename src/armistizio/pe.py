# SPDX-License-Identifier: GPL-3.0-or-later
"""The little that is needed of Windows programs: kind of processor and icon."""

import struct

I386, X86_64 = 0x14C, 0x8664
ICON, GROUP = 3, 14  # kinds of resources


def machine(path):
    """Number of the processor a Windows program is for; None: it is not one."""
    try:
        with open(path, "rb") as f:
            head = f.read(64)
            if len(head) < 64 or head[:2] != b"MZ":
                return None
            f.seek(struct.unpack_from("<I", head, 60)[0])
            found = f.read(6)
    except OSError:
        return None
    return struct.unpack_from("<H", found, 4)[0] if len(found) == 6 and found[:4] == b"PE\0\0" else None


def icon(path):
    """The icon of a Windows program, as the content of an .ico file; None without one."""
    try:
        with open(path, "rb") as f:
            data = f.read(512 << 20)
        return build(data)
    except (OSError, struct.error, IndexError, StopIteration):
        return None


def build(data):
    start = struct.unpack_from("<I", data, 60)[0]
    sections, optional = struct.unpack_from("<H", data, start + 6)[0], struct.unpack_from("<H", data, start + 20)[0]
    wide = struct.unpack_from("<H", data, start + 24)[0] == 0x20B
    resources = struct.unpack_from("<I", data, start + 24 + (112 if wide else 96) + 16)[0]
    table = [struct.unpack_from("<IIII", data, start + 24 + optional + 40 * i + 8) for i in range(sections)]

    def offset(address):
        return next(raw + address - virtual for size, virtual, length, raw in table if virtual <= address < virtual + max(size, length))

    root = offset(resources)

    def entries(folder):
        named, numbered = struct.unpack_from("<HH", data, root + folder + 12)
        return [struct.unpack_from("<II", data, root + folder + 16 + 8 * i) for i in range(named + numbered)]

    def content(where):
        for _depth in range(3):  # down to the first language
            if not where >> 31:
                break
            where = entries(where & 0x7FFFFFFF)[0][1]
        address, size = struct.unpack_from("<II", data, root + where)
        return data[offset(address):][:size]

    kinds = dict(entries(0))
    group = content(entries(kinds.get(GROUP, 0) & 0x7FFFFFFF)[0][1]) if GROUP in kinds and ICON in kinds else b""
    if not group:
        return None
    pictures = dict(entries(kinds[ICON] & 0x7FFFFFFF))
    count = struct.unpack_from("<H", group, 4)[0]
    head, body = b"", b""
    for i in range(count):
        shape, number = group[6 + 14 * i:][:8], struct.unpack_from("<H", group, 6 + 14 * i + 12)[0]
        picture = content(pictures[number]) if number in pictures else b""
        head += shape + struct.pack("<II", len(picture), 6 + 16 * count + len(body))
        body += picture
    return struct.pack("<HHH", 0, 1, count) + head + body
