import json
import math
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import unquote

from .i18n import tr


RULE_GROUPS = (
    ("保留", "keepEnabled", ("includeDBs", "DB 编号"), ("includeNames", "符号关键词")),
    ("排除", "excludeEnabled", ("excludeDBs", "DB 编号"), ("excludeNames", "符号关键词")),
    ("报警", "alarmEnabled", ("alarmIncludeNames", "匹配关键词"), ("alarmExcludeNames", "排除关键词")),
    ("趋势", "trendEnabled", ("trendIncludeNames", "Bool 关键词"), ("trendExcludeNames", "排除关键词")),
)


def defaults():
    rules = {"analogDeadband": 0.1, "trendAnalogEnabled": False}
    for _, enabled, *fields in RULE_GROUPS:
        rules[enabled] = False
        rules.update((key, []) for key, _ in fields)
    return rules


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save_json(path, data):
    target = Path(path)
    with NamedTemporaryFile(dir=target.parent, mode="w", encoding="utf-8", delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(data, stream, ensure_ascii=False, indent=2)
    try:
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def rule_entries(text):
    start = 0
    quoted = indexed = False
    for i, ch in enumerate(text):
        if ch == '"':
            quoted = not quoted
        if not quoted and ch == "[":
            indexed = True
        if not quoted and ch == "]":
            indexed = False
        if ch in "\r\n" or (not quoted and not indexed and ch in ",;"):
            if entry := text[start:i].strip():
                yield entry
            start = i + 1
            quoted = indexed = False
    if entry := text[start:].strip():
        yield entry


def read_rules(raw):
    if not isinstance(raw, dict):
        raise ValueError(tr("请选择规则 JSON 文件。"))
    rules = defaults() | raw
    for _, enabled, *fields in RULE_GROUPS:
        lists = [rules[key] for key, _ in fields]
        if any(not isinstance(values, list) or not all(isinstance(item, str) for item in values) for values in lists):
            raise ValueError(tr("规则文件的条件须为文本列表。"))
        if enabled not in raw:
            rules[enabled] = any(lists)
    for value in rules["includeDBs"] + rules["excludeDBs"]:
        match = re.fullmatch(r"\s*(?:DB\s*)?(\d+)(?:\s*-\s*(?:DB\s*)?(\d+))?\s*", value, re.I)
        if not match or (match[2] and int(match[2]) < int(match[1])):
            raise ValueError(tr("DB 范围无效：{value}", value=value))
    analog = raw.get("trendAnalogEnabled", bool(rules["trendIncludeNames"]))
    if not isinstance(analog, bool):
        raise ValueError(tr("模拟量趋势开关须为布尔值。"))
    rules["trendAnalogEnabled"] = analog
    value = float(rules["analogDeadband"])
    if not math.isfinite(value) or not 0 <= value <= 1000:
        raise ValueError(tr("模拟量死区应在 0 到 1000 之间。"))
    rules["analogDeadband"] = value
    if raw.get("useProjectTreeSelection"):
        rules["scopeBlocks"] = legacy_blocks(raw)
    return rules


def legacy_blocks(settings):
    blocks = []
    if settings.get("useProjectTreeSelection"):
        for item in settings.get("includeProjectDataBlockKeys", []):
            parts = item.split("|")
            if len(parts) != 5 or parts[0] != "DB" or not parts[4].isdigit() or int(parts[4]) < 1:
                raise ValueError(tr("项目树中的 DB 无效：{item}", item=item))
            blocks.append(dict(plc=unquote(parts[1]), db_name=unquote(parts[3]), db_number=int(parts[4])))
    return blocks or None


def load_settings(path):
    raw = read_json(path)
    if "rules" in raw:
        return raw | {"rules": read_rules(raw["rules"])}
    if "projectPath" not in raw or "filters" not in raw:
        raise ValueError(tr("请选择扫描配置。"))
    rules_path = raw.get("rulesProfilePath")
    filters = raw["filters"]
    if raw.get("includePlcNames") or any(filters.get(key) for key in ("includeTables", "excludeTables", "excludeGroupPaths")):
        raise ValueError(tr("此配置包含独立 PLC 或分组条件，请在项目树中选择 DB 后保存新配置。"))
    if rules_path:
        rules = read_rules(read_json(Path(path).parent / rules_path))
    else:
        rules = read_rules(legacy_rules(filters, raw.get("classification") or {}))
    return dict(projectPath=raw["projectPath"], rules=rules,
                blocks=rules.get("scopeBlocks") if rules_path else legacy_blocks(filters))


def legacy_rules(filters, classification):
    rules = {key: filters.get(key) or [] for key in ("includeDBs", "excludeDBs", "includeNames", "excludeNames")}
    names = {
        "alarm-include": "alarmIncludeNames", "alarm-exclude": "alarmExcludeNames",
        "trend-digital-include": "trendIncludeNames", "trend-exclude": "trendExcludeNames",
    }
    for items in classification.values():
        if not isinstance(items, list):
            continue
        for item in items:
            name = item.get("name")
            if name in names:
                rules[names[name]] = item.get("namePatterns") or []
            elif name == "trend-analog-enable":
                rules["analogDeadband"] = item.get("setDeadband", 0.1)
    return rules
