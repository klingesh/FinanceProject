"""Make the publishable receipt images: upright, cropped, personal data blurred, resized.

Input : source_data/receipts/original/Rxx_original.jpg (untouched downloads, kept on this PC only)
        data/receipt_edits.csv (rotation, crop box, blur boxes as fractions of the rotated image)
Output: source_data/receipts/redacted/Rxx.jpg  (published; these are the files the OCR reads)
        source_data/receipts/attribution.csv   (source, author, licence, changes made)
"""
from __future__ import annotations

import pandas as pd
from PIL import Image, ImageFilter, ImageStat

from config import DATA, MAX_IMAGE_SIDE, RECEIPTS_ORIG, RECEIPTS_PUB, SOURCE


def _box(frac: str, w: int, h: int) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = (float(v) for v in frac.split(","))
    return int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h)


def redact_one(src: Image.Image, rotate_cw: int, crop: str, blur_boxes: str) -> Image.Image:
    """Rotate (raw pixel order, EXIF ignored), blur each box strongly, then crop and resize."""
    im = src.convert("RGB")
    if rotate_cw:
        im = im.rotate(-rotate_cw, expand=True)
    w, h = im.size
    for frac in [b for b in str(blur_boxes or "").split(";") if b.strip() and b != "nan"]:
        box = _box(frac, w, h)
        region = im.crop(box)
        # Paper colour = median of the region; fill, then soften so it reads as a smudge. Nothing survives.
        med = tuple(int(v) for v in ImageStat.Stat(region).median)
        fill = Image.new("RGB", region.size, med)
        blend = Image.blend(region.filter(ImageFilter.GaussianBlur(radius=max(8, region.height // 2))), fill, 0.85)
        im.paste(blend, box)
    im = im.crop(_box(crop, w, h))
    if max(im.size) > MAX_IMAGE_SIDE:
        im.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE), Image.LANCZOS)
    return im


def main() -> pd.DataFrame:
    edits = pd.read_csv(DATA / "receipt_edits.csv", dtype=str)
    meta = pd.read_csv(DATA / "receipts_meta.csv", dtype=str)
    rows = []
    for _, e in edits.iterrows():
        m = meta.loc[meta["receipt_id"] == e["receipt_id"]].iloc[0]
        out = RECEIPTS_PUB / f"{e['receipt_id']}.jpg"
        im = redact_one(Image.open(RECEIPTS_ORIG / m["original_file"]), int(e["rotate_cw"]), e["crop"],
                        e["blur_boxes"])
        im.save(out, quality=88, optimize=True)
        n_blur = len([b for b in str(e["blur_boxes"]).split(";") if b.strip() and b != "nan"])
        changes = (f"rotated {e['rotate_cw']} degrees, cropped, {n_blur} area(s) blurred ({e['why']}), "
                   f"resized to at most {MAX_IMAGE_SIDE} px")
        rows.append({"file": f"redacted/{out.name}", "receipt_id": e["receipt_id"], "store": m["store"],
                     "date": m["date"], "source": m["source"], "title": m["title"], "page_url": m["page_url"],
                     "image_url": m["image_url"], "author": m["author"], "licence": m["licence"],
                     "licence_url": m["licence_url"], "changes_made": changes, "width_px": im.width,
                     "height_px": im.height})
    att = pd.DataFrame(rows)
    att.to_csv(SOURCE / "receipts" / "attribution.csv", index=False, encoding="utf-8")
    print(f"prepared {len(att)} receipt images -> {RECEIPTS_PUB}")
    return att


if __name__ == "__main__":
    main()
