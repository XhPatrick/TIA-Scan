"""Verify eight private S7-1500 context arrays and four empty mirror DBs from four V18 projects."""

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

from verify_v20_compiler_db_visibility import offsets, u32


# Each tuple gives the DB number, current DB object, and active Interface document.
# In each document both InterfaceMember_Name and InterfaceMember_Datatype are empty.
REFERENCES = {
    "60a2be93feaa7bd40edc6859ecf1e0bc66f194477bbc12c994424c9f126b0a29":
        [(30002, 2102, 145), (30007, 2244, 178), (30008, 2248, 181)],
    "c7e33f8d9c17cfa74a594ac1cd696d3b6a6b0df0c748791898eb0042b593e889":
        [(30004, 3528, 468), (30009, 3670, 501), (30010, 3674, 504)],
    "d61b3b000084ef16ba32dec5fe769ccac5a565cf1ea0baf26af8d1c263fdc7c3":
        [(30004, 3670, 206), (30009, 3812, 276), (30010, 3816, 279)],
    "e2a56b9e2660147940d6ed046b431bdf9f8f92b0d0111819f573b64c4ffa4722":
        [(30002, 2856, 341), (30007, 2998, 374), (30008, 3002, 377)],
}


def verify(engine, project, work, index_terms):
    index = (project.parent / "System/PEData.idx").read_bytes()
    original = (project.parent / "System/PEData.plf").read_bytes()
    entries = offsets(index)
    rows = REFERENCES[hashlib.sha256(index).hexdigest()]
    if index_terms:
        terms = [line.split("\t") for line in index_terms.read_text("utf-8-sig").splitlines()]
        for _, ident, doc in rows:
            assert [s[2:] for s in terms if s[:2] == ["2232322", str(ident)]] == [[str(doc), "empty", "", ""]]
    for _, ident, _ in rows[1:]:
        b = entries[0x221002, ident]
        link = original.index(struct.pack("<II", 0x22260a, 0x22160c), b, b + u32(original, b))
        declaration = struct.unpack_from("<Q", original, link + 8)[0]
        pos = entries[0x22160c, declaration]
        raw = original[pos:pos + u32(original, pos)]
        assert b'Name="GCTX_DINT" RID="0x02010007"' in raw and raw.count(b'MFlags="0"') == 1
    scope = work / "scope.json"
    scope.write_text(json.dumps({"standard_only": False, "blocks": [
        {"plc": "PLC_1", "db_number": n} for n in [30000, *(x[0] for x in rows)]]}), encoding="utf8")
    scanned, exported = work / "scanned.sqlite", work / "export.sqlite"
    subprocess.run([engine, "review-project", project, scanned, scope], check=True)
    subprocess.run([engine, "review-export", scanned, exported], check=True)
    for file in (scanned, exported):
        with closing(sqlite3.connect(file)) as db:
            assert db.execute("SELECT db_number,optimized FROM blocks ORDER BY db_number").fetchall() == [
                (n, 1) for n in [30000, *(x[0] for x in rows)]]
            assert db.execute("SELECT DISTINCT db_number FROM members").fetchall() == [(30000,)]
            assert db.execute("SELECT data_type,absolute_address FROM members WHERE path='MODE'").fetchone() == ("Bool", None)

    # The remaining source data and all IDs stay valid. Only the Values part's
    # reverse relation points at the other GCTX declaration in the same project.
    current = entries[0x22160c, declaration]
    edges = current + u32(original, current + 76)
    slot = original.index(struct.pack("<II", 0x22260f, 0x22160b), edges, edges + struct.unpack_from("<H", original, edges)[0])
    part_id = struct.unpack_from("<Q", original, slot + 8)[0]
    part = entries[0x22160b, part_id]
    edge = original.index(struct.pack("<IIQ", 0x222610, 0x22160c, declaration), part, part + u32(original, part))
    other_db = entries[0x221002, rows[1][1]]
    other = original.index(struct.pack("<II", 0x22260a, 0x22160c), other_db, other_db + u32(original, other_db))
    changed = bytearray(original)
    changed[edge + 8:edge + 16] = original[other + 8:other + 16]
    clone = work / project.name
    copyfile(project, clone)
    system = work / "System"
    system.mkdir()
    (system / "PEData.idx").write_bytes(index)
    (system / "PEData.plf").write_bytes(changed)
    rejected = work / "rejected.sqlite"
    run = subprocess.run([engine, "read", clone, rejected, "--db", str(rows[-1][0])], capture_output=True)
    assert run.returncode and not rejected.exists(), run.stderr
    control = work / "control.sqlite"
    subprocess.run([engine, "read", clone, control, "--db", str(rows[1][0])], check=True)
    with closing(sqlite3.connect(control)) as db:
        assert db.execute("SELECT count(*) FROM leaves").fetchone() == (0,)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--index-terms", type=Path, help="Tab-separated active Interface document dump")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        verify(args.engine.resolve(), args.project.resolve(), Path(tmp), args.index_terms)
    print(f"{args.project.name}: private compiler DBs, public mode flag, export and reverse-edge rejection passed.")
