"""Check the fixed and volatile multi-instance operands in DK9 V19 and V21.

Supply --project once per unpacked .ap19 or .ap21 reference project.
"""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


# The two standard instances start at bytes 232 and 244 in the TIA editor.
# IQudtGDI is a six-byte IN_OUT descriptor. Its target is supplied by the caller.
MEMBERS = {
    "IxActiveState": 0, "IxPara_IsMaint": 1, "IxPara_IsWarning": 2,
    "IxPara_IsFault": 3, "IxPara_AutoStopFault": 4, "IxPara_AckNec": 5,
    "IxDisableMsg": 6, "IxHideVisuFaults": 7, "IxAckMsg": 8,
    "QxState": 16, "QxVisuSignal": 17, "IQudtGDI": 32,
    "xState_RS": 80, "xNewFault_SR": 81, "xNewFault_PTrig": 82, "xHornStart_PTrig": 83,
}

# SHA-256 over sorted (path, type, bit position, address) for every fixed leaf.
# Independently reconstructed from the named FB TypeInfo operand and the linked
# child interfaces' StdO values, including each DTL field and primitive array index.
FIXED_SUBTREES = {
    1020: (["FB_UDP_TCP_COM_Instance"], 256, "b17295a7b29ccd04670aaf2e9a1e0ea14f129be27130f6cf61827c39a2e8d529"),
    1049: (["fbFault_SystemFault", "fbWarn_Maintenance", "fbWarn_MinCycleExceeded", "fbWarn_CpUStartUp",
            "fbWarn_SDCardUsage"], 75, "e8ee0d853e95d25affd49708cbc6f4c3adc5774e427b6b88523bc0642584c43a"),
    1901: (["fbE2M_1500_AIEnergyMeter_DRV"], 441, "0fe4317696430590fcf6c309cd4cf8a990fefc1dbbd2885d6aad05d70a13b153"),
}


def verify(engine, project, work):
    def run(*args):
        return subprocess.check_output([engine, *args], encoding="utf-8", timeout=120)

    def listed(snapshot, *filters):
        return [json.loads(line) for line in run("list", snapshot, *filters).splitlines()]

    source, exported = work / "source.sqlite", work / "result.sqlite"
    request = work / "request.json"
    version = project.suffix.lower()
    if version not in (".ap19", ".ap21"):
        raise ValueError(f"Expected the DK9 .ap19 or .ap21 project, got {project}")
    # The V19 program independently verifies that DB1020's CONNECT target is indirect.
    block_numbers = (1013, *FIXED_SUBTREES) if version == ".ap19" else (1013,)
    request.write_text(json.dumps({"standard_only": True, "blocks": [
        {"plc": "630TJH3-DK9", "db_number": n} for n in block_numbers
    ]}), encoding="utf-8")
    run("review-project", project, source, request)
    run("review-export", source, exported)
    for snapshot in (source, exported):
        for index, byte in ((1, 232), (2, 244)):
            prefix = f"fbLV2_{index}_Fault."
            points = {row["path"][len(prefix):]: row for row in listed(snapshot, "--db", "1013", "--contains", prefix)}
            assert points.keys() == MEMBERS.keys(), (snapshot, prefix, points.keys())
            for member, relative_bit in MEMBERS.items():
                bit = byte * 8 + relative_bit
                reference = member == "IQudtGDI"
                address = None if reference else f"DB1013.DBX{bit // 8}.{bit % 8}"
                expected = (f'"IDB_12RCP_LV".{prefix}{member}', '"UDT_GENERAL_INTERFACE"' if reference else "Bool",
                            bit, address, "layout-only" if reference else "absolute")
                row = points[member]
                actual = tuple(row[k] for k in ("symbol", "data_type", "layout_bit", "absolute_address", "address_status"))
                assert actual == expected, (snapshot, member, actual, expected)
        if 1020 in block_numbers:
            for number, (names, count, digest) in FIXED_SUBTREES.items():
                data = listed(snapshot, "--db", str(number))
                fixed = sorted((r["path"], r["data_type"], r["layout_bit"], r["absolute_address"]) for r in data
                               if r["path"].partition(".")[0] in names and r["absolute_address"] is not None)
                assert len(fixed) == count, (number, len(fixed), count)
                encoded = json.dumps(fixed, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                assert hashlib.sha256(encoded).hexdigest() == digest, (snapshot, number, "changed fixed members")
                if number == 1901:
                    volatile = [r for r in data if r["path"].startswith("fbE2M_1500_SENTRON_PAC_DRV.")]
                    assert len(volatile) == 1109 and all(r["layout_bit"] is None and r["absolute_address"] is None
                                                        for r in volatile)
            remote, = listed(snapshot, "--db", "1020", "--contains", "FB_UDP_TCP_COM_Instance.nfbTSEND_C.CONNECT")
            assert (remote["layout_bit"], remote["absolute_address"], remote["address_status"]) == (None, None, "symbolic-only")

    request.write_text(json.dumps({"action": "page", "query": "DB1013.DBX254.3"}), encoding="utf-8")
    page = json.loads(run("review", source, request))
    assert [row["symbol"] for row in page["rows"]] == ['"IDB_12RCP_LV".fbLV2_2_Fault.xHornStart_PTrig']
    detail = " and 772 compiled fixed operands" if version == ".ap19" else ""
    print(f"{project.name}: both DB1013 instances{detail}, address search and reopened export passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--project", type=Path, required=True, action="append", help="DK9 V19 or V21 project (repeatable)")
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), project.resolve(), Path(folder))
