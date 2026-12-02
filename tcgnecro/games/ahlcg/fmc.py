"""Import Arkham fan-made content (arkham.build's "FMC" JSON) as custom cards.

arkham.build publishes fan campaigns and player cards as one JSON file per
project:

    {"meta": {"code", "name", ...},
     "data": {"packs": [...], "encounter_sets": [...], "cards": [...]}}

The card fields are ArkhamDB's, which is what data/custom/ahlcg/ takes, with a
few differences this module irons out (`convert`):

- codes are UUIDs; they're replaced by short codes with a prefix you choose
  (`zdm001`), so image files get readable names (`zdm001@zdm.jpg`). Each card
  keeps its original code in `fmc_code`.
- the backs of locations, acts and agendas are separate hidden records
  (`<code>-back`, linked from the front's `back_link`); they're folded into
  the front's `back_name`, `back_text`, `back_flavor` and `back_traits`.
- `slot` is ArkhamDB's `real_slot`.
- `deck_requirements` and `restrictions` may be strings
  ("size:30, card:<code>, random:subtype:basicweakness", "investigator:<code>");
  the deck builder reads ArkhamDB's objects.
- encounter codes carry the pack UUID ("<uuid>-starfall"); they become the
  prefix and the set's slug ("zdm_starfall").
- Strange Eons formatting in text (font, size and colour tags, inline symbol
  images) is cleaned up; symbols become "[Name]".
- packs get `available` (from `date_release`) and a `cycle_position`, which
  groups them on the Collection page.

`import_files` writes the result into data/custom/ahlcg/ (replacing an earlier
import of the same packs, after a backup) and can download each card's
`image_url` / `back_image_url` under tcgnecro's image names. `tcgnecro
import-fmc` is the command line for it; docs/CUSTOM_CARDS.md has the steps.
"""

import json
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from tcgnecro.games.ahlcg import LANDSCAPE_TYPES
from tcgnecro.naming import IMAGE_EXTENSIONS

USER_AGENT = "tcgnecro (+https://github.com/mcwookie/tcg-necropolis)"

# Custom packs start their cycle numbers here, above ArkhamDB's (1-90).
FIRST_CUSTOM_CYCLE = 900

# Fields arkham.build adds that tcgnecro has no use for in cards.json. The
# image URLs are used for downloading, then dropped.
DROPPED_FIELDS = {"image_url", "thumbnail_url", "back_image_url", "back_thumbnail_url",
                  "back_link", "hidden", "slot"}


class FmcError(Exception):
    pass


@dataclass
class Converted:
    packs: list[dict]
    cards: list[dict]
    # (card code, pack code, side "front"/"back", url) for each image.
    images: list[tuple[str, str, str, str]] = field(default_factory=list)
    # Codes of landscape cards (investigators, acts, agendas), whose images
    # are stored sideways like the official scans.
    landscape: set[str] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)


def read_fmc(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError) as e:
        raise FmcError(f"{path}: not readable JSON ({e})") from e
    if not isinstance(data, dict) or not isinstance(data.get("data"), dict) \
            or not isinstance(data["data"].get("cards"), list):
        raise FmcError(f"{path}: not an arkham.build fan-made content file "
                       "(expected {\"meta\": ..., \"data\": {\"cards\": [...]}})")
    return data


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _code_parts(text: str) -> list[str]:
    return [part.strip() for part in text.split(",") if part.strip()]


