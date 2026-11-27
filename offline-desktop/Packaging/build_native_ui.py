"""Compile the application's Python modules for the Windows desktop package."""

import os
import sys
from contextlib import chdir
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory

from Cython.Build import cythonize
from setuptools import Distribution, Extension
from setuptools.command.build_ext import build_ext


def build(output):
    output.mkdir(parents=True, exist_ok=True)
    os.chdir(Path(__file__).resolve().parents[1])
    modules = {}
    for source in sorted(Path("scan_ui").rglob("*.py")):
        if source.name == "__init__.py" and not source.read_text(encoding="utf-8").strip():
            continue
        module = source.parent if source.name == "__init__.py" else source.with_suffix("")
        modules[".".join(module.parts)] = source

    with TemporaryDirectory(dir=output.parent) as temporary:
        work = Path(temporary)
        extensions = cythonize(
            [Extension(name, [str(source)]) for name, source in modules.items()],
            build_dir=str(work / "c"), compiler_directives={"language_level": 3, "annotation_typing": False},
        )
        compiler = build_ext(Distribution({"ext_modules": extensions}))
        compiler.build_lib = str(work / "lib")
        compiler.build_temp = str(work / "obj")
        compiler.ensure_finalized()
        # MSVC embeds the C filename in the module. Keep it relative in distributed binaries.
        generated = work / "c"
        for extension in extensions:
            extension.sources = [str(Path(path).relative_to(generated)) for path in extension.sources]
        with chdir(generated):
            compiler.run()
        for name, source in modules.items():
            destination = output / source.with_suffix(".pyd")
            destination.parent.mkdir(parents=True, exist_ok=True)
            copy2(compiler.get_ext_fullpath(name), destination)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
