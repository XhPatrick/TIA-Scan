"""Compare technology folders, read-scope and exports for PID, motion and Modbus DBs."""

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

from verify_native_corpus import compare_blocks
from verify_v20_compiler_db_visibility import offsets, u32


# Counts after expanding the real arrays, visible UDT members and inherited axis sections.
EARLY = (184, "sBackUp.r_Gain", "Real")
COMPACT22 = (80, "Config.InputScaling.LowerPointIn", "Real")
COMPACT24 = (81, "Config.InputPerOn", "Bool")
TEMP = (161, "Config.Cascade.AntiWindUpMode", "Int")
PTO6 = (106, "ErrorBits.AdaptionError", "Bool")
PTO = (108, "ActualPosition", "Real")
SMC = (456, "Sensor[4].ActiveHoming.DigitalInputAddress.OFFSET", "UDInt")
MODBUS_PN = (617, "Connection settings.block_length", "Word")
CASES = {
    "Servovalvola_2.ap14": [("Master", 3, EARLY)],
    **{f"S7-1200 _MotionControl_{i}.ap14": [("PLC_1", 1, PTO6)] for i in (1, 2, 4, 5)},
    "S7-1200 _MotionControl_3.ap14": [("PLC_1", 1, PTO6), ("PLC_1", 11, (192, "Command[32].StepCode", "Word"))],
    "Delta_191206_1.ap15": [("PLC_1", n, PTO6) for n in (1, 2, 3)],
    "PIDconHMI.ap15": [("PLC_3", 1, EARLY)],
    "IA_prj_phase2_rabbani.ap15_1": [("PLC_1", 1, (44, "SP_INT", "Real")), ("PLC_1", 2, COMPACT22)],
    "HydroPlantProject_V15.1.ap15_1": [("PLC_1", n, COMPACT22) for n in (42, 59, 60)],
    **{f"{name}.ap15_1": [("PLC_1", 14, COMPACT24)] for name in ("G9_0405", "G9_1405", "G9Q2_1105", "G9Q4_2105")},
    "Praca_Przejsciowa_S7-1200.ap15_1": [("PLC_1", n, COMPACT22) for n in (6, 7)],
    "MyProject.1.ap16": [("PLC_1", 11, COMPACT22)],
    "ChemicalProcess.ap16": [("PLC_1", n, COMPACT24) for n in (1, 11, 13)],
    "pro_2EV_N_20260817_1148.ap16": [("PLC", n, TEMP) for n in (200, 202, 210)],
    "Laminadora_Original_20260817_1145.ap16": [("PLC", n, TEMP) for n in (200, 202, 210)],
    "DLDS-532_V16.ap16": [(plc, n, PTO) for plc in ("1.自动供料单元", "3.智能仓储单元") for n in (2, 3)],
    "S7-1200-Tank-Level-Control.ap17": [("PLC_1", 3, COMPACT24)],
    "VirtualPLCCodeHMIRIAI.ap17": [("PLC_1", 5, COMPACT24)],
    "Conveynor Station.ap18": [("PLC_1", 12, (164, "InputByteOffset", "DInt"))],
    "Advanced_Transformer_Cooling.ap18": [("PLC_1", 1, COMPACT24)],
    "Control-PID-Tanque.ap18": [("Controller", 3, COMPACT24)],
    "In_OVO.ap18": [("plc1", 2, PTO)],
    "V3.6.3_Edit Stop.ap18": [("PLC_1", 10, MODBUS_PN)],
    "GuiaLineal_RaulGonzalez_20250829_1308.ap18": [
        ("PLC_GuiaLineal_50E1", 1, (142, "StatusSensor[1].AbsEncoderOffset", "LReal"))],
    "Control PID de nivel_V20.ap20": [("PLC_1", 1, COMPACT24)],
    "WaterPlantMF_V6(18.06.2026).ap20": [("Generation", n, COMPACT24) for n in (3, 8)],
    "Tank_Level_Control_TIA_V20.ap20": [("PLC_2", 2, COMPACT24)],
    "PID_Tank_0.ap20": [("PLC_1", 1, COMPACT24)],
    "3_Implementation.ap20": [("PLC_PumpStation", 8, (86, "Config.InputLowerLimit", "Real"))],
    "Portalkran_Greifen_und_Sortieren_0.ap20": [("PLC_1", n, SMC) for n in (1, 2, 3)],
    "Servomotor.ap20": [("PLC_1", n, SMC) for n in (1, 2)],
    "Hydroelectric Power Plant.ap20": [("PLC_1", n, COMPACT22) for n in (42, 59, 60, 64, 65, 67)],
}


