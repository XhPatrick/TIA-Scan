"""Exercise V16 GET instances, V20 standard TP/TOF and optimized TP_TIME aliases."""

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


GET = {"REQ": ("Input", "Bool"), "ID": ("Input", "Word"), "NDR": ("Output", "Bool"),
       "ERROR": ("Output", "Bool"), "STATUS": ("Output", "Word"),
       **{f"ADDR_{i}": ("InOut", "Remote") for i in range(1, 5)},
       **{f"RD_{i}": ("InOut", "Variant") for i in range(1, 5)}}
CLASSIC = {
    "IN": ("Input", "Bool", 0, "DBX0.0"), "PT": ("Input", "Time", 16, "DBD2"),
    "Q": ("Output", "Bool", 48, "DBX6.0"), "ET": ("Output", "Time", 64, "DBD8"),
    "STATE": ("Static", "Byte", 96, "DBB12"), "STIME": ("Static", "Time", 112, "DBD14"),
    "ATIME": ("Static", "Time", 144, "DBD18"),
}
PULSE = ("tpConf", "tpDrives", "tpStart", "tpStartInit", "tStable")
ALIASES = {
    "HEAT-1-CADIZ-V30.ap20": (18, 0x9310, 0x181D4, 0xB803, (*PULSE, "tPump")),
    "ACITURRI_V12.ap20": (22, 0x45C4, 0x97D7, 0x493D,
                         (*PULSE, "tpAck", "tackGap", "tpDrvAuto", "tDrvGap", "tpStartDelay", "tpStartPulse")),
}


def verify(engine, project, work):
    if project.name in ("Task1.ap16", "Task2.ap16"):
        targets = {"PLC_LEFT": [4, 5], "PLC_RIGHT": [2], "PLC_MIDDLE": [5]}
        interface, instance, fb = 0x1C2F, 0x303B, 0x1C32
    elif project.name == "DLDS-532_V16.ap16":
        targets = {"0.数据管理单元": [8, 10, 12], "1.自动供料单元": [17, 36],
                   "2.智能分拣单元": [2, 24, 29], "3.智能仓储单元": [6, 27]}
        interface, instance, fb = 0xDA50, 0xDA59, 0xDA54
    elif project.name == "Test_Zeiten.ap20":
        targets = {"PLC_1": [1, 2, 3]}
    else:
        number, interface, parent, registration, timers = ALIASES[project.name]
        targets = {"PLC_1": [7, number]}

    local = copyfile(project, work / project.name)
    system = work / "System"
    system.mkdir()
    source = project.parent / "System"
    index = offsets(copyfile(source / "PEData.idx", system / "PEData.idx").read_bytes())
    store = copyfile(source / "PEData.plf", system / "PEData.plf")
    src, export, spec = work / "source.sqlite", work / "export.sqlite", work / "scope.json"
    blocks = [{"plc": plc, "db_number": number} for plc, numbers in targets.items() for number in numbers]
    spec.write_text(json.dumps({"blocks": blocks, "standard_only": False}), encoding="utf-8")
    subprocess.run([engine, "read-scope", local, src, spec], check=True)
    subprocess.run([engine, "export", src, export], check=True)
    for snapshot in (src, export):
        with closing(sqlite3.connect(snapshot)) as db:
            assert db.execute("SELECT count(*) FROM blocks").fetchone() == (len(blocks),)
            for block in blocks:
                rows = db.execute("SELECT path,section,data_type,layout_bit,absolute_address,address_status FROM members "
                                  "WHERE plc=:plc AND db_number=:db_number", block)
                fields = {name: tuple(meta) for name, *meta in rows}
                if block["plc"] == "PLC_MIDDLE":
                    # The saved TypeInfo still has Start at bit 3. The newer
                    # declaration places Stop there, Reset at 4 and Start at 5.
                    assert fields == {
                        **{name: ("Static", "Bool", bit, f"DB5.DBX0.{bit}", "absolute")
                           for bit, name in enumerate(("Red", "Black", "Silvery"))},
                        "Step": ("Static", "Int", 16, "DB5.DBW2", "absolute"),
                        **{name: ("Static", "Bool", None, None, "symbolic-only")
                           for name in ("Stop", "Reset", "Start")},
                    }, fields
                elif project.name == "Test_Zeiten.ap20":
                    assert fields == {name: (section, kind, bit, f"DB{block['db_number']}.{addr}", "absolute")
                                      for name, (section, kind, bit, addr) in CLASSIC.items()}
                elif project.name in ALIASES:
                    for timer in timers:
                        assert {k.removeprefix(timer + "."): v for k, v in fields.items() if k.startswith(timer + ".")} == {
                            k: ("Static", t, None, None, "symbolic-only")
                            for k, t in (("PT", "Time"), ("ET", "Time"), ("IN", "Bool"), ("Q", "Bool"))}
                else:
                    assert fields == {key: (*value, None, None, "symbolic-only") for key, value in GET.items()}

    raw = store.read_bytes()

    def reject(position, change):
        store.write_bytes(raw[:position] + change + raw[position + len(change):])
        rejected = work / "rejected.sqlite"
        result = subprocess.run([engine, "read-scope", local, rejected, spec], capture_output=True)
        assert result.returncode and not rejected.exists(), result.stderr

    def break_link(key, relation, kind, target):
        start = index[0x22160C, key]
        pos = raw.index(struct.pack("<IIQ", relation, kind, target), start, start + u32(raw, start))
        reject(pos + 8, bytes(8))

    if project.name == "Test_Zeiten.ap20":
        break_link(0xCB0, 0x222610, 0x22160C, 0xCC7)
        break_link(0xCDD, 0x22260B, 0x221001, 0xCDF)
    elif project.name in ALIASES:
        break_link(interface, 0x222610, 0x22160C, parent)
        break_link(interface, 0x22260B, 0x221004, registration)
    else:
        break_link(interface, 0x222610, 0x22160C, instance)
        start = index[0x221001, fb]
        number = start + u32(raw, start + 104) + 33
        assert u32(raw, number) == 14
        reject(number, (15).to_bytes(4, "little"))
    print(f"{project.name}: {len(blocks)} DBs, addresses, export and mismatched bindings verified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--project", type=Path, required=True, action="append")
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), project.resolve(), Path(folder))
