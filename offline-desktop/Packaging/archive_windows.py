"""Assemble the portable Windows desktop distribution."""

import argparse
from importlib.metadata import version as installed_version
import os
import subprocess
import sys
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

import pefile
from PyInstaller.archive.readers import CArchiveReader, PKG_ITEM_PYZ


def verify_native_pe(path, module=None):
    try:
        with pefile.PE(str(path), fast_load=True) as image:
            header = image.FILE_HEADER
            if (header.Machine != pefile.MACHINE_TYPE["IMAGE_FILE_MACHINE_AMD64"]
                    or image.OPTIONAL_HEADER.Magic != pefile.OPTIONAL_HEADER_MAGIC_PE_PLUS):
                raise ValueError(f"Expected a Windows x64 PE32+ image: {path}")
            if not header.IMAGE_FILE_EXECUTABLE_IMAGE or image.is_dll() != (module is not None):
                raise ValueError(f"Incorrect EXE/DLL image type: {path}")
            directories = image.OPTIONAL_HEADER.DATA_DIRECTORY
            clr_index = pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_COM_DESCRIPTOR"]
            if len(directories) > clr_index:
                clr = directories[clr_index]
                if clr.VirtualAddress or clr.Size:
                    raise ValueError(f"Expected native code; found a CLR header: {path}")
            if module is not None:
                image.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_EXPORT"]])
                exports = getattr(image, "DIRECTORY_ENTRY_EXPORT", None)
                initializer = f"PyInit_{module}".encode("ascii")
                if exports is None or not any(s.name == initializer for s in exports.symbols):
                    raise ValueError(f"Missing Python extension export {initializer.decode()}: {path}")
    except pefile.PEFormatError as exc:
        raise ValueError(f"Invalid Windows executable: {path}: {exc}") from exc


def reject_ui_source(name):
    path = PurePosixPath(str(name).replace("\\", "/").casefold())
    if "scan_ui" in path.parts and path.suffix in {
        ".py", ".pyc", ".pyo", ".pyx", ".pxd", ".c", ".cpp", ".h", ".pdb",
    }:
        raise ValueError(f"Private UI build artifact in release: {name}")


def verify_ui(app, desktop):
    runtime = app / "runtime"
    empty_packages = set()
    for source in (desktop / "scan_ui").rglob("*.py"):
        relative = source.relative_to(desktop)
        if source.name == "__init__.py" and not source.read_text(encoding="utf-8").strip():
            empty_packages.add(".".join(relative.parent.parts))
            continue
        extension = runtime / relative.with_suffix(".pyd")
        if not extension.is_file():
            raise FileNotFoundError(f"Missing compiled UI module: {extension}")
        module = source.parent.name if source.name == "__init__.py" else source.stem
        verify_native_pe(extension, module)

    # The launcher and third-party modules share the executable with the PYZ.
    # Only empty first-party package initializers belong in that bytecode archive.
    executable = CArchiveReader(str(app / "Mingcedar.Scan.exe"))
    required = {"snap7.client", "snap7.tags", "cryptography.x509"}
    empty = compile("", "", "exec")
    for name, entry in executable.toc.items():
        reject_ui_source(name)
        if name == "scan_ui" or name.startswith("scan_ui."):
            raise ValueError(f"Private UI module embedded in executable: {name}")
        if entry[-1] == PKG_ITEM_PYZ:
            pyz = executable.open_embedded_archive(name)
            required.difference_update(pyz.toc)
            for module in pyz.toc:
                if module.partition(".")[0] in ("asyncua", "PySide6", "shiboken6"):
                    raise ValueError(f"Replaceable library embedded in PYZ: {module}")
                if module != "scan_ui" and not module.startswith("scan_ui."):
                    continue
                if module not in empty_packages:
                    raise ValueError(f"Private UI bytecode embedded in PYZ: {module}")
                code = pyz.extract(module)
                if code is not None and (code.co_code, code.co_consts) != (empty.co_code, empty.co_consts):
                    raise ValueError(f"Non-empty package initializer embedded in PYZ: {module}")

    if required:
        raise ValueError(f"Missing protocol modules in PYZ: {sorted(required)}")
    for module in ("asyncua/__init__.py", "asyncua/client/client.py", "asyncua/crypto/security_policies.py",
                   "PySide6/__init__.py", "shiboken6/__init__.py", "PySide6/Qt6Core.dll",
                   "PySide6/QtCore.pyd", "shiboken6/Shiboken.pyd"):
        if not (runtime / module).is_file():
            raise FileNotFoundError(f"Missing external library module: {module}")

    for path in runtime.rglob("*"):
        reject_ui_source(path.relative_to(runtime))
        if path.suffix.lower() == ".zip" and path.is_file():
            with ZipFile(path) as library:
                for member in library.namelist():
                    reject_ui_source(member)


