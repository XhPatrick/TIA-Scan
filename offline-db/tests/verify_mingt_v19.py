"""Replay the MingT V19 member comparison, keeping historical and V21 evidence separate."""

import argparse
from contextlib import closing
import csv
import json
from pathlib import Path
from shutil import copyfile
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory

from check_native_catalog import native_inventory
from verify_openness import DTL_FIELDS, XML_ONLY_GAP, canonical, operand, verify
from verify_standard_db_addresses import interface_xml
from verify_v20_compiler_db_visibility import offsets, u32


PLC = "HQScan_TestPLC"


def check_inventory(fixture, project, db):
    # The old scanner skipped DB9. Its block diagnostics still identify the layout.
    report = json.loads((fixture / "scan-output-fastcapture/report.json").read_text(encoding="utf-8-sig"))
    device = "HQScan_CPU/" + PLC
    assert report["projectCount"] == report["plcCount"] == 1 and report["plcNames"] == [device]
    history = []
    for block in report["dataBlockDiagnostics"]:
        assert block["plcName"] == device and block["memoryLayout"] in ("standard", "optimized")
        history.append((PLC, block["dbNo"], block["blockName"], block["memoryLayout"] == "optimized"))
    current = db.execute("SELECT plc,db_number,db_name,optimized FROM blocks ORDER BY db_number").fetchall()
    assert len(current) == 12 and current == sorted(history) == sorted(row for _, row in native_inventory(project))


def check_native_type(project):
    # These object IDs belong only to this fixture. Read the stored interface and
    # the separate offset table directly, without using scanner-derived field data.
    system = project.parent / "System"
    index = offsets((system / "PEData.idx").read_bytes())
    store = (system / "PEData.plf").read_bytes()

    def links(record, relation):
        start = record + u32(store, record + 76)
        count, = struct.unpack_from("<H", store, start + 2)
        relations = struct.iter_unpack("<IIQ", store[start + 4:start + 4 + 16 * count])
        return [(kind, key) for link, kind, key in relations if link == relation]

    dtl = (0x22160C, 0x1022)
    definition = interface_xml(store, index[dtl])
    table = definition.find("Offsets")
    assert int(table.get("stdSize")) == 96
    assert [int(pos.get("o")) for pos in table.findall("o")] == [8 * byte for _, _, byte in DTL_FIELDS]
    types = {"0x02000035": "UInt", "0x02000034": "USInt", "0x02000036": "UDInt"}
    fields = [(m.get("Name"), types[m.get("RID")], int(m.get("StdO"))) for m in definition.findall("Member")]
    assert fields == [(name, kind, byte * 8) for name, kind, byte in DTL_FIELDS]
    assert sorted(links(index[dtl], 0x222610)) == [(0x22160C, 0x101B), (0x22160C, 0x2443)]
    for owner, name, first, after in [(0x101B, "CalendarStruct", 208, 304), (0x2443, "DTLs", 1952, 2144)]:
        record = index[0x22160C, owner]
        declaration = interface_xml(store, record)
        member = declaration.find(f"Member[@Name='{name}']")
        assert links(record, 0x22260F)[int(member.get("SubPartIndex"))] == dtl
        assert int(member.get("StdO")) == first
        assert int(declaration.find("Member[@Name='After']").get("StdO")) == after


def check_editor(editor, db):
    # Cross-version corroboration only. Include neighbors to check both array boundaries.
    for number, size in [(4, 14), (11, 72)]:
        expected = []
        with (editor / f"db{number}.tsv").open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream, delimiter="\t"):
                assert row["project"] == "v19-peek-test-project-v3_V21" and int(row["db"]) == number
                byte, bit = map(int, row["position"].split("."))
                start = byte * 8 + bit
                expected.append((row["plc"], row["block"], row["section"], row["path"],
                                 canonical(row["type"]), start, operand(number, row["type"], start)))
        actual = [(plc, block, part, path, canonical(kind), bit, address)
                  for plc, block, part, path, kind, bit, address in db.execute(
                      "SELECT plc,db_name,section,path,data_type,layout_bit,absolute_address "
                      "FROM members WHERE db_number=?", (number,))]
        assert len(expected) == size and sorted(expected) == sorted(actual), set(expected) ^ set(actual)


def replay(engine, fixture, editor, work):
    project = fixture / "project/MingT.ap19"
    snapshot = work / "result.sqlite"
    subprocess.run([engine, "read", project, snapshot], check=True)
    exports = list((fixture / "raw-export-capture-fast").rglob("*.xml"))
    assert len(exports) == 11
    exports.append(fixture / "evidence/tia_export/xml/BLOCK_0009_HQScan_OptimizedNegative.xml")
    for export in exports:
        copyfile(export, work / export.name)
    with closing(sqlite3.connect(snapshot.as_uri() + "?mode=ro", uri=True)) as db:
        report = verify(argparse.Namespace(project=project, xml_dir=work, plc=PLC), db)
        assert not report["differences"] and report["incomplete"] == [XML_ONLY_GAP], report
        assert report["counts"] == dict(blocks=12, paths_and_types=260, offsets=255, operands=255,
                                        symbolic=5, dtl_components=24), report
        assert db.execute("SELECT COUNT(*) FROM members").fetchone() == (284,)
        check_inventory(fixture, project, db)
        check_native_type(project)
        check_editor(editor, db)
    print("V19: 12 DBs, 260 declarations and 24 DTL components matched. V21 editor: 86 rows matched.")
    print("Openness evidence incomplete:", report["incomplete"][0])


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable comparison assertions.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--editor", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        replay(args.engine.resolve(), args.fixture.resolve(), args.editor.resolve(), Path(temp).resolve())
