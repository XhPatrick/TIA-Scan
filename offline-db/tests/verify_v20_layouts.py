"""Check V20 array bounds, repeated instances and fixed timer addresses against original projects.

Reference projects (supply each extracted .ap20 with --project):
https://www.mhj-wiki.de/en/grafcet-studio/device-grafcet-engine-1200-1500/
https://github.com/hamed-saber-de/Smart-Warehouse-Automation/tree/ad46113a3bd948179c94f7182bdba383618a47fa
https://github.com/mohammadHamdan96-Eng/ThreeTank-TIA-Automation/tree/29ebc48e3180cfb4f57af55128c297b30f4238b1
https://github.com/ylicloud/checkPLC/tree/11716cf1ff4c3a30b01052477a83a4c7b85456f1
https://github.com/madallin/Water-Bottling-Automation/tree/16a20b9b8a74011b232145bb1e637542e1acf64f/Automatizare_Imbuteliere
"""

import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import struct
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from compare_tia import cli


def verify_grafcet(engine, project, folder):
    # From each CPU's own CommandInterpreter FB declaration: bound constants and
    # first-element bit offsets inside Static (the section itself starts at bit 32).
    classic = (1024, 2200, (0, 8208, 16416, 51776, 51808, 52160))
    layouts = {
        "S7-1200-FW4.2 Grafcet-Engine": classic,
        "S7-1200-FW4.7 Grafcet-Engine": classic,
        "S7-1200-G2 Grafcet-Engine": (2048, 3000, (0, 16400, 32800, 80960, 80992, 81344)),
        "S7-1500-Grafcet-Engine": (1024, 7000, (0, 8208, 16416, 128576, 128608, 128960)),
    }
    output = folder / "command.sqlite"
    cli(engine, "read", project, output, "--db", "20101")
    expected = {}
    for plc, (buffer_end, code_end, starts) in layouts.items():
        fields = [("Data", buffer_end, "Byte", "B", 8), ("DataOld", buffer_end, "Byte", "B", 8),
                  ("Code", code_end, "Word", "W", 16), ("BracketStack", 10, "Bool", "X", 1),
                  ("AnalogStackAkku", 10, "Real", "D", 32), ("AnalogStackNeutral", 10, "Bool", "X", 1)]
        for (name, bound, dtype, unit, width), start in zip(fields, starts, strict=True):
            for i in range(bound + 1):
                bit = 32 + start + i * width
                address = f"DB20101.DB{unit}{bit // 8}" + (f".{bit % 8}" if unit == "X" else "")
                expected[plc, f"{name}[{i}]"] = (dtype, bit, address, "absolute")
    with closing(sqlite3.connect(output)) as db:
        actual = {(plc, path): (dtype, bit, addr, state) for plc, path, dtype, bit, addr, state in
                  db.execute("SELECT plc,path,data_type,layout_bit,absolute_address,address_status "
                             "FROM members WHERE instr(path,'[')>0")}
    assert actual == expected
    print(f"{project.name}: {len(expected)} array elements matched four original V20 FB layouts.")


def verify_optimized(engine, project, folder, groups):
    # The original interface binds these distinct Static names to the same user FB.
    for number, expected_groups in groups.items():
        output = folder / f"db{number}.sqlite"
        cli(engine, "read", project, output, "--db", str(number))
        with closing(sqlite3.connect(output)) as db:
            assert db.execute("SELECT optimized FROM blocks").fetchall() == [(1,)]
            rows = db.execute("SELECT path,data_type,layout_bit,absolute_address,address_status FROM members").fetchall()
        assert all((bit, addr, state) == (None, None, "symbolic-only") for _, _, bit, addr, state in rows)
        for names, count in expected_groups:
            siblings = [{(path[len(name) + 1:], dtype) for path, dtype, *_ in rows if path.startswith(name + ".")}
                        for name in names]
            assert len(siblings[0]) == count and all(fields == siblings[0] for fields in siblings[1:]), (number, names)
        print(f"{project.name} DB{number}: {len(rows)} symbolic points; repeated user FB instances retained.")


def verify_io(engine, project, folder):
    # The author's web/app/db_layout.py in the pinned commit defines the wire format.
    # The V20 project binds DB_IO_Config and DB_IO_Runtime to DB10 and DB11.
    digital = [("Enable", "Bool", 0), ("StartAddr", "UInt", 2), ("ChannelCount", "USInt", 4), ("Reserved", "USInt", 5)]
    analog = digital + [("RawFull", "Int", 6), ("EngMax_mA", "Real", 8), ("EngMin_mA", "Real", 12)]
    expected = {}
    for group, start, stride, fields in (("DI", 0, 6, digital), ("DQ", 120, 6, digital),
                                        ("AI", 240, 16, analog), ("AQ", 560, 16, analog)):
        for i in range(20):
            for field, dtype, offset in fields:
                expected[10, f"{group}[{i+1}].{field}"] = (dtype, start + stride * i + offset)
    for i in range(20):
        expected[11, f"DQ_Force[{i+1}]"] = ("DWord", 4 * i)
    for i in range(160):
        expected[11, f"AQ_mA[{i+1}]"] = ("Real", 80 + 4 * i)
    expected[11, "Heartbeat"] = ("UInt", 720)
    units = {"Bool": "X", "USInt": "B", "UInt": "W", "Int": "W", "DWord": "D", "Real": "D"}
    output = folder / "quality-io.sqlite"
    cli(engine, "read", project, output)
    with closing(sqlite3.connect(output)) as db:
        assert db.execute("SELECT plc,db_number,db_name,optimized FROM blocks ORDER BY db_number").fetchall() == [
            ("PLC_1", 10, "DB_IO_Config", 0), ("PLC_1", 11, "DB_IO_Runtime", 0)]
        rows = db.execute("SELECT db_number,path,data_type,layout_bit,absolute_address,address_status FROM members")
        actual = {(n, path): (t, bit, address, state) for n, path, t, bit, address, state in rows}
    assert expected.keys() == actual.keys()
    for (n, path), (dtype, byte) in expected.items():
        addr = f"DB{n}.DB{units[dtype]}{byte}" + (".0" if dtype == "Bool" else "")
        assert actual[n, path] == (dtype, byte * 8, addr, "absolute"), (n, path, actual[n, path], addr)
    print(f"{project.name}: all 621 V20 points matched the author's byte protocol (440 in DB10 and 181 in DB11).")


