"""Run a Python check against a temporary, loopback-only PostgreSQL cluster."""
from contextlib import contextmanager
import os
from pathlib import Path
import shlex
import socket
import subprocess
import sys
import tempfile

from pgserver._commands import POSTGRES_BIN_PATH


@contextmanager
def temporary_database():
    with tempfile.TemporaryDirectory(prefix="rig-pg-") as directory:
        root = Path(directory)
        data = root / "data"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        subprocess.run([
            POSTGRES_BIN_PATH / "initdb", "-D", data, "-U", "postgres",
            "--auth=trust", "--encoding=UTF8", "--locale=C",
        ], check=True, stdout=subprocess.DEVNULL)
        control = [POSTGRES_BIN_PATH / "pg_ctl", "-D", data, "-w"]
        subprocess.run([*control, "-l", root / "server.log", "-o",
                        shlex.join(["-h", "127.0.0.1", "-p", str(port), "-k", str(root)]), "start"], check=True)
        try:
            subprocess.run([POSTGRES_BIN_PATH / "createdb", "-h", "127.0.0.1",
                            "-p", str(port), "-U", "postgres", "rig_test"], check=True)
            url = f"postgresql://postgres@127.0.0.1:{port}/rig_test"
            yield {"DATABASE_URL": url, "POOL_SCHEMA_DATABASE_URL": url,
                   "RIG_TEST_DATABASE_URL": url}
        finally:
            subprocess.run([*control, "-m", "fast", "stop"], check=True)


if __name__ == "__main__":
    with temporary_database() as urls:
        status = subprocess.run([sys.executable, *sys.argv[1:]], env=os.environ | urls).returncode
    raise SystemExit(status)
