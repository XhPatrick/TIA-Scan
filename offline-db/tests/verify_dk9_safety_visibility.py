"""Verify the visible safety interface and reference parameters in both original DK9 projects."""

import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory


NUMBERS = (25, 30000, 30003, 30004, 30005, 30006, 30007, 30008, 30011, 30013, 30021, 30023,
           30031, 30033, 30100, 30101, 32000, 32003, 32004, 32005, 32006, 32007, 32009, 32011,
           32012, 32013, 32014, 32015, 32016, 32017, 32018, 32019, 32020, 32021, 32022, 32023,
           32024, 32025, 32026, 32036, 32037)


def check(snapshot):
    digest = sha256()
    with closing(sqlite3.connect(snapshot)) as db:
        assert db.execute("SELECT count(*),sum(optimized) FROM blocks").fetchone() == (41, 41)
        assert db.execute("SELECT count(*),count(layout_bit),count(absolute_address),min(address_status),"
                          "max(address_status) FROM members").fetchone() == (853, 0, 0, "symbolic-only", "symbolic-only")
        for number in NUMBERS:
            digest.update(f"DB{number}\n".encode())
            rows = db.execute("SELECT section,path,data_type FROM members WHERE db_number=? ORDER BY section,path", (number,))
            for section,path,typ in rows:
                digest.update(f"{section}\t{path}\t{typ}\n".encode())
        # The active original V19 and V21 interface indexes each show 906 declaration
        # entries: 853 leaves and 53 container-only parents. Twelve DBs have empty indexes.
        assert digest.hexdigest() == "86aee7970275ee8a8ecdf5b5afcf16b6bc8c98da0aa0a5ed20911dbce4ba3f02"
        assert db.execute("SELECT path,data_type FROM members WHERE db_number=25 AND section='InOut' ORDER BY path").fetchall() == [
            ("interfaceHMI", '"UDT_GlobalHMI"'), ("interfaceUser", '"UDT_GlobalUser"')]
        assert db.execute("SELECT path,data_type FROM members WHERE db_number=30000").fetchall() == [
            ("nfbReintegration.ACK_GLOB", "Bool")]
        assert db.execute("SELECT count(*) FROM members WHERE db_number=32003").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM members WHERE db_number=32007 AND section IN ('Input','Output')").fetchone() == (11,)


def verify(engine, project, work):
    scope = work / "scope.json"
    scope.write_text(json.dumps({"standard_only": False, "blocks": [
        {"plc":"630TJH3-DK9", "db_number": n} for n in NUMBERS]}), encoding="utf-8")
    scan, export = work / "scan.sqlite", work / "export.sqlite"
    subprocess.run([engine, "review-project", project, scan, scope], check=True)
    subprocess.run([engine, "review-export", scan, export], check=True)
    check(scan)
    check(export)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--project", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        verify(args.engine.resolve(), args.project.resolve(), Path(tmp))
    print("Verified 41 optimized DBs and 853 visible leaves on scan and export.")
