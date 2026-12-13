import re
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from ipaddress import IPv4Address

from .i18n import tr
from .online_addresses import db_operand


# Match the operand units emitted by offline-db's DbTypes.ScalarTypes.
_SCALAR_GROUPS = (
    ("X", 1, ("Bool",)),
    ("X", 8, ("DT", "Date_And_Time")),
    ("B", 1, ("Byte", "Char", "SInt", "USInt")),
    ("B", 8, ("LInt", "ULInt", "LWord", "LReal", "LTime", "LTOD", "LTime_Of_Day", "LDT", "LDate_And_Time")),
    ("B", 12, ("DTL",)),
    ("W", 2, ("Word", "Int", "UInt", "WChar", "Date", "S5Time")),
    ("D", 4, ("DWord", "DInt", "UDInt", "Real", "Time", "TOD", "Time_Of_Day")),
)
_SCALARS = {name.upper(): (unit, size) for unit, size, names in _SCALAR_GROUPS for name in names}
S7_TYPES = tuple(name for _, _, names in _SCALAR_GROUPS for name in names) + ("String", "WString")
_STRING = re.compile(r"(W?STRING)(?:\[([0-9]+)\])?")
_NANOSECOND_TYPES = {"LTIME", "LTOD", "LDT", "DTL"}
# Snapshot.TypedOperand emits these identifiers only for verified DB storage.
_IDENTIFIERS = {
    "HW_ANY": "WORD", "HW_IO": "WORD", "HW_IOSYSTEM": "WORD", "HW_INTERFACE": "WORD",
    "HW_SUBMODULE": "WORD", "CONN_OUC": "WORD", "C_ALARM_S": "DWORD",
}


def _string_layout(kind):
    match = _STRING.fullmatch(kind)
    if match:
        try:
            capacity = int(match[2]) if match[2] is not None else 254
        except ValueError:
            return None
        wide = match[1] == "WSTRING"
        if capacity <= (16382 if wide else 254):
            return f"{match[1]}[{capacity}]", (4 + 2 * capacity if wide else 2 + capacity)
    return None


def is_supported_type(data_type):
    kind = data_type.strip().upper()
    return kind in _SCALARS or kind in _IDENTIFIERS or _string_layout(kind) is not None


def _operand(address, data_type):
    kind = data_type.strip().upper()
    kind = _IDENTIFIERS.get(kind, kind)
    scalar = _SCALARS.get(kind)
    if scalar is None:
        layout = _string_layout(kind)
        if layout is None:
            raise ValueError(tr("不支持此 S7 数据类型：{kind}", kind=data_type))
        if kind in ("STRING", "WSTRING"):
            # A manually selected string has no declared capacity. Only its header is known here.
            size = 2 if kind == "STRING" else 4
        else:
            kind, size = layout
        unit = "B"
    else:
        unit, size = scalar
    operand = address.strip().upper()
    if kind in ("DT", "DATE_AND_TIME"):
        operand = operand.removeprefix("P#")
        kind = "DT"
    elif kind == "TIME_OF_DAY":
        kind = "TOD"
    elif kind == "LTIME_OF_DAY":
        kind = "LTOD"
    elif kind == "LDATE_AND_TIME":
        kind = "LDT"
    parsed = db_operand(operand)
    if parsed is None:
        raise ValueError(tr("请输入完整的 DB 绝对地址，例如 DB1.DBX0.0 或 DB1.DBD4。"))
    if parsed.unit != unit:
        raise ValueError(tr("{kind} 需要 DB{unit} 地址。", kind=data_type, unit=unit))
    if kind == "DT" and parsed.bit != "0":
        raise ValueError(tr("DT 地址必须从字节的第 0 位开始。"))
    if not parsed.fits(size):
        raise ValueError(tr("DB 编号或字节偏移超出 S7 地址范围。"))
    return parsed.address, kind


def is_readable_s7(address, data_type):
    try:
        _operand(address, data_type)
    except ValueError:
        return False
    return True


def _tag(client, operand, kind):
    try:
        from snap7 import PLC4XTag
    except ModuleNotFoundError as exc:
        raise RuntimeError(tr("S7 依赖未安装，请安装 offline-desktop/requirements.txt。")) from exc
    if kind in ("STRING", "WSTRING"):
        header = PLC4XTag.parse(f"{operand}:{kind}[0]")
        width = 1 if kind == "STRING" else 2
        capacity_bytes = client.db_read(header.db_number, header.byte_offset, width)
        capacity = int.from_bytes(capacity_bytes, "big")
        operand, kind = _operand(operand, f"{kind}[{capacity}]")
    return PLC4XTag.parse(f"{operand}:{kind}")


