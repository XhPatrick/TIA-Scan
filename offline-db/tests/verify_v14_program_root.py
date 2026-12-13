"""Check the flagged program root in the CalcOnSCADA_05 V14 originals."""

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
    source = project.parent / "System"
    local = copyfile(project, work / project.name)
    index = offsets(copyfile(source / "PEData.idx", system / "PEData.idx").read_bytes())
    store = copyfile(source / "PEData.plf", system / "PEData.plf")
    raw = store.read_bytes()
    root = index[0x2100E, 0x64B]
    owners = root + u32(raw, root + 72)
    children = root + u32(raw, root + 76)
    assert raw[root + 24:root + 28] == bytes.fromhex("00 00 09 04")
    assert struct.unpack_from("<IIQ", raw, owners + 36) == (0x12003, 0x10101C, 0x579)
    assert struct.unpack_from("<IIQ", raw, children + 20) == (0x22013, 0x221002, 0x308C)

    def run(*args):
        return subprocess.check_output([engine, *args], encoding="utf-8", timeout=120)

    full, selected = work / "full.sqlite", work / "selected.sqlite"
    run("scope", local)
    run("read", local, full)
    run("export", full, selected, "--db", "1")
    # DB1's active declaration adds bTEN[0..15] from the second revision on.
    arrays = [("TEMP", "LReal", 18), ("TEMP2", "LInt", 18), ("TEN", "LReal", 16)]
    if project.name != "CalcOnSCADA_05_20200210_1526.ap14":
        arrays.append(("bTEN", "LReal", 16))
    expected = {(f"{name}[{i}]", kind) for name, kind, count in arrays for i in range(count)}
    for snapshot in (full, selected):
        with closing(sqlite3.connect(snapshot)) as db:
            blocks = db.execute("SELECT db_number,db_name FROM blocks WHERE optimized=1").fetchall()
            assert (1, "NUMs") in blocks and len(blocks) == (4 if snapshot == full else 1)
            assert not db.execute("SELECT 1 FROM members WHERE layout_bit IS NOT NULL OR absolute_address IS NOT NULL").fetchone()
            fields = db.execute("SELECT path,data_type FROM members WHERE db_number=1")
            assert {(path, kind) for path, kind in fields if path.startswith(("TEMP[", "TEMP2[", "TEN[", "bTEN["))} == expected

    # Change the root record state, the target CPU, or its reverse DB1 relation.
    for position in (root + 24, owners + 44, children + 28):
        store.write_bytes(raw[:position] + bytes([raw[position] ^ 1]) + raw[position + 1:])
        rejected = work / "rejected.sqlite"
        result = subprocess.run([engine, "read", local, rejected, "--db", "1"], capture_output=True)
        assert result.returncode and not rejected.exists(), result.stderr
    print(f"{project.name}: {len(expected)} declared elements, export and rejection checks passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path, action="append")
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), project.resolve(), Path(folder))
