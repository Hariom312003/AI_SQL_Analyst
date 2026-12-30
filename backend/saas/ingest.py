"""Streaming CSV ingestion: two passes over the file on disk, constant memory.

Pass 1 infers a type for every column from all of its values. Pass 2 converts
and loads the rows with PostgreSQL COPY. Nothing is loaded into pandas.
"""
from __future__ import annotations

import codecs
import csv
import io
import re
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from charset_normalizer import from_bytes

from backend.saas.db import engine
from backend.saas.tenancy import provision, schema_of
from backend.utils.text import slugify

csv.field_size_limit(1_000_000)

_MISSING = {"", "null", "none", "nan", "n/a", "#n/a"}
_BOOLS = {"true": True, "false": False, "yes": True, "no": False}
_INT = re.compile(r"^[+-]?(0|[1-9]\d{0,17})$")
_NUM = re.compile(r"^[+-]?[₹$€£]?\s?(0|[1-9]\d{0,2}(,\d{2,3})*|[1-9]\d*)?(\.\d+)?([eE][+-]?\d+)?$")
# name -> strptime formats. Day-first is tried before month-first (ambiguity is reported).
_DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d-%b-%Y",
                 "%d %b %Y", "%d.%m.%Y"]
_TIMESTAMP_FORMATS = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M",
                      "%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f"]
_RESERVED = set("""all analyse analyze and any array as asc asymmetric authorization between binary
both case cast check collate column concurrently constraint create cross current_date current_time
current_timestamp current_user default deferrable desc distinct do else end except false fetch for
foreign freeze from full grant group having ilike in initially inner intersect into is isnull join
lateral leading left like limit localtime localtimestamp natural not notnull null offset on only or
order outer overlaps placing primary references returning right select session_user similar some
symmetric table tablesample then to trailing true union unique user using variadic verbose when
where window with""".split())


class IngestError(Exception):
    """The file cannot be loaded. The message is shown to the user."""


def identifier(name: str, fallback: str, limit: int = 40) -> str:
    slug = slugify(str(name))
    if slug == "field":
        slug = fallback
    if slug[0].isdigit():
        slug = f"c_{slug}"
    slug = slug[:limit].rstrip("_")
    return f"{slug}_col" if slug in _RESERVED else slug


def unique_identifiers(headers: list[str]) -> list[str]:
    seen: set[str] = set()
    out = []
    for i, header in enumerate(headers, 1):
        base = name = identifier(header, f"column_{i}")
        n = 1
        while name in seen:
            n += 1
            name = f"{base}_{n}"
        seen.add(name)
        out.append(name)
    return out


def detect_encoding(path: Path) -> str:
    with path.open("rb") as fh:
        head = fh.read(256 * 1024)
    if head.startswith(codecs.BOM_UTF8):
        return "utf-8-sig"
    if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    if b"\x00" in head:
        raise IngestError("This looks like a binary file, not a CSV.")
    try:
        codecs.getincrementaldecoder("utf-8")().decode(head)
        return "utf-8"
    except UnicodeDecodeError:
        match = from_bytes(head[:65536]).best()
        return match.encoding if match else "cp1252"


def detect_delimiter(sample: str) -> str:
    first = sample.splitlines()[0] if sample else ""
    counts = {d: next(csv.reader([first], delimiter=d), []) for d in ",;\t|"}
    best = max(counts, key=lambda d: len(counts[d]))
    return best if len(counts[best]) > 1 else ","


def parse_number(value: str) -> Decimal | None:
    if not _NUM.match(value) or not any(c.isdigit() for c in value):
        return None
    return Decimal(re.sub(r"[₹$€£,\s]", "", value))


def _date_ok(value: str, fmt: str) -> bool:
    try:
        return 1900 <= datetime.strptime(value, fmt).year <= 2200
    except ValueError:
        return False


