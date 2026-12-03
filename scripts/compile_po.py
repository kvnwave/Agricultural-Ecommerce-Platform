#!/usr/bin/env python
"""Compile a .po catalog to .mo without gettext/msgfmt.

The development machines do not ship gettext, so the committed catalog is
compiled by this small, dependency-free writer. It handles the subset the
project uses: one msgid/msgstr pair per entry, a plural entry with
``msgid_plural`` and ``msgstr[N]`` lines, blank lines between entries and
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


_ESCAPES = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    '"': '"',
    "\\": "\\",
}


def unquote(value):
    """Undo the PO string escapes without corrupting UTF-8 text.

    The previous implementation decoded the whole value with
    ``unicode_escape``, which treated the UTF-8 bytes of a character such as
    an em dash as Latin-1 and produced a msgid no lookup could ever match.
    """

    value = value.strip()
    if not (value.startswith('"') and value.endswith('"')):
        return value
    value = value[1:-1]
    out = []
    index = 0
    while index < len(value):
        char = value[index]
        if char == "\\" and index + 1 < len(value):
            out.append(_ESCAPES.get(value[index + 1], value[index + 1]))
            index += 2
        else:
            out.append(char)
            index += 1
    return "".join(out)


def parse_po(path):
    """Return msgid -> text, or msgid -> (msgid_plural, [forms]) for plurals."""

    entries = {}
    msgid = None
    msgid_plural = None
    msgstrs = {}
    state = None

    def flush():
        nonlocal msgid, msgid_plural, msgstrs
        if msgid is not None:
            if msgid_plural is not None:
                forms = [msgstrs[index] for index in sorted(msgstrs)]
                entries[msgid] = (msgid_plural, forms)
            else:
                entries[msgid] = msgstrs.get(0, "")
        msgid = msgid_plural = None
        msgstrs = {}

    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            if msgid is not None:
                flush()
                state = None
            continue
        if line.startswith("#"):
            continue
        if line.startswith("msgid_plural "):
            msgid_plural = unquote(line[13:])
            state = "plural"
        elif line.startswith("msgid "):
            if msgid is not None:
                flush()
            msgid = unquote(line[6:])
            state = "id"
        elif line.startswith("msgstr["):
            index, _, rest = line[7:].partition("]")
            msgstrs[int(index)] = unquote(rest.lstrip())
            state = "str"
        elif line.startswith("msgstr "):
            msgstrs[0] = unquote(line[7:])
            state = "str"
        elif line.startswith('"'):
            if state == "id":
                msgid += unquote(line)
            elif state == "plural":
                msgid_plural += unquote(line)
            elif state == "str":
                index = max(msgstrs) if msgstrs else 0
                msgstrs[index] += unquote(line)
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
        value = entries[key]
        if isinstance(value, tuple):
            # GNU gettext stores a plural entry as msgid NUL msgid_plural and
            # its forms joined by NUL; its reader is what Django looks through.
            plural, forms = value
            key = key + "\0" + plural
            value = "\0".join(forms)
        raw_key = key.encode("utf-8")
        raw_value = value.encode("utf-8")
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
