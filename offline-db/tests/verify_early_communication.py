"""Check V14/V15 record transfer, T_CONFIG, Modbus and USS against the original library declarations."""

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
from verify_v20_water_instances import rewrite_page


WRITE = (9, ("ID", "HW_IO"), ("RECORD", "Variant"), ("LEN", "UInt"))
LOAD = (122, ("PORT", "PORT"), ("MB_DB", "MB_BASE"))
P2P_LOAD = (280, ("MODE", "USInt"), ("MB_DB", "P2P_MB_BASE"), ("Receive_Config.Receive_Conditions", "Variant"),
            ("WRREC.ID", "HW_IO"), ("RDREC.RECORD", "Variant"))
ADDRESS = (10, ("Connect.RemoteAddress.ADDR[1]", "Byte"))
READ_TIMER = (12, ("TIME.PT", "Time"), ("TIME.Q", "Bool"))
WRITE_TIMER = (13, ("TIME.ET", "Time"), ("TIME.IN", "Bool"))
CASES = {
    "Configuration_Control.ap14": {
        "PLC_1": {2: WRITE},
    },
    "T_CONFIG.ap14": {
        "PLC_1": {1: (8, ("Interface", "HW_INTERFACE"), ("Conf_Data", "Variant")),
                  2: (23, ("ConfData.IPData.InterfaceAddress.ADDR[1]", "Byte"),
                      ("ConfData.IPData.DefaultRouter.ADDR[4]", "Byte"))},
    },
    "Modbus.ap14": {
        "ModbusMaster": {1: LOAD, 2: (67, ("Base.S_PORT", "UInt"), ("DATA_PTR", "Variant"))},
        "ModbusSlave": {1: LOAD, 2: (49, ("Base.S_PORT", "UInt"), ("MB_HOLD_REG", "Variant"))},
    },
    "Modbus TCP.ap14": {
        "mbClient": {1: ADDRESS, 2: (348, ("TDIAG_Status.ID", "CONN_OUC"), ("rcv_timer.ET", "Time"))},
        "mbServer": {1: ADDRESS, 2: (335, ("TRCV.DATA", "Variant"), ("MB_HOLD_REG", "Variant"))},
    },
    "ModbusRTU.ap14": {
        "ModbusMaster": {1: P2P_LOAD, 2: (2467, ("DATA_PTR", "Variant"), ("Send_P2P.REQ", "Bool"))},
        "ModbusSlave": {1: P2P_LOAD, 2: (2427, ("MB_HOLD_REG", "Variant"), ("RCV_PTP.PORT", "PORT"))},
    },
    "USS通信.ap14": {
        "USS通信": {1: (2479, ("USS_DB", "P2P_USS_BASE"), ("RCV_PTP.BUFFER", "Variant"), ("PORT_CFG.PORT", "PORT")),
                  5: READ_TIMER, 6: WRITE_TIMER, 7: (2238, ("USS_DB.STR[16].RX[1,29]", "Byte"))},
    },
    "USS.ap14": {
        "USS": {1: (2185, ("Base.Internal_CData[2089]", "Byte")), 5: READ_TIMER, 6: WRITE_TIMER},
    },
    "CPU1512-TMStep Demo.ap15": {
        "PLC_1": {3: (81, ("Address", "HW_IO")), 4: (82, ("Address", "HW_IO")),
                  10: (10, ("ID", "HW_IO"), ("RECORD", "Variant"), ("MLEN", "UInt")), 11: WRITE},
    },
}
REVISIONS = {
    "Configuration_Control.ap14": [("PLC_1", 2, 0x941, b"WRREC/1.1.1")],
    "T_CONFIG.ap14": [("PLC_1", 1, 0xC7D, b"T_CONFIG_SFB/1.0.9/ffc994b4"),
                      ("PLC_1", 2, 0xC9D, b"IP_V4/1.0.4")],
    "Modbus.ap14": [("ModbusSlave", 2, 0x317E, b"MB_BASE/1.0.2")],
    "Modbus TCP.ap14": [("mbClient", 2, 0x653, b"IEC_TIMER/1.0.5"), ("mbServer", 2, 0x666, b"T_RCV/4.0.1")],
    "ModbusRTU.ap14": [("ModbusMaster", 1, 0xD13, b'p="208'), ("ModbusSlave", 1, 0xC65, b"Send_Config_FB_611_S71200/1.2.1"),
                       ("ModbusMaster", 2, 0xD47, b"Receive_Reset_FB_617_S71200/1.2.1"),
                       ("ModbusSlave", 2, 0xD46, b"Receive_P2P_FB_614_S71200/1.5.4")],
    "USS通信.ap14": [("USS通信", 7, 0x664F, b"P2P_USS2_BASE/1.0.2"), ("USS通信", 1, 0x665A, b"Port_Config_FB_610_S71200/1.2.1")],
    "USS.ap14": [("USS", 1, 0x20EB, b"USS_BASE/1.1.1"), ("USS", 5, 0x1064, b"IEC_TIMER/1.0.5")],
    "CPU1512-TMStep Demo.ap15": [("PLC_1", 10, 0xBFE, b"RDREC/1.0.3"), ("PLC_1", 11, 0xC0F, b"WRREC/1.1.2")],
}