def verify_bottling_timers(engine, project, folder):
    system = project.parent / "System"
    index = (system / "PEData.idx").read_bytes()
    store = (system / "PEData.plf").read_bytes()
    assert sha256(index).hexdigest() == "ee64af8330a6c435df50a918c22d6590890bb67a7674c3acd3c19e2e7545ed57"
    assert sha256(store).hexdigest() == "9c2772abce88704d7ce51755a5f65aa1413ce1cca0f4c1e436b053d06f61aeee"

    # The pinned index points to DB3's compiled DB. Property 4 of field 68 is its initial data image.
    entry = 27420
    assert struct.unpack_from("<IQ", index, entry) == (0x221011, 0x2d05)
    record, = struct.unpack_from("<I", index, entry + 29)
    assert struct.unpack_from("<IQ", store, record + 4) == (0x221011, 0x2d05)
    field, = struct.unpack_from("<I", store, record + 68)
    prop, = struct.unpack_from("<I", store, record + field + 4)
    packet = record + field + prop
    assert store[packet:packet + 2] == bytes((71, 0))  # Single-byte packet length, uncompressed.
    end_byte, = struct.unpack_from("<I", store, packet + 2)

    # The FB's compiled descriptors for LID 25 and 26 store byte 14 and 30.
    # The current IEC_TIMER 1.0.8 interface gives stdSize=128 bits and the four offsets below.
    starts = (("Timer_Umplere", 14), ("Timer_Banda", 30))
    assert starts[0][1] + 16 == starts[1][1] and starts[1][1] + 16 == end_byte
    expected = {}
    for timer, start in starts:
        for member, dtype, relative in (("PT", "Time", 32), ("ET", "Time", 64), ("IN", "Bool", 97), ("Q", "Bool", 98)):
            bit = 8 * start + relative
            addr = f"DB3.DBX{bit // 8}.{bit % 8}" if dtype == "Bool" else f"DB3.DBD{bit // 8}"
            expected[f"{timer}.{member}"] = (dtype, bit, addr, "absolute")

    source, review = folder / "db3.sqlite", folder / "review.sqlite"
    export, request = folder / "timers.sqlite", folder / "request.json"
    cli(engine, "read", project, source, "--plc", "PLC_1", "--db", "3")
    cli(engine, "review-init", source, review)
    for timer, _ in starts:
        request.write_text(json.dumps({"action": "page", "query": f'"FB2_Secventa".{timer}'}), encoding="utf8")
        page = json.loads(cli(engine, "review", review, request))
        assert page["total"] == 4 and {r["path"] for r in page["rows"]} == {
            path for path in expected if path.startswith(timer + ".")}
    request.write_text(json.dumps({"query": "Timer_"}), encoding="utf8")
    cli(engine, "review-export", review, export, request)
    reopened = folder / "reopened.sqlite"
    cli(engine, "review-init", export, reopened)
    for file in (source, reopened):
        with closing(sqlite3.connect(file)) as db:
            assert db.execute("SELECT plc,db_number,db_name,optimized FROM blocks").fetchall() == [
                ("PLC_1", 3, "FB2_Secventa", 0)]
            rows = db.execute("SELECT path,data_type,layout_bit,absolute_address,address_status FROM members")
            actual = {p: (t, b, a, s) for p, t, b, a, s in rows if file == reopened or p.startswith("Timer_")}
            assert actual == expected
    print(f"{project.name} DB3: eight timer operands verified at both instance bases and the {end_byte}-byte DB boundary.")


def verify(engine, project, folder):
    assert project.suffix.lower() == ".ap20"
    name = ET.parse(project).getroot().get("Name")
    if name == "GRAFCET-Engine-1200-1500-1200-G2-TIA--V20":
        verify_grafcet(engine, project, folder)
    elif name == "Smart_Warehouse":
        verify_optimized(engine, project, folder, {number: [([f"Z{i}" for i in range(1, count + 1)], 15)]
                                                   for number, count in ((6, 6), (11, 5), (16, 6))})
    elif name == "ThreeTank_TIA_V2":
        verify_optimized(engine, project, folder, {8: [(["stPumpP101", "stPumpP102"], 33),
                                                       (["stTankT101", "stTankT102", "stTankT103"], 44),
                                                       (["stValveXV101", "stValveXV102", "stValveXV103"], 34)]})
    elif name == "质检查线":
        verify_io(engine, project, folder)
    elif name == "Automatizare_Imbuteliere":
        verify_bottling_timers(engine, project, folder)
    else:
        raise ValueError(f"Unrecognized V20 reference project: {project}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path, action="append")
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as work:
            verify(args.engine.resolve(), project.resolve(), Path(work))
