"""Load Neptune bulk-loader-format CSVs through Gremlin.

Real Neptune loads these same files from S3 with its Bulk Loader API
(POST https://<endpoint>:8182/loader). There's no S3 locally, so this script
reads the files and upserts them with mergeV / mergeE instead. The files
themselves are valid Neptune bulk-load files, so you can reuse them unchanged.

Neptune CSV header format:
  vertices: ~id, ~label, <name>:<Type>[(single|set)], ...
  edges:    ~id, ~from, ~to, ~label, <name>:<Type>, ...

Usage:  python scripts/load_csv.py [--reset] [--data DIR]   (DIR defaults to data/)
"""
import csv
import sys
import time
from pathlib import Path

from gremlin_python.process.graph_traversal import __
from gremlin_python.process.traversal import Cardinality, Direction, T

from connection import connect

DATA = Path(__file__).resolve().parent.parent / "data"
BATCH = 50  # Neptune guidance: batch many small writes into one request rather than one per element

CASTS = {
    "string": str, "int": int, "long": int, "short": int, "byte": int,
    "double": float, "float": float, "bool": lambda v: v.lower() == "true", "boolean": lambda v: v.lower() == "true",
}


def parse_header(col: str):
    """'runways:Int(single)' -> ('runways', int, 'single')."""
    name, _, typ = col.partition(":")
    card = "set"  # Neptune's default
    if "(" in typ:
        typ, card = typ.rstrip(")").split("(")
    return name, CASTS.get(typ.lower() or "string", str), card.lower()


def read(path: Path):
    with path.open(newline="") as f:
        rows = list(csv.reader(f))
    header, body = rows[0], rows[1:]
    return header, body


def load_vertices(g, path: Path) -> int:
    header, rows = read(path)
    props = {i: parse_header(c) for i, c in enumerate(header) if not c.startswith("~")}
    id_i, label_i = header.index("~id"), header.index("~label")
    n = 0
    for start in range(0, len(rows), BATCH):
        t = g
        for row in rows[start:start + BATCH]:
            t = t.merge_v({T.id: row[id_i], T.label: row[label_i]})
            for i, (name, cast, card) in props.items():
                if row[i] == "":  # Neptune skips empty values
                    continue
                c = Cardinality.single if card == "single" else Cardinality.set_
                t = t.property(c, name, cast(row[i]))
        t.iterate()
        n += len(rows[start:start + BATCH])
    return n


def load_edges(g, path: Path) -> int:
    header, rows = read(path)
    props = {i: parse_header(c) for i, c in enumerate(header) if not c.startswith("~")}
    idx = {k: header.index(k) for k in ("~id", "~from", "~to", "~label")}
    n = 0
    for start in range(0, len(rows), BATCH):
        t = g
        for row in rows[start:start + BATCH]:
            t = t.merge_e({
                T.id: row[idx["~id"]], T.label: row[idx["~label"]],
                Direction.OUT: row[idx["~from"]], Direction.IN: row[idx["~to"]],
            })
            for i, (name, cast, _) in props.items():
                if row[i] != "":
                    t = t.property(name, cast(row[i]))  # edge properties have no cardinality
        t.iterate()
        n += len(rows[start:start + BATCH])
    return n


def main():
    g, conn = connect()
    try:
        if "--reset" in sys.argv:
            g.V().drop().iterate()
            print("Dropped existing graph.")
        data = DATA
        if "--data" in sys.argv:  # e.g. --data data/banking
            data = Path(sys.argv[sys.argv.index("--data") + 1]).resolve()
        t0 = time.perf_counter()
        nv = load_vertices(g, data / "vertices.csv")
        ne = load_edges(g, data / "edges.csv")
        dt = time.perf_counter() - t0
        print(f"Upserted {nv} vertices and {ne} edges in {dt:.2f}s")
        print("Graph now has", g.V().count().next(), "vertices and", g.E().count().next(), "edges")
        # Re-running is safe: mergeV/mergeE match on ID, and single() replaces rather than appends.
    finally:
        conn.close()


if __name__ == "__main__":
    main()
