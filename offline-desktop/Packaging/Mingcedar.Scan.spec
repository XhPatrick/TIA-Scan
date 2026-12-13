from pathlib import Path
from PyInstaller.utils.hooks import copy_metadata
from PyInstaller.utils.win32 import versioninfo as vi

desktop = Path(SPECPATH).parent
ui = desktop / "scan_ui"
analysis = Analysis(
    [str(desktop / "main.py")],
    pathex=[str(desktop)],
    # Leave even the Python loaders of the LGPL libraries replaceable.
    module_collection_mode={"asyncua": "py", "PySide6": "py", "shiboken6": "py"},
    datas=[
        (str(ui / "theme.qss"), "scan_ui"),
        (str(ui / "assets"), "scan_ui/assets"),
        (str(ui / "VERSION"), "scan_ui"),
        *copy_metadata("asyncua", recursive=True),
        *copy_metadata("python-snap7"),
    ],
)
# Analyze the Python imports first so Qt hooks and standard-library dependencies
# are collected even though the application modules ship as native extensions.
native = Path(workpath).parent / "native-ui"
dependencies = []
for name, source, kind in analysis.pure:
    path = Path(source)
    if not path.is_relative_to(ui) or (path.name == "__init__.py" and not path.read_text(encoding="utf-8").strip()):
        dependencies.append((name, source, kind))
        continue
    relative = path.relative_to(desktop).with_suffix(".pyd")
    extension = native / relative
    if not extension.is_file():
        raise FileNotFoundError(f"Missing native UI module: {extension}")
    analysis.binaries.append((str(relative), str(extension), "EXTENSION"))
analysis.pure[:] = dependencies
analysis.datas[:] = [entry for entry in analysis.datas
                     if Path(entry[0]).suffix != ".qm" or Path(entry[0]).name == "qtbase_zh_CN.qm"]

version = (ui / "VERSION").read_text(encoding="ascii").strip()
numbers = (*map(int, version.split(".")), 0)
properties = {"CompanyName": "HQ XSYS", "ProductName": "Mingcedar Scan",
              "FileDescription": "Mingcedar Scan", "OriginalFilename": "Mingcedar.Scan.exe",
              "FileVersion": version, "ProductVersion": version}
metadata = vi.VSVersionInfo(
    ffi=vi.FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[vi.StringFileInfo([vi.StringTable("040904B0", [vi.StringStruct(k, v) for k, v in properties.items()])]),
          vi.VarFileInfo([vi.VarStruct("Translation", [1033, 1200])])],
)
archive = PYZ(analysis.pure)
app = EXE(archive, analysis.scripts, [], exclude_binaries=True, name="Mingcedar.Scan",
          console=False, upx=False, icon=str(ui / "assets" / "HQScan.ico"),
          contents_directory="runtime", version=metadata)
bundle = COLLECT(app, analysis.binaries, analysis.datas, name="Mingcedar.Scan", upx=False)
