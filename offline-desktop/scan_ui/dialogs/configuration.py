from pathlib import Path

from PySide6.QtWidgets import QFileDialog

from ..configuration import load_settings, save_json
from ..i18n import tr


def choose_configuration(parent):
    path, _ = QFileDialog.getOpenFileName(parent, tr("读取配置"), "", tr("扫描配置 (*.json)"))
    return load_settings(path) if path else None


def save_configuration(parent, settings):
    path, _ = QFileDialog.getSaveFileName(parent, tr("保存配置"), tr("扫描配置.json"), tr("扫描配置 (*.json)"))
    if not path:
        return False
    target = Path(path)
    save_json(target if target.suffix else target.with_suffix(".json"), settings)
    return True