@contextmanager
def _session(host, rack, slot, port):
    try:
        from snap7 import Client
    except ModuleNotFoundError as exc:
        raise RuntimeError(tr("S7 依赖未安装，请安装 offline-desktop/requirements.txt。")) from exc

    try:
        ip = IPv4Address(host.strip())
    except ValueError:
        raise ValueError(tr("请输入 PLC 的 IPv4 地址。")) from None
    if not (0 <= rack <= 7 and 0 <= slot <= 31 and 1 <= port <= 65535):
        raise ValueError(tr("请检查机架号（0–7）、槽号（0–31）和端口（1–65535）。"))
    # connect() negotiates an S7 session. The pinned client defaults to five
    # seconds for connection and receive operations, with auto-reconnect off.
    with Client() as client:
        client.connect(str(ip), rack, slot, tcp_port=port)
        yield client


def _wire_tag(tag):
    # Snap7's datetime/timedelta values lose the last three digits. Keep the original
    # bytes in the same request so the timestamp and its fraction always agree.
    if tag.datatype in _NANOSECOND_TYPES:
        return replace(tag, datatype="BYTE", count=tag.size)
    return tag


def _display_value(tag, value):
    if tag.datatype not in _NANOSECOND_TYPES:
        return str(value)
    from snap7.tags import decode_tag

    raw = bytearray(value)
    decoded = decode_tag(tag, raw)
    nano_bytes = raw[8:] if tag.datatype == "DTL" else raw
    ns = int.from_bytes(nano_bytes, "big", signed=tag.datatype == "LTIME")
    remainder = ns % 1000
    if not remainder:
        return str(decoded)
    # LTIME truncates toward zero. Negative fractions need the preceding microsecond.
    if ns < 0:
        decoded -= timedelta(microseconds=1)
    text = str(decoded)
    return text + ("" if "." in text else ".000000") + f"{remainder:03d}"


def read_s7(host: str, rack: int, slot: int, address: str | None, data_type: str, *, port: int = 102) -> str:
    operand = _operand(address, data_type) if address is not None else None
    with _session(host, rack, slot, port) as client:
        if operand is None:
            return "S7"
        tag = _tag(client, *operand)
        return _display_value(tag, client.read_tag(_wire_tag(tag)))


def _read_group(client, tags, stopped, connection_errors):
    if not tags or stopped():
        return []
    values = None
    if len(tags) > 1:
        try:
            values = client.read_tags([_wire_tag(tag) for tag in tags])
        except connection_errors:
            raise
        except Exception:
            # A rejected multi-read or decode gives no per-tag status. Retry just this group.
            pass
    results = []
    for index, tag in enumerate(tags):
        if values is None and stopped():
            break
        try:
            value = client.read_tag(_wire_tag(tag)) if values is None else values[index]
            results.append((True, _display_value(tag, value)))
        except connection_errors:
            raise
        except Exception as exc:
            results.append((False, str(exc) or type(exc).__name__))
    return results


def _read_large_string(client, tag, chunk_size, stopped):
    from snap7.tags import decode_tag

    # Snap7 normally splits read_tag internally. Check cancellation between
    # requests, then let its decoder see the header and complete string together.
    data = bytearray()
    for offset in range(0, tag.size, chunk_size):
        if stopped():
            return None
        size = min(chunk_size, tag.size - offset)
        data.extend(client.db_read(tag.db_number, tag.byte_offset + offset, size))
    return decode_tag(tag, data)


def read_s7_batch(host, rack, slot, targets, *, port=102, stopped):
    """Return per-tag results, raising session failures so all readings can be invalidated."""
    if not targets or stopped():
        return []
    with _session(host, rack, slot, port) as client:
        from snap7.error import S7ConnectionError, S7TimeoutError

        connection_errors = (OSError, S7ConnectionError, S7TimeoutError)
        client.multi_read_max_gap = 0
        # Bound each non-cancellable call by the negotiated PDU before Snap7 merges fields.
        # Allow 14 header bytes, 12 per address, and 4 plus even-padded data per reply item.
        budget = client.get_pdu_length() - 14
        # A single byte-area reply also has a 16-bit length in bits.
        chunk_size = min(budget - 4, 65535 // 8)
        max_tags = min(client.MAX_VARS, budget // 12)
        results, tags, used = [], [], 0
        for address, kind in targets:
            if stopped():
                break
            try:
                tag = _tag(client, *_operand(address, kind))
                if tag.size > chunk_size:
                    results.extend(_read_group(client, tags, stopped, connection_errors))
                    tags, used = [], 0
                    value = _read_large_string(client, tag, chunk_size, stopped)
                    if value is None:
                        break
                    results.append((True, value))
                    continue
            except connection_errors:
                raise
            except Exception as exc:
                results.extend(_read_group(client, tags, stopped, connection_errors))
                tags, used = [], 0
                results.append((False, str(exc) or type(exc).__name__))
                continue
            cost = 4 + tag.size + tag.size % 2
            if tags and (len(tags) >= max_tags or used + cost > budget):
                results.extend(_read_group(client, tags, stopped, connection_errors))
                tags, used = [], 0
            tags.append(tag)
            used += cost
        results.extend(_read_group(client, tags, stopped, connection_errors))
    return results
