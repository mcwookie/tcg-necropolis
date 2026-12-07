"""Card art crops (tcgnecro/art.py): boxes per card type, the /art route, and
the art shown beside card names."""

from pathlib import Path

from PIL import Image

from tcgnecro import art, collections, db
from tcgnecro.deckbuilder.config import ArtConfig
from tcgnecro.deckbuilder.model import DeckCard

from tests.test_deckbuilder import AH, client  # noqa: F401  (client is a fixture)


def quadrants(path: Path, size=(400, 600)):
    """A card whose top half is red and bottom half blue."""
    img = Image.new("RGB", size, (0, 0, 255))
    img.paste((255, 0, 0), (0, 0, size[0], size[1] // 2))
    img.save(path)
    return path


def test_crop_takes_the_box_and_has_the_thumbnail_shape(tmp_path):
    src = quadrants(tmp_path / "01016@core.png")
    top = art.crop(src, 0, (0.1, 0.05, 0.8, 0.4))
    assert top.size == art.ART_SIZE
    assert top.getpixel((60, 40)) == (255, 0, 0)
    bottom = art.crop(src, 0, (0.1, 0.55, 0.8, 0.4))
    assert bottom.getpixel((60, 40)) == (0, 0, 255)


def test_crop_turns_the_card_upright_and_trims_bleed(tmp_path):
    # Stored sideways: the card's top (red) is on the right; 270° clockwise brings it up.
    src = tmp_path / "01001@core.png"
    Image.new("RGB", (400, 600), (0, 0, 255)).save(src)
    portrait = Image.open(src)
    portrait.paste((255, 0, 0), (200, 0, 400, 600))   # right half red
    portrait.save(src)
    upright = art.upright(src, 270)
    assert upright.size == (600, 400) and upright.getpixel((300, 50)) == (255, 0, 0)

    # A .bleed scan: a green border the size of the bleed is cut off first.
    bleed = tmp_path / "01016@core.bleed.png"
    w, h = 816, 1110
    img = Image.new("RGB", (w, h), (0, 255, 0))
    img.paste((255, 0, 0), (36, 36, w - 36, h - 36))
    img.save(bleed)
    trimmed = art.upright(bleed, 0)
    assert trimmed.size == (744, 1038) and trimmed.getpixel((0, 0)) == (255, 0, 0)


def test_boxes_are_checked():
    assert art.parse_box("0.1,0.2,0.5,0.3") == (0.1, 0.2, 0.5, 0.3)
    for bad in ("", "1,2,3", "0.5,0.5,0.6,0.1", "-0.1,0,0.5,0.5", "a,b,c,d", "0,0,0,0.5"):
        assert art.parse_box(bad) is None, bad
    assert art.box_param((0.1, 0.25, 0.8, 0.333)) == "0.1,0.25,0.8,0.333"


def card(kind="asset", rotate=0, **raw):
    return DeckCard("x1", "X", "X", {"kind": kind}, {"type_code": kind, **raw}, rotate=rotate)


def test_art_box_order(monkeypatch):
    cfg = ArtConfig(field="type_code", default=[0, 0, 1, 0.5], boxes={"asset": [0.1, 0.1, 0.8, 0.3]},
                    landscape={"investigator": [0, 0.2, 0.5, 0.6]}, cards={"x1": [0.2, 0.2, 0.6, 0.3]})
    monkeypatch.setattr(AH.config, "art", cfg)
    assert AH.art_box(card()) == (0.2, 0.2, 0.6, 0.3)                       # [art.cards]
    assert AH.art_box(card(art_box=[0, 0, 0.5, 0.5])) == (0, 0, 0.5, 0.5)  # the card's own (custom cards)
    cfg.cards.clear()
    assert AH.art_box(card()) == (0.1, 0.1, 0.8, 0.3)                       # by type (raw type_code)
    assert AH.art_box(card("investigator", rotate=270)) == (0, 0.2, 0.5, 0.6)
    assert AH.art_box(card("event")) == (0, 0, 1, 0.5)                      # default
    cfg.default = None
    assert AH.art_box(card("event")) is None
    monkeypatch.setattr(AH.config, "art", None)
    assert AH.art_box(card()) is None                                         # games without [art]


def test_art_route_and_rows(client):  # noqa: F811
    folder = db.collections_dir() / "ahlcg" / "scans"
    folder.mkdir(parents=True)
    quadrants(folder / "01016@core.png")
    collections.reindex(db.connect(), warn=lambda _: None)

    r = client.post("/decks", data={"game": "ahlcg", "identity": "01001"}, follow_redirects=False)
    deck_id = r.headers["location"].split("/")[2]
    client.post(f"/decks/{deck_id}/slots/01016?delta=1")
    page = client.get(f"/decks/{deck_id}").text
    url = page.split('class="art" src="')[1].split('"')[0].replace("&amp;", "&")
    assert url.startswith("/art/ahlcg/scans/01016@core.png?b=")
    r = client.get(url)
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
    assert list((db.data_dir() / "thumbs" / "art").glob("*.webp"))          # cached
    assert client.get("/art/ahlcg/scans/01016@core.png?b=0,0,2,2").status_code == 400
    assert client.get("/art/../index.db?b=0,0,1,1").status_code == 404
    # Cards without a scan get no art.
    assert page.count('class="art"') == 1
