from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

from scripts.import_lotto_xlsx import NS, get_first_sheet_target, load_shared_strings

FIRST_FIXED_FOURTH_DRAW = 401
TICKET_PRICE_FROM_DRAW_88 = 1_000


def read_draws(workbook: Path, prizes_path: Path | None = None) -> list[dict]:
    strings = load_shared_strings(workbook)
    with ZipFile(workbook) as archive:
        root = ET.fromstring(archive.read(get_first_sheet_target(workbook)))
    rows = []
    for row in root.find(f"{NS}sheetData"):
        cells = {}
        for cell in row.findall(f"{NS}c"):
            column = re.match(r"[A-Z]+", cell.attrib["r"])[0]
            value = cell.findtext(f"{NS}v")
            if cell.get("t") == "s" and value is not None:
                value = strings[int(value)]
            elif cell.get("t") == "inlineStr":
                value = "".join(item.text or "" for item in cell.iter(f"{NS}t"))
            cells[column] = value
        if cells.get("A"):
            rows.append(cells)

    headers = {name: column for column, name in rows[0].items()}
    mandatory = ["회차", *[f"번호{i}" for i in range(1, 7)], "보너스"]
    if any(name not in headers for name in mandatory):
        raise ValueError("Unsupported workbook headers")
    extra = json.loads(prizes_path.read_text()) if prizes_path else {}
    draws = []
    for row in rows[1:]:
        draw_no, *numbers, bonus = (int(row[headers[name]]) for name in mandatory)
        if len(set(numbers + [bonus])) != 7 or not all(1 <= n <= 45 for n in numbers + [bonus]):
            raise ValueError(f"Invalid main numbers or bonus in draw {draw_no}")
        prizes = {5: 5_000} if draw_no >= 88 else {}
        if draw_no >= FIRST_FIXED_FOURTH_DRAW:
            prizes[4] = 50_000
        for rank in range(1, 6):
            amount = row.get(headers.get(f"{rank}등 당첨금"))
            if amount and int(amount) > 0:
                prizes[rank] = int(amount)
        overrides = extra.get(str(draw_no), {})
        for rank, amount in overrides.items():
            if rank not in {"1", "2", "3", "4", "5"} or type(amount) is not int or amount <= 0:
                raise ValueError(f"Invalid prize for draw {draw_no}, rank {rank}")
            if int(rank) in prizes and prizes[int(rank)] != amount:
                raise ValueError(f"Conflicting prize for draw {draw_no}, rank {rank}")
            prizes[int(rank)] = amount
        draws.append({"drawNo": draw_no, "numbers": sorted(numbers), "bonus": bonus, "prizes": prizes})

    draws.sort(key=lambda draw: draw["drawNo"])
    if [draw["drawNo"] for draw in draws] != list(range(1, len(draws) + 1)):
        raise ValueError("Workbook must contain exactly one row per draw starting at round 1")
    return draws