def parse_deck_requirements(value, codes: dict[str, str]):
    """ArkhamDB's object form of `deck_requirements`, from either form."""
    if isinstance(value, dict):
        out = dict(value)
        if isinstance(out.get("card"), dict):
            out["card"] = {codes.get(k, k): {codes.get(a, a): codes.get(b, b) for a, b in alts.items()}
                           if isinstance(alts, dict) else alts
                           for k, alts in out["card"].items()}
        return out
    if not isinstance(value, str):
        return value
    out: dict = {}
    for part in _code_parts(value):
        key, _, rest = part.partition(":")
        key, rest = key.strip(), rest.strip()
        if key == "size" and rest.isdigit():
            out["size"] = int(rest)
        elif key == "card":
            # "card:a" or alternatives "card:a:b" (either one fulfils it).
            alts = [codes.get(c.strip(), c.strip()) for c in rest.split(":") if c.strip()]
            if alts:
                out.setdefault("card", {})[alts[0]] = {c: c for c in alts}
        elif key == "random":
            target, _, wanted = rest.partition(":")
            out.setdefault("random", []).append({"target": target.strip(), "value": wanted.strip()})
    return out


def parse_restrictions(value, codes: dict[str, str]):
    """ArkhamDB's object form of `restrictions`: {"investigator": {code: code}},
    {"trait": [...]}, {"faction": [...]}."""
    if isinstance(value, dict):
        out = dict(value)
        if isinstance(out.get("investigator"), dict):
            out["investigator"] = {codes.get(k, k): codes.get(v, v) for k, v in out["investigator"].items()}
        return out
    if not isinstance(value, str):
        return value
    out: dict = {}
    for part in _code_parts(value):
        key, _, rest = part.partition(":")
        key, rest = key.strip(), rest.strip()
        if key == "investigator":
            for c in rest.split(":"):
                if c.strip():
                    code = codes.get(c.strip(), c.strip())
                    out.setdefault("investigator", {})[code] = code
        elif key in ("trait", "faction") and rest:
            out.setdefault(key, []).append(rest)
    return out


# Strange Eons formatting that arkham.build passes through in card text:
# font families, sizes and colours, and inline symbol images. ArkhamDB's own
# markup (<b>, <i>, [action], [[Trait]]) is kept.
_STYLE_TAG = re.compile(r"</?(?:family|size|colou?r|font)\b[^>]*>", re.IGNORECASE)
_IMG_TAG = re.compile(r"<img\b[^>]*?src\s*=\s*[\"']?([^\"'\s>]+)[^>]*>", re.IGNORECASE)
TEXT_FIELDS = ("text", "back_text", "flavor", "back_flavor", "traits", "back_traits")
# Names are matched by decklists, so they lose every tag, <b> included.
NAME_FIELDS = ("name", "back_name", "subname")
_ANY_TAG = re.compile(r"<[^>]*>")


def _symbol(match: re.Match) -> str:
    """An inline image as a [Name] token; encounter-set icons are dropped."""
    name = urllib.parse.unquote(Path(urllib.parse.urlparse(match.group(1)).path).stem)
    name = name.rsplit(":", 1)[-1].rsplit("/", 1)[-1]
    if not name or "icon" in name.lower():
        return ""
    return f"[{name}]"


def clean_text(value):
    if not isinstance(value, str):
        return value
    return _IMG_TAG.sub(_symbol, _STYLE_TAG.sub("", value))


def _pack_codes(packs: list[dict], meta_code: str | None, prefix: str) -> dict[str, str]:
    """original pack code -> new code. The file's own pack (meta.code) gets the
    bare prefix; any other packs get the prefix plus their name."""
    out = {}
    for pack in packs:
        if len(packs) == 1 or pack["code"] == meta_code:
            out[pack["code"]] = prefix
    for pack in packs:
        if pack["code"] not in out:
            code = f"{prefix}_{_slug(pack.get('name') or '')}" or f"{prefix}_{len(out)}"
            while code in out.values():
                code += "_"
            out[pack["code"]] = code
    return out


