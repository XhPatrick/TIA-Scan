"""Verify two V17 SFB8 instance DBs against their own MC7 interface records."""

import argparse
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory


def u32(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def record_offsets(index):
    expected = "c0379b5975e0133d3a88f1f0788e014d8ff082af865ea50eb18a067360f13478"
    assert sha256(index).hexdigest() == expected, "Expected the original WinLC RTX TIA V17 project."
    entries = {}
    pos = 98
    while pos < len(index):
        if u32(index, pos) == 421:
            pos += 421
            continue
        key = struct.unpack_from("<IQ", index, pos)
        entries[key] = u32(index, pos + 29)
        pos += 38
    return entries


def mc7_expected(data, start):
    code = start + u32(data, start + 48)
    extent, iface_size = struct.unpack_from("<II", data, code + 54)
    tail = code + u32(data, code)
    raw = data[tail - iface_size:tail]
    assert extent == 54 and raw[:7] == bytes((11, 8, 0, 22, 0, 0, 0)) and raw[-1] == 0x20
    # The two original active interface documents list these names in declaration order.
    names = ["REQ", "ID", "R_ID", "DONE", "ERROR", "STATUS", "SD_1", "SD_2", "SD_3", "SD_4", "INDEX"]
    scalar = {1: ("Bool", 1, "X"), 4: ("Word", 16, "W"), 6: ("DWord", 32, "D"), 22: ("Any", 80, None)}
    sections = ["Input", "Output", "InOut", "Static"]
    rows = []
    bit = 0
    last = None
    for name, (kind, section) in zip(names, struct.iter_unpack("BB", raw[7:-1]), strict=True):
        typ, bits, unit = scalar[kind]
        if section != last or kind != 1:
            bit = (bit + 15) // 16 * 16
        addr = f"DB8.DB{unit}{bit // 8}" if unit else None
        if unit == "X":
            addr += f".{bit % 8}"
        rows.append((sections[section - 1], name, typ, bit, addr, "absolute" if addr else "layout-only"))
        bit += bits
        last = section
    assert bit == extent * 8
    return rows


def check_rows(snapshot, plc, expected):
    with closing(sqlite3.connect(snapshot.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT section,path,data_type,layout_bit,absolute_address,address_status FROM members "
                          "WHERE plc=? AND db_number=8 ORDER BY layout_bit", (plc,)).fetchall()
    assert rows == expected, (plc, rows)


def main(engine, project, work):
    index = (project.parent / "System/PEData.idx").read_bytes()
    original = (project.parent / "System/PEData.plf").read_bytes()
    records = record_offsets(index)
    controls = {"SoftSPS-Link-UA": 0x2CED, "PLC_1-copy": 0x6217}
    full, export = work / "full.sqlite", work / "export.sqlite"
    subprocess.run([engine, "read", project, full], check=True)
    subprocess.run([engine, "export", full, export, "--db", "8"], check=True)
    for plc, binary in controls.items():
        expected = mc7_expected(original, records[(0x22100B, binary)])
        for snap in (full, export):
            check_rows(snap, plc, expected)

    # Each CPU has a local SFB8 object. Both point to the same library, so a
    # name/number-only reader would accept the other CPU's otherwise identical FB.
    duplicate = work / project.name
    copyfile(project, duplicate)
    system = work / "System"
    system.mkdir()
    (system / "PEData.idx").write_bytes(index)
    first_db = records[(0x221002, 0x2CEA)]
    links = first_db + u32(original, first_db + 132)
    count = struct.unpack_from("<H", original, links + 2)[0]
    owner_slot, = [slot for slot in range(links + 4, links + 4 + count * 16, 16)
                   if struct.unpack_from("<IIQ", original, slot) == (0x2204c, 0x221001, 0x5d47)]
    compiled = records[(0x22100B, 0x2CED)]
    body = compiled + u32(original, compiled + 48)
    # Swap the first ANY MC7 storage type, preserving the wrapper and other DB.
    first_any = body + u32(original, body) - 30 + 7 + 6 * 2
    assert original[first_any:first_any + 2] == bytes((22, 3))
    for index, (pos, value) in enumerate(((owner_slot + 8, struct.pack("<Q", 0x628C)), (first_any, bytes((4,))))):
        changed = bytearray(original)
        changed[pos:pos + len(value)] = value
        (system / "PEData.plf").write_bytes(changed)
        bad, good = work / f"rejected-{index}.sqlite", work / f"control-{index}.sqlite"
        p = subprocess.run([engine, "read", duplicate, bad, "--plc", "SoftSPS-Link-UA", "--db", "8"],
                           encoding="utf-8", capture_output=True)
        assert p.returncode != 0 and not bad.exists(), p.stderr
        subprocess.run([engine, "read", duplicate, good, "--plc", "PLC_1-copy", "--db", "8"], check=True)
        check_rows(good, "PLC_1-copy", mc7_expected(original, records[(0x22100B, 0x6217)]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        main(args.engine.resolve(), args.project.resolve(), Path(folder))
    print("Both MC7 instances, the export, and both isolated rejection controls passed.")