def verify_licenses(app):
    licenses = app / "licenses"
    runtime = app / "runtime"

    def require(path, *phrases):
        text = path.read_text(encoding="utf-8")
        for phrase in phrases:
            if phrase not in text:
                raise ValueError(f"Missing {phrase!r} in {path}")

    qt = installed_version("PySide6-Essentials")
    ua = installed_version("asyncua")
    s7 = installed_version("python-snap7")
    require(licenses / "LICENSE.txt", "GNU GENERAL PUBLIC LICENSE", "Version 3, 29 June 2007",
            "END OF TERMS AND CONDITIONS")
    require(licenses / "Qt/NOTICE.txt", f"qt-everywhere-src-{qt}.tar.xz",
            f"pyside-setup-everywhere-src-{qt}.tar.xz", f"Shiboken6 {installed_version('shiboken6')}")
    require(licenses / "Qt/LGPL-3.0.txt", "GNU LESSER GENERAL PUBLIC LICENSE", "4. Combined Works.")
    require(licenses / "Qt/GPL-3.0.txt", "GNU GENERAL PUBLIC LICENSE", "END OF TERMS AND CONDITIONS")
    require(licenses / "THIRD_PARTY_NOTICES.txt", f"asyncua/{ua}/#files", f"python-snap7 {s7}")
    require(runtime / f"asyncua-{ua}.dist-info/licenses/COPYING", "GNU LESSER GENERAL PUBLIC LICENSE",
            "4. Combined Works.")
    require(runtime / f"python_snap7-{s7}.dist-info/licenses/LICENSE", "Permission is hereby granted")


def verify_reader(reader, version):
    verify_native_pe(reader)
    expected = f"ssdb {version} win-x64 dynamic-code=disabled"
    result = subprocess.run([str(reader.resolve()), "--version"], capture_output=True, encoding="utf-8")
    if result.returncode != 0 or result.stdout.strip() != expected:
        raise ValueError(f"The Windows x64 Native AOT reader must report: {expected}")