@dataclass
class Column:
    name: str
    original: str
    missing: int = 0
    present: int = 0
    samples: list[str] = field(default_factory=list)
    can_bool: bool = True
    can_int: bool = True
    numeric: int = 0
    date_formats: list[str] = field(default_factory=lambda: list(_DATE_FORMATS))
    ts_formats: list[str] = field(default_factory=lambda: list(_TIMESTAMP_FORMATS))

    def see(self, value: str) -> None:
        if value.lower() in _MISSING:
            self.missing += 1
            return
        self.present += 1
        if len(self.samples) < 5 and value not in self.samples:
            self.samples.append(value[:80])
        if self.can_bool and value.lower() not in _BOOLS:
            self.can_bool = False
        if self.can_int and not (_INT.match(value) and abs(int(value)) < 2**63):
            self.can_int = False
        if parse_number(value) is not None:
            self.numeric += 1
        if self.date_formats:
            self.date_formats = [f for f in self.date_formats if _date_ok(value, f)]
        if self.ts_formats:
            self.ts_formats = [f for f in self.ts_formats if _date_ok(value, f)]

    @property
    def pg_type(self) -> str:
        if not self.present:
            return "text"
        if self.can_bool:
            return "boolean"
        if self.can_int:
            return "bigint"
        if self.numeric == self.present:
            return "numeric"
        if self.date_formats:
            return "date"
        if self.ts_formats:
            return "timestamp"
        return "text"

    def warnings(self) -> list[str]:
        out = []
        if {"%d/%m/%Y", "%m/%d/%Y"} <= set(self.date_formats) and self.present:
            out.append(f"'{self.original}': day/month order is ambiguous; read as day/month/year.")
        if self.pg_type == "text" and self.present and self.numeric / self.present >= 0.9:
            bad = self.present - self.numeric
            out.append(f"'{self.original}': kept as text because {bad} value(s) are not numbers.")
        return out

    def convert(self, value: str, pg_type: str):
        if value.lower() in _MISSING:
            return None
        if pg_type == "boolean":
            return _BOOLS[value.lower()]
        if pg_type in ("bigint", "numeric"):
            return parse_number(value)
        if pg_type == "date":
            return datetime.strptime(value, self.date_formats[0]).date()
        if pg_type == "timestamp":
            return datetime.strptime(value, self.ts_formats[0])
        return value.replace("\x00", "")


class Reader:
    def __init__(self, path: Path, max_columns: int):
        self.path = path
        self.encoding = detect_encoding(path)
        with path.open(encoding=self.encoding, errors="replace", newline="") as fh:
            sample = fh.read(65536)
        if not sample.strip():
            raise IngestError("The file is empty.")
        self.delimiter = detect_delimiter(sample)
        self.header = next(self._raw(), [])
        if not self.header or len(self.header) > max_columns:
            raise IngestError(f"Expected 1 to {max_columns} columns, found {len(self.header)}.")
        self.malformed = 0
        self.malformed_lines: list[int] = []

    def _raw(self) -> Iterator[list[str]]:
        with self.path.open(encoding=self.encoding, errors="replace", newline="") as fh:
            try:
                yield from csv.reader(fh, delimiter=self.delimiter)
            except csv.Error as exc:
                raise IngestError(f"Malformed CSV: {exc}") from exc

    def rows(self) -> Iterator[list[str]]:
        """Data rows with the right number of fields; others are counted and skipped."""
        self.malformed, self.malformed_lines = 0, []
        rows = self._raw()
        next(rows, None)
        for line, row in enumerate(rows, 2):
            if not row:
                continue
            if len(row) != len(self.header):
                self.malformed += 1
                if len(self.malformed_lines) < 10:
                    self.malformed_lines.append(line)
                continue
            yield [v.strip() for v in row]


class _CopyStream(io.TextIOBase):
    """Feeds COPY from a generator of CSV lines without building the whole text."""

    def __init__(self, lines: Iterator[str]):
        self._lines, self._buffer = lines, ""

    def read(self, size: int | None = -1) -> str:
        size = -1 if size is None else size
        parts, length = [self._buffer], len(self._buffer)
        for line in self._lines:
            parts.append(line)
            length += len(line)
            if 0 <= size <= length:
                break
        data = "".join(parts)
        cut = len(data) if size < 0 else size
        self._buffer = data[cut:]
        return data[:cut]


