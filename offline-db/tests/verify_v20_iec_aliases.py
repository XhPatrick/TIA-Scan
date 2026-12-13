"""Verify the V20 S7-1500 optimized CTUD_INT and TP_TIME instances."""

import argparse
from contextlib import closing
from pathlib import Path
from shutil import copyfile
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from verify_v20_compiler_db_visibility import offsets, u32


def verify(engine, project, work):
    # Compiled accesses 0x1b86 and 0x71d identify the 48-bit counter and the
    # 128-bit pulse timer. The timer's ST and RU fields are private state.
    if project.name == "Lagerbereich_0.ap20":
        number, member, part, interface = 2, "IEC_Zaehler_Lager", 0x1B85, 0x1B44
        declaration = b'ID="53" Name="IEC_Zaehler_Lager" RID="0x0200001E" Type="CTUD_INT" SubPartIndex="8"'
        library = b"_BIVE:IEC_COUNTER/1.0.2/"
        fields = {"CU": "Bool", "CD": "Bool", "R": "Bool", "LD": "Bool", "QU": "Bool", "QD": "Bool",
                  "PV": "Int", "CV": "Int"}
    elif project.name == "RFID_0.ap20":
        number, member, part, interface = 20, "TP_RFID", 0x9DA, 0x896
        declaration = b'ID="57" Name="TP_RFID" RID="0x0200001F" Type="TP_TIME" SubPartIndex="9"'
        library = b"_BIVE:IEC_TIMER/1.0.8/"
        fields = {"PT": "Time", "ET": "Time", "IN": "Bool", "Q": "Bool"}
    else:
        raise ValueError(f"Unknown reference project: {project}")

    system = work / "System"
    system.mkdir()
    local = copyfile(project, work / project.name)
    source = project.parent / "System"
    index = offsets(copyfile(source / "PEData.idx", system / "PEData.idx").read_bytes())
    store = copyfile(source / "PEData.plf", system / "PEData.plf")
    selected, exported = work / "selected.sqlite", work / "exported.sqlite"
    subprocess.run([engine, "read", local, selected, "--db", str(number)], check=True)
    subprocess.run([engine, "export", selected, exported], check=True)
    expected = {(f"{member}.{name}", "Static", dtype, None, None, "symbolic-only") for name, dtype in fields.items()}
    for snapshot in (selected, exported):
        with closing(sqlite3.connect(snapshot)) as db:
            blocks = db.execute("SELECT plc,optimized FROM blocks WHERE db_number=?", (number,))
            assert blocks.fetchall() == [("PLC_1", 1)]
            rows = db.execute("SELECT path,section,data_type,layout_bit,absolute_address,address_status "
                              "FROM members WHERE db_number=? AND instr(path,?)=1", (number, member + "."))
            assert set(rows) == expected, snapshot

    # Use the active records only. Older copies of the same declaration exist in the PLF.
    raw = store.read_bytes()
    controls = [((0x22160B, part), declaration, b'ID="99"' + declaration[7:]),
                ((0x22160C, interface), library, library[:-2] + b"9/")]
    if member == "IEC_Zaehler_Lager":
        controls.append(((0x22160C, interface), b'Name="CV"', b'Name="CX"'))
    for key, text, change in controls:
        start = index[key]
        position = raw.index(text, start, start + u32(raw, start))
        assert len(change) == len(text)
        store.write_bytes(raw[:position] + change + raw[position + len(text):])
        rejected = work / "rejected.sqlite"
        result = subprocess.run([engine, "read", local, rejected, "--db", str(number)], capture_output=True)
        assert result.returncode and not rejected.exists(), result.stderr
    print(f"{project.name} DB{number}: {len(fields)} symbolic members, export and rejection checks passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, action="append", type=Path)
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), project.resolve(), Path(folder))