def verify_packaged_desktop(app, desktop):
    # Run the extracted Cython modules with the build interpreter. Qt can
    # dispatch different signal arguments to compiled and Python callbacks.
    env = os.environ.copy()
    env.pop("SSDB_EXECUTABLE", None)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = os.pathsep.join((str(app / "runtime"), str(desktop / "tests")))
    # The shipped PySide6 package loads first. QtTest is only in the build
    # environment; make it available to the tests without shipping it.
    run_tests = """
import unittest
from importlib.metadata import distribution
import PySide6
import shiboken6
from PySide6 import QtCore, QtGui, QtWidgets
installed = distribution("PySide6-Essentials")
if not (installed.version == QtCore.qVersion() == PySide6.__version__ == shiboken6.__version__):
    raise ValueError("Bundled Qt version differs from the third-party notice")
PySide6.__path__.append(str(installed.locate_file("PySide6")))
from PySide6 import QtTest
PySide6.__path__.pop()
import sys
from verify_frozen_startup import verify_frozen_startup
verify_frozen_startup(sys.argv.pop(1))
unittest.main(module=None)
"""
    subprocess.run([
        sys.executable, "-B", "-P", "-c", run_tests,
        str(app.resolve() / ("Mingcedar.Scan.exe" if os.name == "nt" else "Mingcedar.Scan")),
        "test_third_party_licenses.ThirdPartyLicenses.test_about_shows_notices_and_offline_licenses",
        "test_workspace_scan.WorkspaceScan.test_mismatched_source_requires_confirmation_before_listing_and_reading",
        "test_online_connection_details",
        "test_online_project_connection",
        "test_online_workspace.OnlineWorkspace.test_edit_endpoint_discards_an_inflight_result",
        "test_online_workspace.OnlineWorkspace.test_manual_address_is_scoped_to_the_selected_plc_and_merges_its_scan_row",
        "test_online_workspace.OnlineWorkspace.test_test_connection_and_read_show_distinct_results",
        "test_table_interaction.PointAddresses.test_twin_blocks_keep_controller_across_selection_export_and_session_reopen",
        "test_online_s7_loopback",
        "test_online_opc.OpcRead.test_read_only_sessions",
        "test_online_opc.OpcRead.test_monitor_keeps_the_same_node_after_namespace_reordering",
    ], cwd=app, env=env, timeout=180, check=True)


def archive_windows(app, engine, python_license, output, inno_compiler=None):
    packaging = Path(__file__).resolve().parent
    desktop = packaging.parent
    version = (desktop / "scan_ui" / "VERSION").read_text(encoding="ascii").strip()
    bundle = f"Mingcedar-Scan-{version}-Windows-x64"
    target = output / f"{bundle}.zip"
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temporary:
        archive = Path(temporary) / target.name
        with ZipFile(archive, "w", ZIP_DEFLATED) as package:
            package.write(app / "Mingcedar.Scan.exe", f"{bundle}/Mingcedar.Scan.exe")
            if not (app / "runtime" / "python314.dll").is_file():
                raise FileNotFoundError("Missing bundled Python runtime")
            for path in sorted((app / "runtime").rglob("*")):
                if path.is_file():
                    package.write(path, Path(bundle) / path.relative_to(app))
            for name in ("ssdb.exe", "e_sqlite3.dll"):
                package.write(engine / name, f"{bundle}/runtime/{name}")
            for path in sorted((packaging / "licenses").rglob("*")):
                if path.is_file():
                    package.write(path, Path(bundle) / path.relative_to(packaging))
            package.write(desktop.parent / "LICENSE.txt", f"{bundle}/licenses/LICENSE.txt")
            package.write(packaging / "THIRD_PARTY_NOTICES.txt", f"{bundle}/licenses/THIRD_PARTY_NOTICES.txt")
            package.write(python_license, f"{bundle}/licenses/Python-LICENSE.txt")
            package.write(desktop / "使用说明.txt", f"{bundle}/使用说明.txt")
        stage = archive.parent.resolve()
        with ZipFile(archive) as package:
            package.extractall(stage)
        extracted = stage / bundle
        verify_licenses(extracted)
        verify_reader(extracted / "runtime" / "ssdb.exe", version)
        verify_ui(extracted, desktop)
        verify_packaged_desktop(extracted, desktop)
        if inno_compiler:
            subprocess.run([
                inno_compiler, f"/DPayloadDir={stage / bundle}", f"/DAppVersion={version}",
                f"/O{stage}", str(packaging / "Mingcedar.Scan.iss"),
            ], check=True)
            installer = stage / f"{bundle}-Setup.exe"
            installer.replace(output / installer.name)
        archive.replace(target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--python-license", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--inno-compiler", help="Path to ISCC.exe to also build the per-user installer")
    print(archive_windows(**vars(parser.parse_args())))
