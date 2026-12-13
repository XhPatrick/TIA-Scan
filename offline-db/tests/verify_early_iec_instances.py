"""Check optimized IEC instances in 计数器多重背景.ap14 and the four G9*.ap15_1 originals."""

import argparse
from contextlib import closing
from pathlib import Path
from shutil import copyfile
import sqlite3
import subprocess
from tempfile import TemporaryDirectory


# IEC_COUNTER 1.0.1 and IEC_TIMER 1.0.6 declarations. ST and RU are private timer state.
COUNTER = {"CU": "Bool", "CD": "Bool", "R": "Bool", "LD": "Bool", "QU": "Bool", "QD": "Bool",
           "PV": "Int", "CV": "Int"}
TIMER = {"PT": "Time", "ET": "Time", "IN": "Bool", "Q": "Bool"}


def verify(engine, project, work):
    if project.suffix.lower() == ".ap14":
        number, name = 1, "计数器多重背景_DB"
        instances = {"c1": COUNTER, "c2": COUNTER}
        usage = b'<ExternalType SubPartIndex="7" Name="IEC_COUNTER"><Usage Path="63"'
    elif project.suffix.lower() == ".ap15_1":
        number, name = 11, "Output Plastic ring counter_DB"
        instances = {"IEC_Counter_0_Instance": COUNTER, "IEC_Timer_0_Instance": TIMER,
                     "IEC_Timer_0_Instance_1": TIMER}
        usage = b'<ExternalType SubPartIndex="8" Name="IEC_TIMER" BlockClass="UDT"><Usage Path="58"'
    else:
        raise ValueError(f"Unrecognized IEC reference project: {project}")

    expected = {(f"{prefix}.{field}", dtype) for prefix, fields in instances.items()
                for field, dtype in fields.items()}
    full, selected, exported = (work / f"{stem}.sqlite" for stem in ("full", "selected", "exported"))
    subprocess.run([engine, "read", project, full], check=True)
    subprocess.run([engine, "export", full, exported, "--db", str(number)], check=True)

    # Read a pristine local copy first so a failed negative control cannot be due to a missing file.
    system = work / "System"
    system.mkdir()
    source = project.parent / "System"
    local = copyfile(project, work / project.name)
    copyfile(source / "PEData.idx", system / "PEData.idx")
    store = copyfile(source / "PEData.plf", system / "PEData.plf")
    subprocess.run([engine, "read", local, selected, "--db", str(number)], check=True)
    for snapshot in (full, selected, exported):
        with closing(sqlite3.connect(snapshot)) as db:
            blocks = db.execute("SELECT plc,db_name,optimized FROM blocks WHERE db_number=?", (number,))
            assert blocks.fetchall() == [("PLC_1", name, 1)]
            rows = db.execute("SELECT path,data_type,section,layout_bit,absolute_address,address_status "
                              "FROM members WHERE db_number=? AND instr(path,'.')>0", (number,)).fetchall()
            assert {(p, t) for p, t, *_ in rows} == expected
            assert all(row[2:] == ("Static", None, None, "symbolic-only") for row in rows)

    raw = store.read_bytes()
    library = b"_BIVE:IEC_COUNTER/1.0.1/"
    for old, new in ((usage, usage[:-3] + b'99"'), (library, b"_BIVE:IEC_COUNTER/1.0.9/")):
        assert len(old) == len(new) and raw.count(old) == 1
        store.write_bytes(raw.replace(old, new))
        rejected = work / "rejected.sqlite"
        result = subprocess.run([engine, "read", local, rejected, "--db", str(number)], capture_output=True)
        assert result.returncode and not rejected.exists(), result.stderr
    print(f"{project.name} DB{number}: {len(expected)} symbolic IEC members, export and rejection controls passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path, action="append")
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), project.resolve(), Path(folder))