def modbus_parameters():
    # UDT 632, MB_PN_PARAM 2.0.0. Offsets from the XML declaration and the 650-byte MC7 image.
    rows = set()

    def put(path, kind, byte, bit=0):
        unit = {"Bool": "X", "Word": "W", "Byte": "B"}[kind]
        address = f"DB10.DB{unit}{byte}" + (f".{bit}" if kind == "Bool" else "")
        rows.add((path, kind, 8 * byte + bit, address, "absolute"))

    connection, modbus = "Connection settings.", "Modbus settings."
    put(connection + "block_length", "Word", 0)
    put(connection + "id", "Word", 2)
    put(connection + "connection_type", "Byte", 4)
    put(connection + "active_est", "Bool", 5)
    put(connection + "local_device_id", "Byte", 6)
    arrays = [("local_tsap_id", 12, 16), ("rem_subnet_id", 28, 6), ("rem_staddr", 34, 6),
              ("rem_tsap_id", 40, 16), ("next_staddr", 56, 6)]
    for offset, (name, start, length) in enumerate(arrays, 7):
        put(connection + name + "_len", "Byte", offset)
        for i in range(length):
            put(f"{connection}{name}[{i + 1}]", "Byte", start + i)
    put(connection + "spare", "Word", 62)
    for bit, name in enumerate(("server_client", "single_write", "connect_at_startup")):
        put(modbus + name, "Bool", 64, bit)
    put(modbus + "reserved", "Byte", 65)
    for i in range(8):
        prefix = f"{modbus}data_areas.data_area_{i + 1}."
        for offset, name in enumerate(("data_type", "db", "start", "end")):
            put(prefix + name, "Word" if offset else "Byte", 66 + 8 * i + 2 * offset)
    for direction, start in (("send", 130), ("recv", 390)):
        for i in range(260):
            put(f"{modbus}internal_{direction}_buffer[{i + 1}]", "Byte", start + i)
    return rows


def check_rejections(engine, project, work):
    source = project.parent / "System"
    system = work / "System"
    system.mkdir()
    local = copyfile(project, work / project.name)
    index = offsets(copyfile(source / "PEData.idx", system / "PEData.idx").read_bytes())
    store = copyfile(source / "PEData.plf", system / "PEData.plf")
    raw = store.read_bytes()
    if project.name == "MyProject.1.ap16":
        number = 11
        revisions = [(0x60B1, b"PID_Compact_1500/2.2.1")]
        fb = index[0x221001, 0x6145]
        pos = fb + u32(raw, fb + 104) + 33
        assert u32(raw, pos) == 1130
        changes = [(pos, struct.pack("<I", 1131))]
    elif project.name == "V3.6.3_Edit Stop.ap18":
        number = 10
        revisions = [(0x20FA, b"MB_PN_PARAM/2.0.0")]
        changes = []
    else:
        number = 1
        revisions = [(0x745, b"TO_SpeedAxis/6.0.0"), (0x74B, b"VREF/1.0.4")]
        changes = []
    for key, revision in revisions:
        start = index[0x22160C, key]
        pos = raw.index(revision, start, start + u32(raw, start)) + len(revision) - 1
        changes.append((pos, b"9"))
    for pos, replacement in changes:
        store.write_bytes(raw[:pos] + replacement + raw[pos + len(replacement):])
        rejected = work / "invalid.sqlite"
        result = subprocess.run([engine, "read", local, rejected, "--db", str(number)], capture_output=True)
        assert result.returncode == 1 and not rejected.exists(), result.stderr


def verify(engine, project, work):
    blocks = json.loads(subprocess.check_output([engine, "scope", project]))["blocks"]
    cases = CASES[project.name]
    expected = {(plc, number, case != MODBUS_PN) for plc, number, case in cases}
    selected = [b for b in blocks if b["folder"] == ["工艺对象"]]
    assert len(selected) == len(expected)
    assert {(b["plc"], b["db_number"], b["optimized"]) for b in selected} == expected
    assert all(not b.get("unsupported_reason") for b in selected)
    spec = work / "scope.json"
    spec.write_text(json.dumps({"blocks": selected, "standard_only": False}), encoding="utf-8")
    snapshot, exported = work / "selected.sqlite", work / "exported.sqlite"
    subprocess.run([engine, "read-scope", project, snapshot, spec], check=True)
    subprocess.run([engine, "export", snapshot, exported], check=True)
    with closing(sqlite3.connect(exported)) as db:
        compare_blocks(db, snapshot, exact=True)
        assert set(db.execute("SELECT plc,db_number,optimized FROM blocks")) == expected
        for plc, number, case in cases:
            count, field, kind = case
            members = db.execute("SELECT path,data_type,layout_bit,absolute_address,address_status "
                                 "FROM members WHERE plc=? AND db_number=?", (plc, number)).fetchall()
            assert len(members) == count, (plc, number, len(members))
            assert any(row[:2] == (field, kind) for row in members)
            if case == MODBUS_PN:
                expected_rows = modbus_parameters()
                assert set(members) == expected_rows, (set(members) ^ expected_rows).pop()
            else:
                assert all(row[2:] == (None, None, "symbolic-only") for row in members)
            if case == SMC:
                assert any(row[:2] == ("ActualPosition", "LReal") for row in members)
    if project.name in ("MyProject.1.ap16", "Servomotor.ap20", "V3.6.3_Edit Stop.ap18"):
        check_rejections(engine, project, work)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--project", type=Path, action="append")
    source.add_argument("--manifest", type=Path, help="Full native corpus CSV with relative paths in column one")
    parser.add_argument("--root", type=Path, help="Base directory for the corpus CSV")
    args = parser.parse_args()
    projects = args.project
    if args.manifest:
        if not args.root:
            parser.error("--manifest requires --root")
        with args.manifest.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream)
            next(reader)
            projects = [args.root / row[0] for row in reader if row and Path(row[0]).name in CASES]
        assert sorted(p.name for p in projects) == sorted(CASES), "Missing or duplicate technology fixture"
    for project in projects:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), project.resolve(), Path(folder))
    verified = [case for project in projects for _, _, case in CASES[project.name]]
    print(f"{len(projects)} projects, {len(verified)} technology DBs, {sum(c[0] for c in verified)} members")
