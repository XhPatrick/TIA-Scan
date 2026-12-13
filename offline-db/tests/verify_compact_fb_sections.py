"""Check short optimized FB declarations and GRAPH's inline private base in original projects."""

import argparse
from contextlib import closing
from pathlib import Path
from shutil import copyfile
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from verify_v20_compiler_db_visibility import offsets, u32


# DB, active FB interface, omitted section and visible operands from the compiled FB dictionary.
COMPACT = {
    "FactoryIO_Template_S7-1200_V15_V15.1.ap15_1": (3, 0x5B9E, 5, {
        "Start_Bases_Conveyor": "Bool", "Stop_Bases_Conveyor": "Bool", "Bases_Conveyor_Active": "Bool"}),
    "Smith Predictor Controller 20211018_20211018_1454.ap15_1": (2, 0x9FE, 5, {
        "RATELIMITER." + name: "Real" for name in ("i_R_X", "i_R_RateLimit", "o_R_Y", "s_R_Y", "s_R_B4Y")}),
    "GMS.ap16": (2, 0x101A, 0, {}),
    "sorting.ap16": (1, 0x444C, 4, {
        "i_start_button": "Bool", "q_Stop_Requested": "Bool", "stat_Stop_Request_Flag": "Bool"}),
    "Multi DQ.ap17": (1, 0x20E7, 5, {
        "IN": "Bool", "MAX_COUNT": "Int", "PASS_1": "Bool", "PASS_2": "Bool", "PASS_3": "Bool",
        "NOT": "Bool", "COUNT": "Int", "BUZZER": "Bool"}),
    "Analog Input.ap17": (1, 0x4D86, 5, {
        "AI0": "Int", "min_normx": "Int", "min_scalex": "Int", "max_normx": "Int", "max_scalex": "Int",
        "AIQ": "Real"}),
    "M2421_ProjetBille.ap18": (5, 0x4868, 4, {"SR": "Bool"}),
    "EBike charging station Final Rayan Internship 2026.ap20": (3, 0x59E6, 2, {
        "batteryTemp": "Real", "targetC": "Real", "chargeCurrSP": "Real"}),
}

# DB, IEC_TIMER library, visible transition count, visible step count.
GRAPH = {"manf386lab7.ap16": (1, 0x988, 4, 4), "MiniProject_AziziFarid v4.ap16": (1, 0xC6E, 10, 8),
         "ChemicalProcess.ap16": (3, 0x1BC0, 12, 18)}


def verify(engine, project, work):
    if project.name in GRAPH:
        number, interface, transitions, steps = GRAPH[project.name]
        old, new = b"_BIVE:IEC_TIMER/1.0.6/", b"_BIVE:IEC_TIMER/1.0.9/"
    else:
        number, interface, slot, expected = COMPACT[project.name]
        old = f'SubPartIndex="{slot}" StdO="0"'.encode()
        new = old.replace(b'StdO="0"', b'StdO="8"')

    system = work / "System"
    system.mkdir()
    local = copyfile(project, work / project.name)
    source = project.parent / "System"
    index = offsets(copyfile(source / "PEData.idx", system / "PEData.idx").read_bytes())
    store = copyfile(source / "PEData.plf", system / "PEData.plf")
    selected, exported = work / "source.sqlite", work / "export.sqlite"
    filters = ["--db", str(number)]
    if project.name == "MiniProject_AziziFarid v4.ap16":
        filters.extend(["--plc", "AF_PLC_1 Distribution"])
    subprocess.run([engine, "read", local, selected, *filters], check=True)
    subprocess.run([engine, "export", selected, exported], check=True)
    for path in (selected, exported):
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("SELECT db_number,optimized FROM blocks").fetchall() == [(number, 1)]
            rows = db.execute("SELECT section,path,data_type,layout_bit,absolute_address,address_status FROM members")
            values = {}
            for section, name, kind, bit, address, status in rows:
                assert section in ("Input", "Output", "InOut", "Static")
                assert (bit, address, status) == (None, None, "symbolic-only")
                values[name] = kind
            if project.name in GRAPH:
                assert sum(name.endswith(".TV") for name in values) == transitions
                assert sum(name.endswith(".S1") for name in values) == steps
                assert not any(name.startswith(("Base.", "HMI_INFO")) for name in values)
            elif project.name.startswith("Smith "):
                assert {k: v for k, v in values.items() if k.startswith("RATELIMITER.")} == expected
            elif project.name == "sorting.ap16":
                assert len(values) == 20 and expected.items() <= values.items()
            else:
                assert values == expected

    raw = store.read_bytes()
    start = index[0x22160C, interface]
    pos = raw.index(old, start, start + u32(raw, start))
    def reject(offset, replacement):
        store.write_bytes(raw[:offset] + replacement + raw[offset + len(replacement):])
        rejected = work / "rejected.sqlite"
        result = subprocess.run([engine, "read", local, rejected, *filters], capture_output=True)
        assert result.returncode and not rejected.exists(), result.stderr

    reject(pos, new)
    if project.name.startswith("Smith "):
        # SMITH.ITERM has RID 0x93000005 and is bound to the current INTEGRAL FB5.
        fb = index[0x221001, 0x9A4]
        number_pos = fb + u32(raw, fb + 104) + 33
        assert u32(raw, number_pos) == 5
        reject(number_pos, (7).to_bytes(4, "little"))
    print(f"{project.name} DB{number}: {len(values)} symbolic members, export and rejection passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, action="append", type=Path)
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), project.resolve(), Path(folder))
