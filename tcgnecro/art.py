"""Card art crops: a small picture of just a card's illustration, shown next
to its name in deck lists.

Each game's cards share a template per card type, so the art sits in the same
place on every asset, every event, and so on. A game's deckbuilder.toml gives
that place as a box per type ([art] in config.ArtConfig); this module cuts the
box out of the scan and caches the result in data/thumbs/.

A box is [x, y, width, height] as fractions of the card as you see it: upright
(after the game's display rotation) and without bleed. Fractions work at any
scan resolution. The crop is scaled to cover ART_SIZE, trimming whichever
sides overflow, so every thumbnail has the same shape.
"""

import hashlib
from pathlib import Path

from PIL import Image

from tcgnecro import db, naming
# A .bleed scan has this much extra card around the cut line (as in pdf.py).
from tcgnecro.pdf import BLEED_H, BLEED_W, CUT_H, CUT_W

# Pixel size of a crop (3:2). Pages show it at half size, so it stays sharp
# on high-density screens.
ART_SIZE = (120, 80)

Box = tuple[float, float, float, float]

ROTATE = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}


def valid_box(box) -> Box | None:
    """`box` as a tuple, if it's four fractions that stay inside the card."""
    try:
        x, y, w, h = (float(v) for v in box)
    except (TypeError, ValueError):
        return None
    if min(x, y) < 0 or w <= 0 or h <= 0 or x + w > 1.0001 or y + h > 1.0001:
        return None
    return (x, y, w, h)


def box_param(box: Box) -> str:
    return ",".join(f"{v:.3f}".rstrip("0").rstrip(".") or "0" for v in box)


def parse_box(text: str) -> Box | None:
    return valid_box(text.split(",")) if text else None


def art_url(path: str, rotate: int, box: Box) -> str:
    """URL of the art crop for a collection image (web.py's /art route)."""
    url = "/art/" + db.collection_relative(path) + "?b=" + box_param(box)
    return url + (f"&r={rotate}" if rotate else "")


def upright(src: Path, rotate: int) -> Image.Image:
    """The scan turned `rotate` degrees clockwise and with any bleed trimmed:
    the card as a player sees it. A scan that's already landscape isn't
    turned a quarter (see web._open)."""
    img = Image.open(src)
    parsed = naming.parse_filename(src.name)
    if parsed and parsed.has_bleed:
        w, h = img.size
        cx = round(w * (BLEED_W - CUT_W) / 2 / BLEED_W)
        cy = round(h * (BLEED_H - CUT_H) / 2 / BLEED_H)
        img = img.crop((cx, cy, w - cx, h - cy))
    if rotate in (90, 270) and img.width > img.height:
        return img
    return img.transpose(ROTATE[rotate]) if rotate in ROTATE else img


def crop(src: Path, rotate: int, box: Box, size: tuple[int, int] = ART_SIZE) -> Image.Image:
    """The box cut out of the upright card, scaled to cover `size`."""
    card = upright(src, rotate)
    W, H = card.size
    x, y, w, h = box
    left, top = round(x * W), round(y * H)
    right, bottom = round((x + w) * W), round((y + h) * H)
    # Trim the box to the output's shape around its centre.
    bw, bh = right - left, bottom - top
    want = size[0] / size[1]
    if bw / bh > want:
        cut = round((bw - bh * want) / 2)
        left, right = left + cut, right - cut
    else:
        cut = round((bh - bw / want) / 2)
        top, bottom = top + cut, bottom - cut
    piece = card.crop((left, top, right, bottom)).convert("RGB")
    return piece.resize(size, Image.LANCZOS)


def cached(src: Path, rotate: int, box: Box) -> Path:
    """The crop's file in data/thumbs/art/, made on first use. Keyed by the
    scan's path and modification time, the rotation and the box, so a new scan
    or a re-tuned box makes a new file."""
    key = f"art:{src}:{src.stat().st_mtime}:{rotate}:{box_param(box)}:{ART_SIZE}"
    path = db.data_dir() / "thumbs" / "art" / (hashlib.sha1(key.encode()).hexdigest() + ".webp")
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        crop(src, rotate, box).save(tmp, "WEBP", quality=82)
        tmp.replace(path)
    return path


# ----- tuning boxes: a contact sheet (`tcgnecro art-sheet`) ----------------------

def contact_sheet(game_id: str, per: int = 4, keys: list[str] | None = None,
                  overrides: dict[str, Box] | None = None, seed: int = 1) -> Image.Image:
    """Sample cards for each kind of card the game has art boxes for: each
    card upright with its box outlined, and the crop beside it. `overrides`
    tries other boxes (kind -> box) without editing the game's TOML. Kinds
    with landscape cards are listed separately as "<kind> (landscape)"."""
    import random
    from PIL import ImageDraw

    from tcgnecro.deckbuilder import registry

    plugin = registry.plugin(game_id)
    conn = db.connect()
    try:
        pool = registry.pool(conn, game_id)
    finally:
        conn.close()
    overrides = overrides or {}
    groups: dict[str, list] = {}
    for card in pool.cards.values():
        if card.id in pool.images:
            key = plugin.art_key(card) + (" (landscape)" if card.landscape else "")
            groups.setdefault(key, []).append(card)
    rng = random.Random(seed)
    rows = []
    for key in sorted(groups):
        if keys and key.split(" (")[0] not in keys:
            continue
        cards = rng.sample(groups[key], min(per, len(groups[key])))
        box = overrides.get(key) or overrides.get(key.split(" (")[0])
        rows.append((key, [(c, box or plugin.art_box(c)) for c in cards]))

    card_h, gap, label_h = 300, 16, 26
    tiles = []
    for key, cards in rows:
        row = []
        for card, box in cards:
            img = upright(Path(pool.images[card.id]), card.rotate).convert("RGB")
            img.thumbnail((card_h * 2, card_h))
            if box:
                d = ImageDraw.Draw(img)
                x, y, w, h = box
                W, H = img.size
                d.rectangle((x * W, y * H, (x + w) * W, (y + h) * H), outline=(255, 0, 60), width=3)
                piece = crop(Path(pool.images[card.id]), card.rotate, box)
            else:
                piece = None
            row.append((card, box, img, piece))
        tiles.append((key, row))
    width = max((sum(t[2].width + ART_SIZE[0] + gap * 2 for t in row) for _, row in tiles), default=400) + gap
    height = sum(card_h + label_h * 2 + gap for _ in tiles) + gap or 100
    sheet = Image.new("RGB", (width, height), "white")
    d = ImageDraw.Draw(sheet)
    y = gap
    for key, row in tiles:
        boxes = {box_param(b) for _, b, _, _ in row if b}
        d.text((gap, y), f"{key}: box {', '.join(sorted(boxes)) or 'none'}", fill="black")
        x, y0 = gap, y + label_h
        for card, box, img, piece in row:
            sheet.paste(img, (x, y0))
            if piece:
                sheet.paste(piece, (x + img.width + gap // 2, y0))
            d.text((x, y0 + card_h + 4), f"{card.id} {card.name}"[:40], fill="black")
            x += img.width + ART_SIZE[0] + gap * 2
        y += card_h + label_h * 2 + gap
    return sheet
