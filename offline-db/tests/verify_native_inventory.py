"""Check V14 close markers and V16 program references in the native inventory."""

import argparse
import json
from pathlib import Path
from shutil import copyfile
import struct
import subprocess
from tempfile import TemporaryDirectory

from verify_v20_compiler_db_visibility import offsets, u32


def verify(engine, project, work):
    system = work / "System"
    system.mkdir()
    local = copyfile(project, work / project.name)
    source = project.parent / "System"
    index = offsets(copyfile(source / "PEData.idx", system / "PEData.idx").read_bytes())
    store = copyfile(source / "PEData.plf", system / "PEData.plf")
    raw = store.read_bytes()
    command = [engine, "scope", local]
    blocks = json.loads(subprocess.check_output(command))["blocks"]
    if project.name == "TankSimulation.TiaPortalProject.ap14":
        assert len(blocks) == 3 and {b["db_number"] for b in blocks} == {1, 2, 3}
        close = 934534
        assert raw[close + 82:close + 92] == b"\x0a##CLOSE##"
        changes = (close + 84, index[0x221002, 0x7068] + 28)
    elif project.name == "LearningFactory_4_0_24V_V14_TP.ap16":
        assert len(blocks) == 46
        names = {b["db_name"] for b in blocks}
        assert {"gtyp_Interface_TXT_Controler", "gtyp_Interface_Dashboard"} <= names
        assert not {"gtyp_Interface_Main", "PRG_VGR_Axis_X_DB"} & names
        folder = index[0x2100E, 0x1881]
        ref = index[0x221202, 0x667]
        key = struct.pack("<IQ", 0x221002, 0x2CB0)
        changes = (raw.index(key, folder, folder + u32(raw, folder)),
                   raw.index(key, ref, ref + u32(raw, ref)))
    else:
        raise ValueError(project.name)
    for pos in changes:
        damaged = bytearray(raw)
        damaged[pos] ^= 1
        store.write_bytes(damaged)
        result = subprocess.run(command, capture_output=True)
        assert result.returncode == 1 and not result.stdout, pos
    print(f"{project.name}: {len(blocks)} active DBs, invalid records rejected")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path, action="append")
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), project.resolve(), Path(folder))