def convert(fmc: dict, prefix: str, cycle_position: int = FIRST_CUSTOM_CYCLE,
            previous: dict[str, str] | None = None) -> Converted:
    """Packs and cards in data/custom/ahlcg/'s format, from one FMC file.
    previous maps original codes to the short codes an earlier import gave
    them (`fmc_code` -> `code` in cards.json); those are kept, so decks and
    image names survive the authors renumbering cards."""
    if not re.fullmatch(r"[a-z][a-z0-9_]*", prefix or ""):
        raise FmcError(f"prefix {prefix!r}: use lowercase letters, digits and _, starting with a letter")
    meta = fmc.get("meta") or {}
    data = fmc["data"]
    raw_packs = [p for p in data.get("packs") or [] if isinstance(p, dict) and p.get("code")]
    raw_cards = [c for c in data["cards"] if isinstance(c, dict) and c.get("code")]
    warnings: list[str] = []
    if not raw_packs:
        # Some files only name their pack in meta.
        if meta.get("code") and meta.get("name"):
            raw_packs = [{"code": meta["code"], "name": meta["name"]}]
        else:
            raise FmcError("the file has no packs")

    pack_code = _pack_codes(raw_packs, meta.get("code"), prefix)
    pack_order = {p["code"]: i for i, p in enumerate(raw_packs)}

    by_code = {c["code"]: c for c in raw_cards}
    back_codes = {c["back_link"] for c in raw_cards if c.get("back_link") in by_code}
    fronts = [c for c in raw_cards if c["code"] not in back_codes]
    hidden = [c for c in fronts if c.get("hidden")]
    for c in hidden:
        warnings.append(f"{c.get('name') or c['code']}: hidden record that no card links to as its back; left out")
    fronts = [c for c in fronts if not c.get("hidden")]
    unknown = [c for c in fronts if c.get("pack_code") not in pack_code]
    for c in unknown:
        warnings.append(f"{c.get('name') or c['code']}: pack {c.get('pack_code')!r} isn't in the file; left out")
    fronts = [c for c in fronts if c.get("pack_code") in pack_code]

    # Short codes: prefix + pack number (only with several packs) + position,
    # so they stay the same when the file is imported again.
    fronts.sort(key=lambda c: (pack_order[c["pack_code"]], c.get("position") or 0))
    codes: dict[str, str] = {}
    previous = previous or {}
    taken: set[str] = set()
    for c in fronts:
        if previous.get(c["code"]) and previous[c["code"]] not in taken:
            codes[c["code"]] = previous[c["code"]]
            taken.add(codes[c["code"]])
    for c in fronts:
        if c["code"] in codes:
            continue
        pack_part = str(pack_order[c["pack_code"]] + 1) if len(raw_packs) > 1 else ""
        base = f"{prefix}{pack_part}{int(c.get('position') or 0):03d}"
        code, n = base, 0
        while code in taken:
            n += 1
            code = base + "abcdefghijklmnopqrstuvwxyz"[n % 26] * (n // 26 + 1)
        taken.add(code)
        codes[c["code"]] = code

    cards, images, landscape = [], [], set()
    for c in fronts:
        card = {k: v for k, v in c.items() if k not in DROPPED_FIELDS}
        card["fmc_code"] = c["code"]
        card["code"] = codes[c["code"]]
        card["pack_code"] = pack_code[c["pack_code"]]
        if c.get("slot") and not c.get("real_slot"):
            card["real_slot"] = c["slot"]
        if "deck_requirements" in c:
            card["deck_requirements"] = parse_deck_requirements(c["deck_requirements"], codes)
        if "restrictions" in c:
            card["restrictions"] = parse_restrictions(c["restrictions"], codes)
        for key in ("duplicate_of_code", "alternate_of_code"):
            if c.get(key) in codes:
                card[key] = codes[c[key]]
        encounter = c.get("encounter_code")
        if isinstance(encounter, str):
            for original in pack_code:
                if encounter.startswith(original + "-"):
                    # Prefixed, so it can't collide with an official set or another import's.
                    card["encounter_code"] = f"{prefix}_{encounter[len(original) + 1:]}"
                    break

        back = by_code.get(c.get("back_link"))
        back_url = c.get("back_image_url")
        if back:
            card["double_sided"] = True
            if back.get("name") and back["name"] != c.get("name") and not c.get("back_name"):
                card["back_name"] = back["name"]
            if back.get("text") and not c.get("back_text"):
                card["back_text"] = back["text"]
            if back.get("traits") and back["traits"] != c.get("traits") and not c.get("back_traits"):
                card["back_traits"] = back["traits"]
            if back.get("flavor") and not c.get("back_flavor"):
                card["back_flavor"] = back["flavor"]
            back_url = back_url or back.get("image_url")
        for key in TEXT_FIELDS:
            if key in card:
                card[key] = clean_text(card[key])
        for key in NAME_FIELDS:
            if isinstance(card.get(key), str):
                card[key] = _ANY_TAG.sub("", clean_text(card[key])).strip()
        if card.get("back_name") == card.get("name"):
            del card["back_name"]
        if c.get("image_url"):
            images.append((card["code"], card["pack_code"], "front", c["image_url"]))
        if back_url:
            images.append((card["code"], card["pack_code"], "back", back_url))
        if card.get("type_code") in LANDSCAPE_TYPES:
            landscape.add(card["code"])
        cards.append(card)

    packs = []
    for i, p in enumerate(raw_packs):
        pack = {"code": pack_code[p["code"]], "name": p.get("name") or meta.get("name") or p["code"],
                "available": p.get("date_release") or p.get("available"),
                "cycle_position": cycle_position, "position": i + 1, "fmc_code": p["code"]}
        packs.append(pack)
    return Converted(packs, cards, images, landscape=landscape, warnings=warnings)


# ----- writing data/custom/ahlcg/ ------------------------------------------------

def _read_existing(path: Path) -> list[dict]:
    if not path.exists():
        return []
    data = json.loads(path.read_text())
    if not isinstance(data, list):
        raise FmcError(f"{path}: should be a JSON list; fix or move it before importing")
    return data


def previous_codes(cards: list[dict]) -> dict[str, str]:
    """original code -> short code, from an earlier import's cards."""
    return {c["fmc_code"]: c["code"] for c in cards if c.get("fmc_code") and c.get("code")}


def next_cycle(existing_packs: list[dict], new_codes: set[str]) -> int:
    """The cycle an import goes in: the one its packs had before (importing
    again), otherwise the next one after the custom packs already there."""
    for p in existing_packs:
        if p.get("code") in new_codes and isinstance(p.get("cycle_position"), int):
            return p["cycle_position"]
    used = [p["cycle_position"] for p in existing_packs
            if isinstance(p.get("cycle_position"), int) and p["cycle_position"] >= FIRST_CUSTOM_CYCLE]
    return max(used) + 1 if used else FIRST_CUSTOM_CYCLE


def write_custom(folder: Path, converted: Converted) -> dict:
    """Put the converted packs and cards into folder's packs.json/cards.json.
    Packs (and their cards) from an earlier import of the same packs are
    replaced; everything else is kept. Existing files are backed up first.
    Returns {"replaced_cards", "kept_cards", "backups"}."""
    folder.mkdir(parents=True, exist_ok=True)
    packs_file, cards_file = folder / "packs.json", folder / "cards.json"
    old_packs, old_cards = _read_existing(packs_file), _read_existing(cards_file)
    new_pack_codes = {p["code"] for p in converted.packs}
    new_card_codes = {c["code"] for c in converted.cards}

    kept_packs = [p for p in old_packs if p.get("code") not in new_pack_codes]
    kept_cards = [c for c in old_cards
                  if c.get("pack_code") not in new_pack_codes and c.get("code") not in new_card_codes]
    replaced = len(old_cards) - len(kept_cards)
    # Sharing a cycle with packs already there (two files of one campaign):
    # number the new packs after them.
    for pack in converted.packs:
        before = [p.get("position") or 0 for p in kept_packs
                  if p.get("cycle_position") == pack["cycle_position"] and isinstance(p.get("position"), int)]
        if before:
            pack["position"] += max(before)

    stamp = time.strftime("%Y%m%d-%H%M%S")
    backups = []
    for path in (packs_file, cards_file):
        if path.exists():
            backup = path.with_name(f"{path.name}.{stamp}.bak")
            shutil.copy2(path, backup)
            backups.append(backup)
    packs_file.write_text(json.dumps(kept_packs + converted.packs, indent=1, ensure_ascii=False) + "\n")
    cards_file.write_text(json.dumps(kept_cards + converted.cards, indent=1, ensure_ascii=False) + "\n")
    return {"replaced_cards": replaced, "kept_cards": len(kept_cards), "backups": backups}


# ----- images ----------------------------------------------------------------------

def image_filename(code: str, pack: str, side: str, url: str) -> str:
    ext = Path(urllib.parse.urlparse(url).path).suffix.lower()
    if ext not in IMAGE_EXTENSIONS:
        ext = ".jpg"
    return f"{code}@{pack}{'~back' if side == 'back' else ''}{ext}"


def _fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def store_sideways(content: bytes, suffix: str) -> bytes:
    """A landscape image turned 90° clockwise into portrait, the way the
    collections store investigators, acts and agendas (display_rotation turns
    them back on screen). Portrait images, and anything Pillow can't read,
    are left as they are."""
    from io import BytesIO

    from PIL import Image

    try:
        image = Image.open(BytesIO(content))
        if image.width <= image.height:
            return content
        rotated = image.transpose(Image.Transpose.ROTATE_270)   # PIL turns counter-clockwise
        out = BytesIO()
        if suffix == ".png":
            rotated.save(out, "PNG")
        else:
            rotated.convert("RGB").save(out, "JPEG", quality=95)
        return out.getvalue()
    except Exception:
        return content


def fetch_with_retries(url: str, fetch=_fetch, attempts: int = 4, sleep=time.sleep) -> bytes:
    """fetch(url), tried again with a growing pause (1, 2, 4 s) on network
    errors. A 4xx answer (missing image) isn't retried."""
    for attempt in range(attempts):
        try:
            return fetch(url)
        except urllib.error.HTTPError as e:
            if 400 <= e.code < 500 or attempt == attempts - 1:
                raise
        except Exception:
            if attempt == attempts - 1:
                raise
        sleep(2 ** attempt)
    raise AssertionError("unreachable")


def download_images(converted: Converted, folder: Path, overwrite: bool = False,
                    fetch=_fetch, progress=None, workers: int = 6, sleep=time.sleep) -> dict:
    """Save each card's images as {code}@{pack}[~back].ext in folder, several
    at a time. Existing files are left alone unless overwrite. Returns
    {"saved", "skipped", "failed": [(name, error)]}."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    folder.mkdir(parents=True, exist_ok=True)
    total = len(converted.images)
    todo, skipped = [], 0
    for code, pack, side, url in converted.images:
        target = folder / image_filename(code, pack, side, url)
        if target.exists() and not overwrite:
            skipped += 1
        else:
            todo.append((code, target, url))

    def save(code: str, target: Path, url: str) -> None:
        content = fetch_with_retries(url, fetch, sleep=sleep)
        if code in converted.landscape:
            content = store_sideways(content, target.suffix)
        partial = target.with_name(target.name + ".part")
        partial.write_bytes(content)
        partial.replace(target)

    saved, failed, done = 0, [], skipped
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(save, *job): job[1].name for job in todo}
        for future in as_completed(futures):
            done += 1
            try:
                future.result()
                saved += 1
            except Exception as e:  # network, 404
                failed.append((futures[future], str(e)))
            if progress:
                progress(done, total, futures[future])
    if progress and not todo and total:
        progress(total, total, "")
    failed.sort()
    return {"saved": saved, "skipped": skipped, "failed": failed}
