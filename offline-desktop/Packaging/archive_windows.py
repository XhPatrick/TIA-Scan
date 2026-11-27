"""Assemble the portable Windows desktop distribution."""

import argparse
import subprocess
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
    empty = compile("", "", "exec")
    for name, entry in executable.toc.items():
        reject_ui_source(name)
        if name == "scan_ui" or name.startswith("scan_ui."):
            raise ValueError(f"Private UI module embedded in executable: {name}")
        if entry[-1] == PKG_ITEM_PYZ:
            pyz = executable.open_embedded_archive(name)
            for module in pyz.toc:
                if module != "scan_ui" and not module.startswith("scan_ui."):
                    continue
                if module not in empty_packages:
                    raise ValueError(f"Private UI bytecode embedded in PYZ: {module}")
                code = pyz.extract(module)
                if code is not None and (code.co_code, code.co_consts) != (empty.co_code, empty.co_consts):
                    raise ValueError(f"Non-empty package initializer embedded in PYZ: {module}")

    for path in runtime.rglob("*"):
        reject_ui_source(path.relative_to(runtime))
        if path.suffix.lower() == ".zip" and path.is_file():
            with ZipFile(path) as library:
                for member in library.namelist():
                    reject_ui_source(member)


def verify_reader(reader, version):
    verify_native_pe(reader)
    expected = f"ssdb {version} win-x64 dynamic-code=disabled"
    result = subprocess.run([str(reader.resolve()), "--version"], capture_output=True, encoding="utf-8")
    if result.returncode != 0 or result.stdout.strip() != expected:
        raise ValueError(f"The Windows x64 Native AOT reader must report: {expected}")


def archive_windows(app, engine, python_license, output, inno_compiler=None):
    packaging = Path(__file__).resolve().parent
    desktop = packaging.parent
    version = (desktop / "scan_ui" / "VERSION").read_text(encoding="ascii").strip()
    verify_reader(engine / "ssdb.exe", version)
    verify_ui(app, desktop)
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
        if inno_compiler:
            stage = archive.parent.resolve()
            with ZipFile(archive) as package:
                package.extractall(stage)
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
