"""Temporary, password-protected PostgreSQL fixture. No existing DSNs are read."""

import argparse
import os
import secrets
import socket
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

import psycopg

from investigator.agent import investigate, write
from investigator.demo import END, seed_empty
from investigator.source import connect


@contextmanager
def local_server(binary):
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        password = secrets.token_hex(25)
        pw = d / "initial"
        pw.write_text(password + "\n")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        data = d / "data"

        def cmd(exe, *args):
            name = exe + (".exe" if os.name == "nt" else "")
            subprocess.run(
                [str(binary / name), *args], check=True, stdout=subprocess.DEVNULL
            )

        cmd(
            "initdb",
            "-D",
            data,
            "-A",
            "scram-sha-256",
            "-U",
            "fixture",
            "--pwfile",
            pw,
            "-E",
            "UTF8",
            "--locale=C",
        )
        pw.unlink()
        cmd(
            "pg_ctl",
            "-D",
            data,
            "-l",
            d / "postgres.log",
            "-o",
            f"-p {port} -h 127.0.0.1 -c shared_buffers=32MB",
            "-w",
            "start",
        )
        try:
            local = f"127.0.0.1:{port}/postgres?sslmode=disable"
            with psycopg.connect(f"postgresql://fixture:{password}@{local}") as c:
                c.execute("CREATE SCHEMA fleet")
                c.execute("SET LOCAL search_path TO fleet")
                expected = seed_empty(c, pg=True)
                c.execute("CREATE ROLE observer LOGIN PASSWORD '" + password + "'")
                c.execute("GRANT USAGE ON SCHEMA fleet TO observer")
                c.execute("GRANT SELECT ON ALL TABLES IN SCHEMA fleet TO observer")
            yield f"postgresql://observer:{password}@{local}", expected
        finally:
            cmd("pg_ctl", "-D", data, "-w", "-m", "fast", "stop")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("bindir", type=Path)
    parser.add_argument("--ai", action="store_true")
    parser.add_argument("--out", type=Path)
    a = parser.parse_args()
    with local_server(a.bindir) as (dsn, answer):
        with connect(dsn, "fleet") as db:
            assert db.conn.execute("SHOW transaction_read_only").fetchone()[0] == "on"
            print(
                "Catalog",
                len(db.tables),
                "tables",
                len(db.metrics),
                "metrics",
                flush=True,
            )
            result = investigate(
                db,
                "Investigate the drop in total production energy in kWh. Which site and what changed?",
                end=END,
                model="qwen3.8:27b" if a.ai else None,
                embed=a.ai,
            )
        detail = result["detail"] or {}
        observed = {
            "pattern": result["finding"],
            "plant": detail.get("site"),
            "onset": detail.get("onset"),
        }
        result["source"] = "synthetic"
        print(
            observed,
            result["metric"],
            result["peer"],
            result["notes"],
            result["model_calls"],
            flush=True,
        )
        if a.out:
            print(write(result, a.out))
        if observed != answer:
            raise ValueError(f"Mismatch against the simulation key {answer}")


if __name__ == "__main__":
    main()