def check_standard_rtu(plc, rows):
    master = plc == "ModbusMaster"
    fixed = [(pos, kind) for _, kind, pos, _, status in rows if status == "absolute"]
    assert len(fixed) == (2349 if master else 2333)
    widths = {"Bool": 1, "Byte": 8, "SInt": 8, "USInt": 8, "Word": 16, "UInt": 16, "Real": 32, "Time": 32, "UDInt": 32}
    end = 0
    for start, kind in sorted(fixed):
        assert start >= end
        end = start + widths[kind]
    assert end <= (19152 if master else 18816)
    addresses = {name: absolute for name, _, _, absolute, _ in rows}
    assert all(row[2:] == (None, None, "symbolic-only") for row in rows if row[4] != "absolute")
    if master:
        assert addresses["Send_P2P.SendBuffer[0]"] == "DB2.DBB34"
        assert addresses["Receive_P2P.ReceiveBuffer[1027]"] == "DB2.DBB2089"
        assert addresses["S_PORT"] == "DB2.DBW2090" and addresses["mb_timer.PT"] == "DB2.DBD2380"
        assert all(addresses[k] is None for k in ("Send_P2P.REQ", "DATA_PTR", "Receive_Reset.DONE"))
    else:
        assert addresses["SEND_PTP.SendBuffer[0]"] == "DB2.DBB38"
        assert addresses["RCV_PTP.ReceiveBuffer[1027]"] == "DB2.DBB2093"
        assert addresses["w_status"] == "DB2.DBW2094" and addresses["TEMP_DATA[255]"] == "DB2.DBB2351"
        assert all(addresses[k] is None for k in ("SEND_PTP.REQ", "MB_HOLD_REG", "RCV_PTP.BUFFER"))


def verify(engine, project, work):
    expected = {(plc, n): spec for plc, cases in CASES[project.name].items() for n, spec in cases.items()}
    scope = work / "scope.json"
    scope.write_text(json.dumps({"standard_only": False, "blocks": [
        {"plc": plc, "db_number": n} for plc, n in expected]}), encoding="utf8")
    for command in ("read-scope", "review-project"):
        path = work / (command + ".sqlite")
        subprocess.run([engine, command, project, path, scope], check=True)
        with closing(sqlite3.connect(path)) as db:
            assert set(db.execute("SELECT plc,db_number FROM blocks")) == set(expected)
            for key, (count, *fields) in expected.items():
                rows = db.execute("SELECT path,data_type,layout_bit,absolute_address,address_status "
                                  "FROM members WHERE plc=? AND db_number=?", key).fetchall()
                assert len(rows) == count, (key, len(rows), count)
                assert set(fields) <= {row[:2] for row in rows}, (key, fields)
                if project.name == "ModbusRTU.ap14" and key[1] == 2:
                    check_standard_rtu(key[0], rows)
                else:
                    assert all(row[2:] == (None, None, "symbolic-only") for row in rows)

    source = project.parent / "System"
    system = work / "System"
    system.mkdir()
    local = copyfile(project, work / project.name)
    index = offsets(copyfile(source / "PEData.idx", system / "PEData.idx").read_bytes())
    raw = (source / "PEData.plf").read_bytes()
    for plc, number, key, registration in REVISIONS[project.name]:
        start = index[0x22160C, key]
        pos = raw.index(registration, start, start + u32(raw, start)) + len(registration) - 1
        (system / "PEData.plf").write_bytes(raw[:pos] + b"9" + raw[pos + 1:])
        rejected = work / "invalid.sqlite"
        result = subprocess.run([engine, "read", local, rejected, "--plc", plc, "--db", str(number)], capture_output=True)
        assert result.returncode == 1 and not rejected.exists(), (plc, number, registration, result.stderr)
    if project.name == "ModbusRTU.ap14":
        # Both PLCs point to the same Send_Config library. Changing one PLC's
        # local FB number must neither use the other registration nor break it.
        program = index[0x221001, 0x3459]
        number_at = program + u32(raw, program + 104) + 33
        assert u32(raw, number_at) == 611
        copy = bytearray(raw)
        struct.pack_into("<I", copy, number_at, 612)
        (system / "PEData.plf").write_bytes(copy)
        result = subprocess.run([engine, "read", local, rejected, "--plc", "ModbusMaster", "--db", "1"], capture_output=True)
        assert result.returncode == 1 and not rejected.exists(), result.stderr
        subprocess.run([engine, "read", local, work / "other.sqlite", "--plc", "ModbusSlave", "--db", "1"], check=True)
        for old, new in ((b'StdO="8528"', b'StdO="8536"'), (b'claStart="304"', b'claStart="312"'),
                         (b'SlotNo="0"', b'SlotNo="1"')):
            copy = bytearray(raw)
            rewrite_page(copy, index[0x22160C, 0x3523], 64, True, lambda page: page.replace(old, new, 1))
            (system / "PEData.plf").write_bytes(copy)
            result = subprocess.run([engine, "read", local, rejected, "--plc", "ModbusSlave", "--db", "2"], capture_output=True)
            assert result.returncode == 1 and not rejected.exists(), (old, result.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path, action="append")
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as directory:
            verify(args.engine.resolve(), project.resolve(), Path(directory))
