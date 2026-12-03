"""Receipt reader: RapidOCR (pip, ONNX Runtime, CPU) + a rule-based line parser.

Why RapidOCR: the post used Tesseract, but Tesseract is a system program and this PC allows no system
installs. RapidOCR runs the PaddleOCR detection and recognition models through ONNX Runtime from pip.

Pipeline: image -> text boxes (OCR) -> rows (boxes grouped by height after removing the page tilt)
-> line items (description, quantity, unit price, amount), printed subtotal, tax, total and date.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from config import DATA

OCR_CACHE = DATA / "ocr_cache"
MONEY = re.compile(r"(?<![\d/])(-?\$?\s?\d{0,4}[.,]\d{2,4})(-?)(?![\d/])")
QTY = re.compile(r"(\d*\.?\d+)\s*(LB|LBS|EA|AT)\b\.?\s*@?|(\d+)\s*@", re.I)
DATE = re.compile(r"\b(\d{1,2})([/-])(\d{1,2})\2(\d{2,4})\b(?!:)")
SKIP = re.compile(r"SUBTOTAL|SUB TOTAL|\bTOTAL\b|\bTAX\b|CHANGE|\bCASH\b|VISA|DEBIT|CREDIT|BALANCE|TEND|"
                  r"YOUR SAVINGS|EARNED REWARDS|ITEMS SOLD|ITEMS\b|YOU SAVED|PURCHASE|APPROVED|AUTH|"
                  r"TAXABLE|PAYMENT|ACCOUNT|AMOUNT|USD\$|REF ?#|AID|TERMINAL|CARD", re.I)
DISCOUNT = re.compile(r"SAVINGS|COUPON|DISCOUNT|MEMBER", re.I)
VOID = re.compile(r"VOID", re.I)
CODE = re.compile(r"\b\d{8,14}\s*[A-Z]{0,2}\b")
FLAGS = re.compile(r"\s+(?:[TFYRNX*]{1,2}|TX|T F|\*TX)\s*$")


@dataclass
class Box:
    text: str
    score: float
    cx: float
    cy: float
    x0: float
    x1: float
    h: float
    angle: float


@dataclass
class ParsedReceipt:
    items: pd.DataFrame
    subtotal: float | None = None
    tax: float | None = None
    total: float | None = None
    date: str | None = None
    rows: list[str] = field(default_factory=list)


_ENGINE = None


def engine():
    """RapidOCR with at most 4 CPU threads (shared PC)."""
    global _ENGINE
    if _ENGINE is None:
        from rapidocr import RapidOCR
        _ENGINE = RapidOCR(params={"Global.log_level": "error",
                                   "Global.max_side_len": 3000,   # default 2000 would shrink long receipts
                                   "EngineConfig.onnxruntime.intra_op_num_threads": 4,
                                   "EngineConfig.onnxruntime.inter_op_num_threads": 1})
    return _ENGINE


def run_ocr(image, cache_key: str | None = None) -> list[Box]:
    """OCR an image (path or numpy array). Results are cached as JSON when cache_key is given."""
    if cache_key:
        f = OCR_CACHE / f"{cache_key}.json"
        if f.exists():
            return [Box(**b) for b in json.loads(f.read_text(encoding="utf-8"))]
    res = engine()(str(image) if isinstance(image, Path) else image)
    boxes = []
    if res.boxes is not None:
        for quad, txt, sc in zip(res.boxes, res.txts, res.scores):
            q = np.asarray(quad, dtype=float)
            ang = math.degrees(math.atan2(q[1, 1] - q[0, 1], q[1, 0] - q[0, 0]))
            boxes.append(Box(str(txt), float(sc), float(q[:, 0].mean()), float(q[:, 1].mean()),
                             float(q[:, 0].min()), float(q[:, 0].max()),
                             float(np.linalg.norm(q[3] - q[0])), ang))
    if cache_key:
        OCR_CACHE.mkdir(parents=True, exist_ok=True)
        (OCR_CACHE / f"{cache_key}.json").write_text(json.dumps([b.__dict__ for b in boxes]), encoding="utf-8")
    return boxes


def _local_slope(b: Box, wide: list[Box]) -> float:
    """Median slope of wide boxes within three text heights of b (paper curls, so tilt is local)."""
    near = [w.angle for w in wide if abs(w.cy - b.cy) < 3 * max(b.h, w.h)]
    return math.tan(math.radians(float(np.median(near)))) if near else 0.0


def group_rows(boxes: list[Box]) -> list[list[Box]]:
    """Group boxes into printed rows.

    Boxes are taken from left to right. A box joins the row whose text line, extended to the right with
    the local tilt, passes closest to the box centre (within 0.4 box heights) and which does not
    already reach past the box's left edge; otherwise it starts a new row.
    """
    if not boxes:
        return []
    wide = [b for b in boxes if (b.x1 - b.x0) > 3 * b.h]
    rows: list[list[Box]] = []
    for b in sorted(boxes, key=lambda b: b.x0):
        best, best_d = None, None
        for r in rows:
            last = r[-1]
            if last.x1 > b.x0 + 0.3 * b.h:          # overlaps horizontally: a different printed line
                continue
            slope = _local_slope(last, wide)
            y_line = last.cy + slope * (b.cx - last.cx)
            d = abs(b.cy - y_line)
            if d < 0.4 * min(b.h, last.h) and (best_d is None or d < best_d):
                best, best_d = r, d
        if best is None:
            rows.append([b])
        else:
            best.append(b)
    rows.sort(key=lambda r: float(np.mean([b.cy for b in r])))
    return rows


def _money(tok: str) -> float | None:
    m = MONEY.search(tok)
    if not m:
        return None
    v = m.group(1).replace("$", "").replace(" ", "").replace(",", ".")
    try:
        x = float(v)
    except ValueError:
        return None
    return -abs(x) if (m.group(2) == "-" or v.startswith("-")) else x


def _row_amount(row: list[Box], page_w: float) -> tuple[float | None, str]:
    """Right-most money value in the right part of the row, and the remaining text."""
    amount, cut = None, len(row)
    for k in range(len(row) - 1, -1, -1):
        b = row[k]
        if b.cx < 0.45 * page_w:
            break
        toks = b.text.split()
        vals = [_money(t) for t in toks]
        if any(v is not None for v in vals):
            amount = [v for v in vals if v is not None][-1]
            left = " ".join(t for t, v in zip(toks, vals) if v is None and not re.fullmatch(r"[TFYRNX*]{1,2}", t))
            text = " ".join([x.text for x in row[:k]] + ([left] if left else []))
            return amount, text
    return amount, " ".join(x.text for x in row[:cut])


def _clean_desc(text: str) -> str:
    t = CODE.sub(" ", text)
    t = FLAGS.sub("", t)
    t = re.sub(r"\s+", " ", t).strip(" -:")
    return t


def parse(boxes: list[Box]) -> ParsedReceipt:
    """Turn OCR boxes into line items and totals."""
    rows = group_rows(boxes)
    page_w = max((b.x1 for b in boxes), default=1.0)
    items: list[dict] = []
    subtotal = tax = total = None
    date = None
    pending_void = False
    texts = []
    for row in rows:
        full = " ".join(b.text for b in row)
        texts.append(full)
        if date is None:
            m = DATE.search(full)
            if m:
                mo, d, y = int(m.group(1)), int(m.group(3)), int(m.group(4))
                y = y + 2000 if y < 100 else y
                if 1 <= mo <= 12 and 1 <= d <= 31 and 1990 <= y <= 2030:
                    date = f"{y:04d}-{mo:02d}-{d:02d}"
        amount, text = _row_amount(row, page_w)
        up = full.upper()
        if re.search(r"SUB\s?TOTAL", up):
            subtotal = amount if amount is not None else subtotal
            continue
        if re.search(r"\bTAX\b", up) and amount is not None and "TAXABLE" not in up:
            tax = (tax or 0.0) + amount if not re.search(r"TOTAL TAX", up) else amount
            continue
        if re.search(r"\bTOTAL\b", up) and amount is not None and total is None and "ITEMS" not in up:
            total = amount
            continue
        if VOID.search(up):
            pending_void = True
            continue
        qty = QTY.search(up)
        is_qty_row = bool(qty) and ("@" in up or " AT " in f" {up} " or "FOR" in up)
        if amount is None:
            if text.strip() and not SKIP.search(up) and re.search(r"[A-Z]{3}", up):
                items.append({"text": _clean_desc(text), "amount": None, "qty_text": "", "kind": "text_only"})
            continue
        if SKIP.search(up) and not DISCOUNT.search(up):
            continue
        if DISCOUNT.search(up) and amount is not None:
            items.append({"text": _clean_desc(text), "amount": -abs(amount), "qty_text": "", "kind": "discount"})
            continue
        if is_qty_row and items and items[-1]["kind"] == "text_only" and not re.search(r"[A-Z]{4,}", _clean_desc(
                re.sub(r"\b(LB|LBS|EA|AT|FOR)\b", "", up))):
            items[-1].update({"amount": amount, "qty_text": text, "kind": "item"})
            continue
        if pending_void:
            pending_void = False
            continue
        items.append({"text": _clean_desc(text), "amount": amount, "qty_text": "", "kind": "item"})
    out = pd.DataFrame([i for i in items if i["kind"] in ("item", "discount") and i["text"]],
                       columns=["text", "amount", "qty_text", "kind"])
    return ParsedReceipt(out.reset_index(drop=True), subtotal, tax, total, date, texts)


def read_receipt(image, cache_key: str | None = None) -> ParsedReceipt:
    """OCR + parse in one call (used by the pipeline and the Streamlit app)."""
    return parse(run_ocr(image, cache_key))
