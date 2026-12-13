"""Exercise the packaged launcher without the build interpreter or an external ssdb."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from test_table_interaction import make_snapshot


def verify_frozen_startup(executable):
    executable = Path(executable).resolve(strict=True)
    with TemporaryDirectory() as temp:
        work = Path(temp)
        source = work / "启动 验收.sqlite"
        make_snapshot(source, leaves=[("Run", "Bool", None, None, "symbolic-only")])
        env = os.environ.copy()
        for name in ("PYTHONHOME", "PYTHONPATH", "SSDB_EXECUTABLE", "QT_PLUGIN_PATH",
                     "QT_QPA_PLATFORM_PLUGIN_PATH"):
            env.pop(name, None)
        env.update(TEMP=temp, TMP=temp, TMPDIR=temp, QT_QPA_PLATFORM="offscreen")
        with subprocess.Popen([executable, source], cwd=work, env=env) as app:
            try:
                deadline = monotonic() + 30
                while monotonic() < deadline:
                    if app.poll() is not None:
                        raise RuntimeError(f"Packaged desktop exited during startup ({app.returncode})")
                    for session in work.glob("MingcedarScan-*/review.sqlite"):
                        try:
                            with closing(sqlite3.connect(session.as_uri() + "?mode=ro", uri=True)) as db:
                                rows = db.execute("SELECT path, data_type FROM leaves").fetchall()
                        except sqlite3.OperationalError:
                            continue  # The reader is still preparing the session.
                        if rows == [("Run", "Bool")]:
                            try:
                                app.wait(timeout=1)
                            except subprocess.TimeoutExpired:
                                return
                            raise RuntimeError(f"Packaged desktop exited after opening the session ({app.returncode})")
                    sleep(0.1)
                raise TimeoutError("Packaged desktop did not open the supplied SQLite snapshot")
            finally:
                if app.poll() is None:
                    app.terminate()
