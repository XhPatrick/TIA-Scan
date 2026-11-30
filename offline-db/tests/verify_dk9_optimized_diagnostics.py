"""Check the DK9 V19/V21 optimized Modbus and diagnostic instance interfaces."""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory


# Checked against the active Interface documents of each original project.
# These digests include the complete declaration path, section, and type.
EXPECTED = {
    14: (13309, "091eeafb811d3c9ae8a5f78c6613d53730090bca02e57f45dcf240fdc1a1967c"),
    24: (1169, "3310179d872f4dae2de7ab16596c2d4ca7c5d6bfb108e3c8320a83c4674205b2"),
    26: (180, "7cf45193e8d594b52286753c5e4d8e8a80a644d83c349228859f629abcc234fe"),
    27: (116, "d52bccdeeb1838c48354dbe7f79824f4fae7e68903a93b6d22cd51de25926a0a"),
    67: (348, "114ebedcf2cb32698f306ae01be4136ed3ee761718ebeb464d601ac06ec5dcba"),
    76: (348, "114ebedcf2cb32698f306ae01be4136ed3ee761718ebeb464d601ac06ec5dcba"),
}


def verify(snapshot):
    with closing(sqlite3.connect(snapshot.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        assert dict(db.execute("SELECT db_number,optimized FROM blocks")) == dict.fromkeys(EXPECTED, 1)
        for number, (count, digest) in EXPECTED.items():
            rows = sorted(db.execute("SELECT section,path,data_type FROM members WHERE db_number=?", (number,)))
            data = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()
            assert (len(rows), hashlib.sha256(data).hexdigest()) == (count, digest), (number, len(rows))
        assert db.execute("SELECT count(*) FROM members WHERE layout_bit IS NOT NULL "
                          "OR absolute_address IS NOT NULL OR address_status != 'symbolic-only'").fetchone() == (0,)
        # The caller supplies this UDT by reference. Program_Alarm is listed as a
        # static instance in the DB, while its instruction parameters belong to the call.
        for number, path, typ in ((24, "PLCDiagDataHMI", '"UDT_PLCDiag"'),
                                  (27, "instAlarm1To8.instAlarm1", "Program_Alarm"),
                                  (67, "CONNECT", "Variant"), (76, "MB_DATA_PTR", "Variant")):
            assert db.execute("SELECT data_type FROM members WHERE db_number=? AND path=?",
                              (number, path)).fetchall() == [(typ,)]
            assert not db.execute("SELECT 1 FROM members WHERE db_number=? AND path GLOB ?",
                                  (number, path + ".*")).fetchone()
        assert not db.execute("SELECT 1 FROM members WHERE db_number=26 AND "
                              "(path GLOB '*.Range' OR path GLOB '*.Subrange' OR path GLOB '*.GMA.*')").fetchone()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--project", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        work = Path(folder)
        scope, scan, export = work / "scope.json", work / "scan.sqlite", work / "export.sqlite"
        scope.write_text(json.dumps({"standard_only": False, "blocks": [
            {"plc": "630TJH3-DK9", "db_number": number} for number in EXPECTED]}), encoding="utf-8")
        subprocess.run([args.engine, "review-project", args.project, scan, scope], check=True, timeout=120)
        subprocess.run([args.engine, "review-export", scan, export], check=True, timeout=120)
        verify(scan)
        verify(export)
    print("Six optimized DBs matched the checked interfaces after scanning and reopening the export.")
