"""Restricted relational plans for two SQL dialects with the same identifier syntax."""

import re
import sqlite3
from dataclasses import dataclass, field


def quote(name):
    if not re.fullmatch("[A-Za-z_][A-Za-z0-9_]{0,62}", name):
        raise ValueError("Invalid identifier")
    return f'"{name}"'


@dataclass
class _Ctx:
    catalog: dict

    def q(self, name):
        if name not in self.catalog:
            raise ValueError("Unregistered table")
        return quote(name)


@dataclass
class _Select:
    frm: str
    joins: list = field(default_factory=list)
    items: list = field(default_factory=list)


def _compile_expr(ctx, expr):
    if expr["expr"] == "bin" and expr["op"] == "=":
        return (
            _compile_expr(ctx, expr["left"]) + " = " + _compile_expr(ctx, expr["right"])
        )
    if expr["expr"] != "col" or expr["attr"] not in ctx.catalog.get(expr["entity"], {}):
        raise ValueError("Invalid reference")
    return ctx.q(expr["entity"]) + "." + quote(expr["attr"])


def _project_item(ctx, item):
    return _compile_expr(ctx, item["expr"]) + " AS " + quote(item["alias"])


def _linearize(ctx: _Ctx, op: dict) -> _Select:
    kind = op.get("op")
    if kind == "scan":
        alias = op.get("alias") or op["entity"]
        return _Select(frm=f"{ctx.q(op['entity'])} AS {ctx.q(alias)}")
    if kind == "project":
        items = [_project_item(ctx, item) for item in op.get("items") or []]
        sel = _linearize(ctx, op["input"])
        sel.items = items
        return sel
    if kind == "join":
        left = _linearize(ctx, op["left"])
        right = _linearize(ctx, op["right"])
        jt = "INNER JOIN"
        on = " AND ".join(_compile_expr(ctx, p) for p in op.get("on") or [])
        right_from = right.frm
        left.joins.append(f"{jt} {right_from}" + (f" ON {on}" if on else ""))
        left.joins.extend(right.joins)
        return left

    raise ValueError("Unsupported relational operation")


def checked_sql(catalog, ir, max_rows):
    if (
        ir["kind"] != "query"
        or ir["op"]["op"] != "limit"
        or ir["op"]["count"] != max_rows + 1
    ):
        raise ValueError("Only bounded queries allowed.")
    sel = _linearize(_Ctx(catalog), ir["op"]["input"])
    if not sel.items:
        raise ValueError("Explicit projection required")
    query = f"SELECT {', '.join(sel.items)} FROM {sel.frm} {' '.join(sel.joins)} LIMIT {max_rows + 1}"
    # Validate this exact projection on an isolated synthetic schema before live replay.
    sandbox = sqlite3.connect(":memory:")
    try:
        for table, fields in catalog.items():
            if not fields:
                continue
            sandbox.execute(
                f"CREATE TABLE {quote(table)} ({', '.join(map(quote, fields))})"
            )
            sandbox.execute(
                f"INSERT INTO {quote(table)} VALUES ({','.join('1' for _ in fields)})"
            )
        sandbox.execute("PRAGMA query_only=ON")
        sandbox.execute(query).fetchall()
    finally:
        sandbox.close()
    return query
