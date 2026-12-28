"""Read airport-specific grouping without interpreting stand numbering."""

import csv
from pathlib import Path


def load_aprons(path: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        if next(rows, None) != ["stand_ref", "apron_group"]:
            raise ValueError("expected stand_ref,apron_group")
        for row in rows:
            if len(row) != 2 or any(not v or v.strip() != v for v in row) or row[0] in result:
                raise ValueError(f"invalid or duplicate mapping at {path}:{rows.line_num}")
            result[row[0]] = row[1]
    if not result:
        raise ValueError("empty stand mapping")
    return result


ZBAA_MAPPING = (
    Path(__file__).resolve().parents[3] / "data/airports/ZBAA/aip_2026_12/stand_apron.csv"
)
