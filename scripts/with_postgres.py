"""Run a Python check against a temporary, loopback-only PostgreSQL cluster."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

from pgserver._commands import POSTGRES_BIN_PATH


def main(args):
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
                        f"-h 127.0.0.1 -p {port} -k '{root}'", "start"], check=True)
        try:
            subprocess.run([POSTGRES_BIN_PATH / "createdb", "-h", "127.0.0.1",
                            "-p", str(port), "-U", "postgres", "rig_test"], check=True)
            url = f"postgresql://postgres@127.0.0.1:{port}/rig_test"
            env = dict(os.environ, DATABASE_URL=url, POOL_SCHEMA_DATABASE_URL=url,
                       RIG_TEST_DATABASE_URL=url)
            return subprocess.run([sys.executable, *args], env=env).returncode
        finally:
            subprocess.run([*control, "-m", "fast", "stop"], check=True)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
