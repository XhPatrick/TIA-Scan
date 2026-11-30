"""Compare the DK9 V19/V21 SafetyCompilerBlocksFolder DBs with their active TIA interface documents."""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory

from compare_tia import cli
from verify_v20_compiler_db_visibility import offsets, u32


PLC = "630TJH3-DK9"
INDEX_SHA = {"19": "9bae58d892f16433d8b6992b4ad0258687109578318f7cb512a1f600b6fcf3fd",
             "21": "73952f55f098885b2616b54a990bb8796e37ba52c3aa9959334401726bc397ad"}
# All 32 DBs owned by this project's compiler folder, independent of the spelling of their names.
NUMBERS = (32001, 32002, 32003, 32004, 32005, 32006, 32012, 32013, 32014, 32015, 32023, 32025,
           32026, 32027, 32028, 32029, 32030, 32031, 32032, 32033, 32034, 32035, 32036, 32037,
           32038, 32040, 32041, 32042, 32043, 32044, 32045, 32046)
PREVIOUS_COUNTS = {32001: 322, 32027: 6, 32028: 357, 32029: 1, 32030: 15, 32031: 23, 32032: 56,
                   32033: 12, 32034: 16, 32035: 17, 32038: 273, 32040: 12, 32041: 71, 32042: 5,
                   32043: 12, 32044: 4, 32045: 4, 32046: 6}
CONTROLS = [(30000, "nfbReintegration.ACK_GLOB", "Bool"), (32015, "lnD", "LInt")]


def check(snapshot, baseline=False):
    with closing(sqlite3.connect(snapshot)) as db:
        blocks = db.execute("SELECT plc,db_number,optimized FROM blocks ORDER BY db_number").fetchall()
        assert blocks == [(PLC, n, 1) for n in (30000, *NUMBERS)], blocks
        public = db.execute("SELECT db_number,path,data_type,layout_bit,absolute_address,address_status FROM members "
                            "WHERE db_number IN (30000,32015) ORDER BY db_number").fetchall()
        assert public == [(*row, None, None, "symbolic-only") for row in CONTROLS], public
        counts = dict(db.execute("SELECT db_number,count(*) FROM members WHERE db_number NOT IN (30000,32015) "
                                 "GROUP BY db_number"))
        assert counts == (PREVIOUS_COUNTS if baseline else {}), counts
        if baseline:
            assert sum(counts.values()) == 1212


def read_record(stream, position):
    stream.seek(position)
    size = u32(stream.read(4), 0)
    stream.seek(position)
    return stream.read(size)


def corrupt_controls(engine, project, work, index):
    fixture = work / project.name
    shutil.copyfile(project, fixture)
    system = work / "System"
    system.mkdir()
    (system / "PEData.idx").write_bytes(index)
    store = system / "PEData.plf"
    shutil.copyfile(project.parent / "System/PEData.plf", store)
    current = offsets(index)
    with store.open("rb") as handle:
        context = current[0x22160c, 0x3fef0e]
        declaration = read_record(handle, context)
        flag = context + declaration.index(b'MFlags="0"') + len(b'MFlags="')
        fb = current[0x221001, 0x3fdbb9]
        owner = read_record(handle, fb)
        links = u32(owner, 132)
        end = links + struct.unpack_from("<H", owner, links)[0]
        edge = fb + owner.index(struct.pack("<IIQ", 0x22048, 0x221002, 0x3fe114), links, end) + 8
    for number, position, replacement, error in [
        (32029, flag, b"7", "私有上下文声明不符"), (32002, edge, struct.pack("<Q", 0x3fe116), "归属不符")
    ]:
        with store.open("r+b") as handle:
            handle.seek(position)
            previous = handle.read(len(replacement))
            handle.seek(position)
            handle.write(replacement)
        rejected = work / f"rejected-{number}.sqlite"
        failure = subprocess.run([engine, "read", fixture, rejected, "--plc", PLC, "--db", str(number)],
                                 capture_output=True, encoding="utf8", timeout=120)
        assert (failure.returncode and f"[DB{number}]" in failure.stderr and error in failure.stderr
                and not rejected.exists()), failure.stderr
        control = work / f"public-{number}.sqlite"
        cli(engine, "read", fixture, control, "--plc", PLC, "--db", "32015")
        with closing(sqlite3.connect(control)) as db:
            assert db.execute("SELECT path,data_type FROM members").fetchall() == [("lnD", "LInt")]
        with store.open("r+b") as handle:
            handle.seek(position)
            handle.write(previous)


def verify(engine, project, work, previous):
    version = project.suffix.lower().removeprefix(".ap")
    index = (project.parent / "System/PEData.idx").read_bytes()
    assert hashlib.sha256(index).hexdigest() == INDEX_SHA[version], "Unexpected DK9 engineering project"
    request = work / "scope.json"
    request.write_text(json.dumps({"standard_only": False, "blocks":
                                   [{"plc": PLC, "db_number": n} for n in (30000, *NUMBERS)]}), encoding="utf8")
    if previous:
        baseline = work / "previous.sqlite"
        cli(previous, "review-project", project, baseline, request)
        check(baseline, baseline=True)
    scanned, export, reopened = (work / file for file in ["scan.sqlite", "export.sqlite", "reopened.sqlite"])
    cli(engine, "review-project", project, scanned, request)
    cli(engine, "review-export", scanned, export)
    cli(engine, "review-init", export, reopened)
    for snapshot in (scanned, reopened):
        check(snapshot)
        for query, expected in [("GCTX_DINT", []), ("FB32790_IDB2_C", ['"FB32790_IDB2_C".lnD'])]:
            request.write_text(json.dumps({"action": "page", "query": query}), encoding="utf8")
            page = json.loads(cli(engine, "review", snapshot, request))
            assert [r["symbol"] for r in page["rows"]] == expected, (query, page)
    corrupt_controls(engine, project, work, index)
    print(f"V{version}: 32 compiler DBs, 31 empty, two public controls, reopened export, search, "
          f"private flags and FB ownership verified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--baseline-engine", type=Path, help="Release that emitted the 1,212 private DK9 entries")
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        verify(args.engine.resolve(), args.project.resolve(), Path(temp),
               args.baseline_engine.resolve() if args.baseline_engine else None)
