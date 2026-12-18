"""Schema discovery and controlled, sandbox-first relational plans."""

import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .plans import checked_sql

ID = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,62}\Z")
PRIVATE = re.compile(
    r"password|secret|credential|token|answer_key|credit_card|ssn|email|phone|address|private|api_key",
    re.IGNORECASE,
)
MAX_ROWS = 100_000


@dataclass(frozen=True)
class Metric:
    table: str
    clock: str
    field: str = ""
    # Child column, parent table and unique parent key.
    via: tuple = ()

    @property
    def key(self):
        return self.table + "." + (self.field or "rows")

    @property
    def description(self):
        parent = self.via[1] if self.via else self.table
        words = self.field.replace("_", " ").removesuffix(" ms")
        unit = " time in milliseconds" if self.field.endswith("_ms") else ""
        concept = f"total and average {words}{unit}" if self.field else "row count only"
        return f"{self.key} | {concept} by {parent}.{self.clock}"


def catalog(conn, pg, schema):
    """Only use table metadata. No sampling of customer records or text."""
    if pg:
        cols = conn.execute(
            """
          SELECT c.table_name,c.column_name,c.data_type
          FROM information_schema.columns c JOIN information_schema.tables t
          USING(table_schema, table_name)
          WHERE c.table_schema=%s AND t.table_type='BASE TABLE'
          ORDER BY c.table_name,c.ordinal_position""",
            (schema,),
        ).fetchall()
        links = conn.execute(
            """
          SELECT src.relname,a.attname,dst.relname,b.attname
          FROM pg_constraint f JOIN pg_class src ON src.oid=f.conrelid
          JOIN pg_class dst ON dst.oid=f.confrelid
          JOIN pg_namespace ns ON ns.oid=src.relnamespace
          JOIN pg_attribute a ON a.attrelid=src.oid AND a.attnum=f.conkey[1]
          JOIN pg_attribute b ON b.attrelid=dst.oid AND b.attnum=f.confkey[1]
          WHERE f.contype='f' AND cardinality(f.conkey)=1 AND ns.nspname=%s
          AND src.relnamespace=dst.relnamespace""",
            (schema,),
        ).fetchall()
    else:
        cols, links = [], []
        for (t,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ):
            if not ID.fullmatch(t) or t.startswith("sqlite_"):
                continue
            cols += [(t, r[1], r[2]) for r in conn.execute(f'PRAGMA table_info("{t}")')]
            fk = conn.execute(f'PRAGMA foreign_key_list("{t}")').fetchall()
            links += [
                (t, r[3], r[2], r[4])
                for r in fk
                if sum(x[0] == r[0] for x in fk) == 1 and r[4]
            ]
    tables = {}
    for t, k, typ in cols:
        if all(ID.fullmatch(v) and not PRIVATE.search(v) for v in (t, k)):
            tables.setdefault(t, {})[k] = typ.upper()
    links = sorted(
        (a, b, c, d)
        for a, b, c, d in links
        if b in tables.get(a, {}) and d in tables.get(c, {}) and a != c
    )
    return tables, links


def discover(tables, links):
    def clock(t):
        dates = [
            k
            for k, v in tables[t].items()
            if v.startswith(("DATE", "TIMESTAMP"))
            or (v == "TEXT" and k.endswith(("_at", "_date", "_day")))
        ]
        return min(
            dates,
            key=lambda k: (
                not k.endswith(
                    (
                        "started_at",
                        "created_at",
                        "occurred_at",
                        "sent_at",
                        "enrolled_at",
                    )
                ),
                k,
            ),
            default="",
        )

    metrics = {}
    for t, fields in tables.items():
        dt, via = clock(t), ()
        if not dt:
            paths = [(a, b, c) for src, a, b, c in links if src == t and clock(b)]
            if not paths:
                continue
            via = min(paths, key=lambda p: (not clock(p[1]).endswith("started_at"), p))
            dt = clock(via[1])
        measures = [
            k
            for k, v in fields.items()
            if re.match(r"INT|BIGINT|SMALLINT|DECIMAL|NUMERIC|REAL|DOUBLE|FLOAT", v)
            and not re.search(
                r"(^id$|_id$|^version$|^rows$|_key$|^guid$)", k, re.IGNORECASE
            )
        ]
        for field in [""] + measures:
            m = Metric(t, dt, field, via)
            metrics[m.key] = m
    return metrics


def col(t, k):
    return {"expr": "col", "entity": t, "attr": k}


def scan(t):
    return {"op": "scan", "entity": t, "alias": t}


def plan(m, dimension=None):
    root = scan(m.table)
    t = m.table
    if m.via:
        key, t, ref = m.via
        root = {
            "op": "join",
            "joinType": "inner",
            "left": root,
            "right": scan(t),
            "on": [
                {
                    "expr": "bin",
                    "op": "=",
                    "left": col(m.table, key),
                    "right": col(t, ref),
                }
            ],
        }
    items = [{"expr": col(t, m.clock), "alias": "event_time"}]
    if m.field:
        items.append({"expr": col(m.table, m.field), "alias": "amount"})
    if dimension:
        items.append({"expr": col(m.table, dimension), "alias": "slice_key"})
    return {
        "kind": "query",
        "op": {
            "op": "limit",
            "count": MAX_ROWS + 1,
            "input": {"op": "project", "items": items, "input": root},
        },
    }


class Warehouse:
    def __init__(self, conn, pg, schema):
        self.conn = conn
        self.catalog, self.links = catalog(conn, pg, schema)
        self.tables = sorted(self.catalog)
        self.metrics = discover(self.catalog, self.links)
        self.trace = []

    def read(self, key, dimension=None):
        m = self.metrics[key]
        if dimension and dimension not in (
            "plant_code",
            "region",
            "zone",
            "channel",
            "platform",
        ):
            raise ValueError("Disallowed dimension")
        query = checked_sql(self.catalog, plan(m, dimension), MAX_ROWS)
        rows = self.conn.execute(query).fetchmany(MAX_ROWS + 1)
        self.trace.append(
            {"metric": key, "sql": query, "sandbox": "passed", "rows": len(rows)}
        )
        if len(rows) > MAX_ROWS:
            raise ValueError(
                "Row budget exceeded. Use a smaller reporting table or daily rollup."
            )
        return rows


@contextmanager
def connect(dsn, schema="public"):
    pg = dsn.startswith(("postgresql://", "postgres://"))
    if (
        not ID.fullmatch(schema)
        or schema.startswith("pg_")
        or schema == "information_schema"
    ):
        raise ValueError("Invalid reporting schema.")
    if pg:
        import psycopg
        from psycopg import sql

        conn = psycopg.connect(dsn, connect_timeout=6)
        conn.read_only = True
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
    else:
        path = Path(dsn).resolve(strict=True)
        conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        if pg:
            conn.execute("SET LOCAL statement_timeout='12s'")
            conn.execute("SET LOCAL TIME ZONE 'UTC'")
            conn.execute(
                sql.SQL("SET LOCAL search_path TO pg_catalog, {}").format(
                    sql.Identifier(schema)
                )
            )
            if conn.execute("SHOW transaction_read_only").fetchone()[0] != "on":
                raise RuntimeError("Read-only connection required.")
        else:
            conn.execute("PRAGMA query_only=ON")
            conn.execute("PRAGMA trusted_schema=OFF")
            conn.execute("BEGIN")
        yield Warehouse(conn, pg, schema)
    finally:
        conn.rollback()
        conn.close()
