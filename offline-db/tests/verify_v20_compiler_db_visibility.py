"""Check V20 compiler DBs against the active empty interface documents in two S7-1200 projects."""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
from shutil import copyfile
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory


def u32(raw, pos):
    return struct.unpack_from("<I", raw, pos)[0]


def offsets(index):
    entries = {}
    pos = 98
    while pos < len(index):
        if u32(index, pos) == 421 and u32(index, pos + 4) == 0x70014:
            pos += 421
            continue
        entries[struct.unpack_from("<IQ", index, pos)] = u32(index, pos + 29)
        pos += 38
    return entries


def verify(engine, project, work):
    index = (project.parent / "System/PEData.idx").read_bytes()
    original = (project.parent / "System/PEData.plf").read_bytes()
    checksum = hashlib.sha256(index).hexdigest()
    if checksum == "41a36309a1645450fff4f77e88d0e4c6c501269a0d4a63536a7f82af5f9bf539":
        # Active DB documents 1398, 1401, 1407, 1410 and 1413 contain zero member terms.
        numbers = [30007, 30008, 30011, 30012, 30020]
        context_id, info_size = 0x8fd, 7
    else:
        assert checksum == "e6fbb75cfc59502ecc0cdd2630cbe5e89a33d3c479508e81ada77ece269dd7dd"
        # Documents 2584–2638 (contexts) and 2662, 2668, 2674, 2680, 2686 (mirrors).
        numbers = [30007, 30008, 30009, 30010, 30011, 30015, 30016, 30017, 30023, 30025, 30026,
                   30027, 30029, 30030, 30031, 30032, 30033, 30034, 30035, 30036, 30037, 30038]
        context_id, info_size = 0x91f, 10
    scope = work / "scope.json"
    scope.write_text(json.dumps({"standard_only": False, "blocks": [
        {"plc": "PLC_1", "db_number": n} for n in [30001, *numbers]]}), encoding="utf8")
    scanned, exported = work / "scanned.sqlite", work / "export.sqlite"
    subprocess.run([engine, "review-project", project, scanned, scope], check=True)
    subprocess.run([engine, "review-export", scanned, exported], check=True)
    for file in (scanned, exported):
        with closing(sqlite3.connect(file)) as db:
            assert db.execute("SELECT db_number,optimized FROM blocks ORDER BY db_number").fetchall() == [
                (n, 1) for n in [30001, *numbers]]
            assert db.execute("SELECT db_number,count(*) FROM members GROUP BY db_number").fetchall() == [(30001, info_size)]
            assert ("HardwareSignature", "DWord", None) in db.execute("SELECT path,data_type,absolute_address FROM members")

    clone = work / project.name
    copyfile(project, clone)
    system = work / "System"
    system.mkdir()
    (system / "PEData.idx").write_bytes(index)
    entries = offsets(index)
    context = entries[0x22160c, context_id]
    flag = original.index(b'MFlags="0"', context, context + u32(original, context)) + len(b'MFlags="')
    cases = [(30007, flag, b"7", "私有上下文声明不符")]
    if info_size == 10:
        # FB18_C no longer points back to DB41_C, while that DB still links to FB18_C.
        fb = entries[0x221001, 0x1bb29]
        reverse = fb + u32(original, fb + 132)
        reverse_size = struct.unpack_from("<H", original, reverse)[0]
        edge = original.index(struct.pack("<IIQ", 0x22048, 0x221002, 0x1bb55), reverse, reverse + reverse_size)
        cases.append((30029, edge + 8, struct.pack("<Q", 0x1bb59), "归属不符"))
    for n, pos, change, reason in cases:
        data = bytearray(original)
        data[pos:pos + len(change)] = change
        (system / "PEData.plf").write_bytes(data)
        output = work / f"rejected-{n}.sqlite"
        run = subprocess.run([engine, "read", clone, output, "--db", str(n)], capture_output=True, encoding="utf8")
        assert run.returncode != 0 and reason in run.stderr and not output.exists(), run.stderr
        control = work / f"control-{n}.sqlite"
        subprocess.run([engine, "read", clone, control, "--db", "30001"], check=True)
        with closing(sqlite3.connect(control)) as db:
            assert db.execute("SELECT count(*) FROM leaves").fetchone() == (info_size,)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        verify(args.engine.resolve(), args.project.resolve(), Path(tmp))
    print(f"{args.project.name} compiler interfaces, public system data, and rejected mismatches passed.")
