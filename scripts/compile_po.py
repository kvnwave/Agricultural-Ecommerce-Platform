#!/usr/bin/env python
"""Compile a .po catalog to .mo without gettext/msgfmt.

The development machines do not ship gettext, so the committed catalog is
compiled by this small, dependency-free writer. It handles the subset the
project uses: one msgid/msgstr pair per entry, blank lines between entries and
ordinary UTF-8 strings.
"""

import struct
import sys
from pathlib import Path

HEADER = (
    "Content-Type: text/plain; charset=UTF-8\n"
    "Language: fil\n"
    "MIME-Version: 1.0\n"
)


def unquote(value):
    value = value.strip()
    if value.startswith('"') and value.endswith('"'):
        return value[1:-1].encode().decode("unicode_escape")
    return value


def parse_po(path):
    entries = {}
    msgid = None
    msgstr = None
    state = None

    def flush():
        nonlocal msgid, msgstr
        if msgid is not None:
            entries[msgid] = msgstr or ""
        msgid = msgstr = None

    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            if msgid is not None:
                flush()
                state = None
            continue
        if line.startswith("#"):
            continue
        if line.startswith("msgid "):
            if msgid is not None:
                flush()
            msgid = unquote(line[6:])
            msgstr = None
            state = "id"
        elif line.startswith("msgstr "):
            msgstr = unquote(line[7:])
            state = "str"
        elif line.startswith('"'):
            if state == "id":
                msgid += unquote(line)
            elif state == "str":
                msgstr += unquote(line)
    flush()
    return entries


def write_mo(entries, out):
    entries = dict(entries)
    entries.setdefault("", HEADER)
    keys = sorted(entries)
    ids = b""
    strs = b""
    key_offsets = []
    value_offsets = []
    for key in keys:
        raw_key = key.encode("utf-8")
        raw_value = entries[key].encode("utf-8")
        key_offsets.append((len(raw_key), len(ids)))
        ids += raw_key + b"\0"
        value_offsets.append((len(raw_value), len(strs)))
        strs += raw_value + b"\0"

    count = len(keys)
    key_table = 28
    value_table = key_table + 8 * count
    id_block = value_table + 8 * count
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("wb") as handle:
        handle.write(
            struct.pack(
                "Iiiiiii",
                0x950412DE,
                0,
                count,
                key_table,
                value_table,
                0,
                0,
            )
        )
        for length, offset in key_offsets:
            handle.write(struct.pack("II", length, id_block + offset))
        for length, offset in value_offsets:
            handle.write(
                struct.pack("II", length, id_block + len(ids) + offset)
            )
        handle.write(ids)
        handle.write(strs)


def main(argv):
    if len(argv) != 3:
        print("usage: compile_po.py <input.po> <output.mo>")
        return 2
    source = Path(argv[1])
    target = Path(argv[2])
    write_mo(parse_po(source), target)
    print(f"compiled {source} -> {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
