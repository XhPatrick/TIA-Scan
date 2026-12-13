"""Verify V16/V17/V20 native directory vectors and isolation of an unlinked DB."""

import argparse
from contextlib import closing
import json
from pathlib import Path
from shutil import copyfile
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory

from verify_v20_compiler_db_visibility import offsets, u32


# Total DBs, owning PLC, number, name, exact folder path, whole project member count if available.
CASES = {
    "DLDS-532_V16.ap16": (160, "1.自动供料单元", 4, "MC_Power_DB", [], None),
    "ChemicalProcess.ap16": (24, "PLC_1", 4, "DB_Sensor_FIC_516", ["Sensors", "DataBlocks"], None),
    "CPU 416 TIA.ap17": (2, "Counter", 2, "CounterData", [], 13),
    "S5 CPUs und S7 CPUs TIA.ap17": (6, "S7-CPU 1", 2, "Counter Values", [], 33),
    "sorting-by-weight-factoryIO.ap17": (56, "PLC_1", 22, "HW_WeightData", ["04_Hardware", "Weight"], None),
    "WaterPlantMF_V6(18.06.2026).ap20": (16, "Generation", 1, "AnalogSensor",
                                       ["1. Data Blocks", "1.1 Asset Blocks"], None),
    "Hydroelectric Power Plant.ap20": (90, "PLC_1", 1, "SimLogic_DB", [], None),
}


def catalog(engine, project):
    return json.loads(subprocess.check_output([engine, "scope", project]))["blocks"]


def check_unlinked(engine, project, work):
    source = project.parent / "System"
    system = work / "System"
    system.mkdir()
    local = copyfile(project, work / project.name)
    index = offsets(copyfile(source / "PEData.idx", system / "PEData.idx").read_bytes())
    store = copyfile(source / "PEData.plf", system / "PEData.plf")
    raw = bytearray(store.read_bytes())
    root = index[0x2100E, 0x615]
    first = root + u32(raw, root + 76) + 12
    assert struct.unpack_from("<IQ", raw, first) == (0x221002, 0x2495)
    # Remove the folder's link to DB2. Its own header and the DB5 link are still valid.
    raw[first:first + 12] = bytes(12)
    store.write_bytes(raw)
    blocks = {b["db_number"]: b for b in catalog(engine, local)}
    assert "未在所属程序目录中找到" in blocks[2]["unsupported_reason"]
    assert not blocks[5].get("unsupported_reason")
    failed = work / "failed.sqlite"
    for selection in ([], ["--db", "2"]):
        result = subprocess.run([engine, "read", local, failed, *selection], capture_output=True)
        assert result.returncode == 1 and b"DB2" in result.stderr and not failed.exists()
    good = work / "db5.sqlite"
    subprocess.run([engine, "read", local, good, "--db", "5"], check=True)
    with closing(sqlite3.connect(good)) as db:
        assert db.execute("SELECT db_number,count(*) FROM members GROUP BY db_number").fetchall() == [(5, 8)]


def verify(engine, project, work):
    count, plc, number, name, folder, total = CASES[project.name]
    blocks = catalog(engine, project)
    assert len(blocks) == count
    match = [b for b in blocks if (b["plc"], b["db_number"]) == (plc, number)]
    assert len(match) == 1 and match[0]["db_name"] == name and not match[0].get("unsupported_reason")
    assert match[0]["folder"] == folder
    if project.name == "DLDS-532_V16.ap16":
        assert {b["plc"]: (b["db_name"], b["folder"]) for b in blocks if b["db_number"] == 4} == {
            "0.数据管理单元": ("订单信息下发_DB", []),
            "1.自动供料单元": ("MC_Power_DB", []),
            "2.智能分拣单元": ("IEC_Timer_0_DB", []),
            "3.智能仓储单元": ("虚实联动信号", ["通讯模块"]),
        }
    if total is not None:
        snapshot = work / "complete.sqlite"
        subprocess.run([engine, "read", project, snapshot], check=True)
        with closing(sqlite3.connect(snapshot)) as db:
            assert db.execute("SELECT count(*) FROM blocks").fetchone() == (count,)
            assert db.execute("SELECT count(*),count(absolute_address) FROM members").fetchone() == (total, total)
    if project.name == "CPU 416 TIA.ap17":
        check_unlinked(engine, project, work)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path, action="append")
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), project.resolve(), Path(folder))
