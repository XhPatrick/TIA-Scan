"""Check all twelve optimized IEC_COUNTER instances in the S7-1200 V15.1 Factory IO project."""

import argparse
from contextlib import closing
from pathlib import Path
from shutil import copyfile
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory

from verify_v20_compiler_db_visibility import offsets, u32


def verify(engine, project, work):
    system = work / "System"
    system.mkdir()
    local = copyfile(project, work / project.name)
    original = project.parent / "System"
    index = offsets(copyfile(original / "PEData.idx", system / "PEData.idx").read_bytes())
    store = copyfile(original / "PEData.plf", system / "PEData.plf")
    raw = store.read_bytes()

    # The shared 48-bit library declares six Bool at offsets 0–5 and two Int at 16 and 32.
    fields = {**dict.fromkeys(("CU", "CD", "R", "LD", "QU", "QD"), "Bool"), "PV": "Int", "CV": "Int"}
    snapshot, exported = work / "full.sqlite", work / "export.sqlite"
    subprocess.run([engine, "read", local, snapshot], check=True)
    subprocess.run([engine, "export", snapshot, exported], check=True)
    for path in (snapshot, exported):
        with closing(sqlite3.connect(path)) as db:
            blocks = db.execute("SELECT db_number,optimized FROM blocks WHERE db_name LIKE 'IEC_Counter%'")
            assert sorted(blocks) == [(n, 1) for n in (23, *range(29, 40))]
            for number in (23, *range(29, 40)):
                rows = db.execute("SELECT path,data_type,layout_bit,absolute_address,address_status "
                                  "FROM members WHERE db_number=?", (number,))
                assert sorted(rows) == sorted((k, v, None, None, "symbolic-only") for k, v in fields.items())

    # DB23 (0x683D) binds to this CPU's SDT 0x683B and library 0x6424 via interface 0x683F.
    library = index[0x22160C, 0x6424]
    sdt = index[0x221004, 0x683B]
    name = sdt + u32(raw, sdt + 100)
    name += u32(raw, name + 38) + 1
    assert raw[name:name + 11] == b"IEC_COUNTER"
    reverse = struct.pack("<IIQ", 0x222017, 0x221002, 0x683D)
    edge = raw.index(reverse, sdt, sdt + u32(raw, sdt)) + 8
    end = library + u32(raw, library)
    version = raw.index(b"/1.0.1/", library, end) + 5
    count_type = raw.index(b'Name="PV" RID="0x02000005"', library, end) + len(b'Name="PV" RID="0x0200000')
    for pos, replacement in ((name, b"X"), (edge, bytes(8)), (version, b"9"), (count_type, b"7")):
        store.write_bytes(raw[:pos] + replacement + raw[pos + len(replacement):])
        rejected = work / "invalid.sqlite"
        result = subprocess.run([engine, "read", local, rejected, "--db", "23"], capture_output=True)
        assert result.returncode and not rejected.exists(), result.stderr


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        verify(args.engine.resolve(), args.project.resolve(), Path(folder))
        print("S7-1200 V15.1 counters, export and rejection checks passed.")
