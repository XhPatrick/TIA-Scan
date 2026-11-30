"""Check the DK9 V21 standard connection, diagnostic and send/receive DBs."""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
from shutil import copy2
import sqlite3
import subprocess
from tempfile import TemporaryDirectory


NUMBERS = (1020, 1049, 1081, 1082, 1084, 1085, 1901, 10088)


def check_snapshot(snapshot):
    with closing(sqlite3.connect(snapshot.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        def point(number, path, expected):
            row = db.execute("SELECT data_type,layout_bit,absolute_address,address_status FROM members "
                             "WHERE db_number=? AND path=?", (number, path)).fetchone()
            assert row == expected, (snapshot, number, path, row, expected)

        # TCON_IP_v4's own value area contains a 14-byte description. CONNECT on
        # TSEND_C/TRCV_C instead references a caller-supplied description.
        for path, typ, bit, suffix in (("InterfaceId", "HW_ANY", 0, "W0"), ("ID", "CONN_OUC", 16, "W2"),
                                       ("ConnectionType", "Byte", 32, "B4"), ("ActiveEstablished", "Bool", 40, "X5.0"),
                                       ("RemotePort", "UInt", 80, "W10"), ("LocalPort", "UInt", 96, "W12")):
            point(10088, "CONNECT." + path, (typ, bit, "DB10088.DB" + suffix, "absolute"))
        for index in range(1, 5):
            byte = 5 + index
            point(10088, f"CONNECT.RemoteAddress.ADDR[{index}]", ("Byte", byte * 8, f"DB10088.DBB{byte}", "absolute"))
        for fb in ("nfbTSEND_C", "nfbTRCV_C"):
            point(1020, "FB_UDP_TCP_COM_Instance." + fb + ".CONNECT", ("Variant", None, None, "symbolic-only"))

        # The parent FB's machine dictionary locates type-table 2 at byte 166;
        # the HW_ANY field with LID 21 is at byte 12 in that table.
        point(1020, "IstPara.hwHW_ID_EthPort", ("HW_ANY", 178 * 8, "DB1020.DBW178", "absolute"))
        point(1049, "IhwInterface_1", ("HW_INTERFACE", 332 * 8, "DB1049.DBW332", "absolute"))
        point(1049, "fbRead_IP.fbRdrec.RECORD", ("Variant", None, None, "symbolic-only"))
        for operation in ("Read_Data_Record", "Write_Data_Record"):
            point(1901, "fbE2M_1500_AIEnergyMeter_DRV." + operation + ".RECORD",
                  ("Variant", None, None, "symbolic-only"))
        states = dict(db.execute("SELECT address_status,count(*) FROM members GROUP BY address_status"))
        assert states == {"absolute": 5850, "layout-only": 41, "symbolic-only": 1553}, states

        # All assigned addresses were independently rebuilt from the project's
        # StdO paths, member RIDs and bounds; include spelling, type and bits.
        rows = sorted(db.execute("SELECT db_number,path,data_type,layout_bit,absolute_address FROM members "
                                 "WHERE absolute_address IS NOT NULL"))
        data = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()
        assert hashlib.sha256(data).hexdigest() == "3d9c0435b4dcf961e02a28a091322f89d888018c1077c4513d1e5e3ae7fdb2b7"


def check_legacy_variant(engine, snapshot, work):
    paths = ("FB_UDP_TCP_COM_Instance.nfbTSEND_C.CONNECT", "FB_UDP_TCP_COM_Instance.nfbTRCV_C.CONNECT")
    for policy in (0, 2, 3):
        source = work / f"old-{policy}.sqlite"
        output = work / f"reopened-{policy}.sqlite"
        copy2(snapshot, source)
        with closing(sqlite3.connect(source)) as db, db:
            if policy:
                db.execute("UPDATE db_operand_policy_v1 SET version=?", (policy,))
            else:
                db.execute("DROP TABLE db_operand_policy_v1")
            # Both forms look internally consistent. STEP 7 VARIANT formals have no value storage in an IDB.
            for path, address, state in zip(paths, ("DB1020.DBB104", None), ("absolute", "layout-only"), strict=True):
                assert db.execute("UPDATE leaves SET layout_bit=832,absolute_address=?,address_status=? "
                                  "WHERE path=? AND data_type='Variant' AND block_id=(SELECT id FROM blocks WHERE db_number=1020)",
                                  (address, state, path)).rowcount == 1
        before = hashlib.sha256(source.read_bytes()).digest()
        subprocess.run([engine, "export", source, output], check=True, timeout=120)
        check_snapshot(output)
        for path in paths:
            row, = map(json.loads, subprocess.check_output([engine, "list", source, "--db", "1020", "--contains", path]).splitlines())
            assert (row["layout_bit"], row["absolute_address"], row["address_status"]) == (None, None, "symbolic-only")
        assert hashlib.sha256(source.read_bytes()).digest() == before


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        work = Path(folder)
        scope, scan, export = work / "scope.json", work / "scan.sqlite", work / "export.sqlite"
        scope.write_text(json.dumps({"standard_only": True, "blocks": [
            {"plc": "630TJH3-DK9", "db_number": n} for n in NUMBERS]}), encoding="utf-8")
        subprocess.run([args.engine, "review-project", args.project, scan, scope], check=True, timeout=120)
        subprocess.run([args.engine, "review-export", scan, export], check=True, timeout=120)
        check_snapshot(scan)
        check_snapshot(export)
        check_legacy_variant(args.engine, export, work)
    print("DK9 V21 communication operands and reference controls passed in all eight DBs and the reopened export.")