def _copy_line(values: list) -> str:
    # In COPY's CSV format an unquoted empty field is NULL and "" is empty text.
    return ",".join("" if v is None else '"' + str(v).replace('"', '""') + '"' for v in values) + "\n"


def load(path: Path, org_id: uuid.UUID, table: str, max_rows: int, max_columns: int,
         progress: Callable[[int], None] = lambda pct: None) -> dict:
    """Loads `path` into org_<id>.<table>. Returns row_count, columns and summary."""
    reader = Reader(path, max_columns)
    columns = [Column(name, original[:120]) for name, original
               in zip(unique_identifiers(reader.header), reader.header)]
    total = 0
    for row in reader.rows():
        total += 1
        if total > max_rows:
            raise IngestError(f"The file has more than the limit of {max_rows:,} rows.")
        for column, value in zip(columns, row):
            column.see(value)
        if total % 50_000 == 0:
            progress(min(40, 5 + total // 50_000))
    if not total:
        raise IngestError("The file has a header but no valid data rows.")
    progress(45)

    types = [c.pg_type for c in columns]

    def lines() -> Iterator[str]:
        for n, row in enumerate(reader.rows(), 1):
            yield _copy_line([c.convert(v, t) for c, v, t in zip(columns, row, types)])
            if n % 50_000 == 0:
                progress(45 + int(40 * n / total))

    provision(org_id)
    qualified = f"{schema_of(org_id)}.{table}"
    names = ", ".join(f'"{c.name}"' for c in columns)
    with engine.begin() as conn:
        conn.exec_driver_sql(f"DROP TABLE IF EXISTS {qualified}")
        conn.exec_driver_sql(
            f"CREATE TABLE {qualified} ({', '.join(f'{chr(34)}{c.name}{chr(34)} {t}' for c, t in zip(columns, types))})")
        cursor = conn.connection.cursor()
        cursor.copy_expert(f"COPY {qualified} ({names}) FROM STDIN WITH (FORMAT csv)", _CopyStream(lines()))
        cursor.close()
    progress(88)

    with engine.begin() as conn:
        conn.exec_driver_sql(f"ANALYZE {qualified}")
        duplicates = conn.exec_driver_sql(
            f"SELECT count(*) - count(DISTINCT md5(t::text)) FROM {qualified} t").scalar()
        meta = []
        for column, pg_type in zip(columns, types):
            q = f'"{column.name}"'
            stats = "count(DISTINCT {q})"
            if pg_type in ("bigint", "numeric", "date", "timestamp"):
                stats += ", min({q})::text, max({q})::text"
            if pg_type in ("bigint", "numeric"):
                stats += ", sum({q})::text, avg({q})::float8"
            got = conn.exec_driver_sql(f"SELECT {stats.format(q=q)} FROM {qualified}").one()
            entry = {"name": column.name, "original": column.original, "type": pg_type,
                     "missing": column.missing, "distinct": got[0], "samples": column.samples,
                     "description": ""}
            if len(got) > 1:
                entry.update(min=got[1], max=got[2])
            if len(got) > 3:
                entry.update(sum=got[3], mean=got[4])
            meta.append(entry)

    keys = [c["name"] for c in meta
            if c["distinct"] == total and not c["missing"] and c["type"] in ("bigint", "text")]
    missing_cells = sum(c.missing for c in columns)
    warnings = [w for c in columns for w in c.warnings()]
    if reader.malformed:
        warnings.append(f"{reader.malformed} malformed row(s) skipped (first lines: "
                        f"{', '.join(map(str, reader.malformed_lines))}).")
    cells = (total + reader.malformed) * len(columns)
    bad = missing_cells + (reader.malformed + (duplicates or 0)) * len(columns)
    return {
        "row_count": total,
        "columns": meta,
        "summary": {
            "encoding": reader.encoding, "delimiter": reader.delimiter,
            "duplicate_rows": duplicates, "malformed_rows": reader.malformed,
            "missing_cells": missing_cells, "primary_key_candidates": keys,
            "warnings": warnings, "health_score": max(0, round(100 * (1 - bad / cells))),
        },
    }
