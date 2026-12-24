"""Command line: `tcgnecro --help`."""

import argparse
import sys
import urllib.error
from pathlib import Path

from tcgnecro import collections, db, users
from tcgnecro.decklist import pack_requests, parse_decklist, resolve
from tcgnecro.games import GAME_MODULES, load_catalog
from tcgnecro.pdf import CUT_LINES, LAYOUTS, PAGE_SIZES, PdfOptions, generate_pdf


def cmd_catalog(args):
    conn = db.connect()
    for game_id in args.games or GAME_MODULES:
        try:
            catalog = load_catalog(game_id, refresh=args.refresh,
                                   warn=lambda m: print(f"  warning: {m}", file=sys.stderr))
        except (urllib.error.URLError, TimeoutError) as e:
            print(f"{game_id}: couldn't download card data ({e}); keeping what was loaded before",
                  file=sys.stderr)
            continue
        db.store_catalog(conn, catalog)
        custom = f" (including {catalog.custom_cards} custom)" if catalog.custom_cards else ""
        print(f"{catalog.name}: {len(catalog.packs)} packs, {len(catalog.cards)} cards{custom}")


def cmd_import(args):
    conn = db.connect()
    target = collections.import_archive(Path(args.archive), args.name, game=args.game)
    print(f"Extracted to {target}")
    _reindex(conn)


def cmd_import_fmc(args):
    from tcgnecro.games.ahlcg import fmc
    from tcgnecro.games.custom import custom_dir

    try:
        data = fmc.read_fmc(Path(args.file))
        folder = custom_dir("ahlcg")
        existing_packs = fmc._read_existing(folder / "packs.json")
        previous = fmc.previous_codes(fmc._read_existing(folder / "cards.json"))
        if args.cycle is None:
            # Pack codes don't depend on the cycle, so a first pass finds them.
            codes = {p["code"] for p in fmc.convert(data, args.prefix).packs}
            args.cycle = fmc.next_cycle(existing_packs, codes)
        converted = fmc.convert(data, args.prefix, args.cycle, previous)
    except fmc.FmcError as e:
        sys.exit(f"error: {e}")
    name = (data.get("meta") or {}).get("name") or args.file
    for message in converted.warnings:
        print(f"  warning: {message}", file=sys.stderr)
    print(f"{name}: {len(converted.cards)} cards in {len(converted.packs)} pack(s) "
          f"({', '.join(p['code'] + ' ' + p['name'] for p in converted.packs)}), cycle {args.cycle}")
    if args.dry_run:
        for card in converted.cards:
            print(f"  {card['code']:10} {card.get('type_code', ''):12} {card['name']}  ({card['fmc_code']})")
        print("Dry run: nothing written.")
        return

    result = fmc.write_custom(folder, converted)
    for backup in result["backups"]:
        print(f"  backed up {backup.name}")
    print(f"Wrote {folder}: {len(converted.cards)} cards ({result['replaced_cards']} replaced from an earlier "
          f"import, {result['kept_cards']} other custom cards kept)")

    if args.images:
        target = db.collections_dir() / "ahlcg" / args.images

        tty = sys.stdout.isatty()

        def progress(done, total, filename):
            if tty:
                print(f"\r  images {done}/{total}", end="\n" if done == total else "", flush=True)
            elif done % 50 == 0 or done == total:
                print(f"  images {done}/{total}", flush=True)

        got = fmc.download_images(converted, target, overwrite=args.overwrite_images, progress=progress,
                                  workers=args.workers)
        print(f"Images in {target}: {got['saved']} downloaded, {got['skipped']} already there")
        for filename, error in got["failed"]:
            print(f"  failed: {filename}: {error}", file=sys.stderr)
    print("Next: tcgnecro catalog ahlcg && tcgnecro reindex (Docker: docker compose restart app)")
    if args.images and got["failed"]:
        sys.exit(f"{len(got['failed'])} image(s) failed; run the same command again to retry them")


def cmd_reindex(args):
    _reindex(db.connect())


def _reindex(conn):
    """Rescan and print each collection as "game / collection: N images"."""
    for (game, name), count in sorted(collections.reindex(conn).items()):
        print(f"{game} / {name}: {count} images")


def cmd_list(args):
    conn = db.connect()
    rows = conn.execute(
        """SELECT c.name, c.game_id, c.version, COUNT(i.file_path) AS images
           FROM collections c
           LEFT JOIN images i ON i.collection = c.name AND i.game_id = c.game_id
           GROUP BY c.game_id, c.name ORDER BY c.game_id, c.name"""
    ).fetchall()
    if not rows:
        print("No collections. Use `tcgnecro import ARCHIVE`.")
    for r in rows:
        print(f"{r['name']:30} {r['game_id']:12} v{r['version'] or '?':8} {r['images']} images")


def cmd_remove(args):
    collections.remove(args.name, args.game)
    _reindex(db.connect())


def cmd_pdf(args):
    conn = db.connect()
    if args.pack:
        res = resolve(conn, args.game, pack_requests(conn, args.game, args.pack))
    else:
        text = sys.stdin.read() if args.deck == "-" else Path(args.deck).read_text()
        requests, not_found = parse_decklist(conn, args.game, text)
        res = resolve(conn, args.game, requests, not_found)
    for name in res.not_found:
        print(f"warning: not in catalog: {name}", file=sys.stderr)
    for name in res.no_image:
        print(f"warning: no image: {name}", file=sys.stderr)

    options = PdfOptions(args.page, args.layout, args.cut_lines, args.cut_line_thickness,
                         args.double_sided, args.back_label, args.compact)

    def progress(done, total):
        print(f"\r  {done}/{total} images", end="", file=sys.stderr, flush=True)

    Path(args.output).write_bytes(generate_pdf(res.printings, options, args.game, progress))
    print(f"\nWrote {args.output} ({len(res.printings)} cards)", file=sys.stderr)


def cmd_user_list(args):
    from tcgnecro.deckbuilder import store
    decks = store.list_decks()
    profiles = users.list_users()
    if not profiles:
        print("No profiles yet. The first person to open the web app creates one, or use `tcgnecro user add`.")
    for u in profiles:
        owned = sum(1 for d in decks if d.owner == u.id)
        print(f"{u.name:24} {'admin' if u.is_admin else 'member':7} {owned:3} decks  {'proxies' if u.can_proxy else '':8} {u.email or ''}")
    unowned = sum(1 for d in decks if d.owner is None)
    if unowned:
        print(f"({unowned} deck(s) have no owner; admins can edit them)")


def cmd_user_add(args):
    user = users.create(args.name, email=args.email, is_admin=args.admin, can_proxy=args.proxies)
    print(f"Added {user.name}{' (admin)' if user.is_admin else ''}")


def cmd_user_rename(args):
    user = users.update(users.find(args.name).id, name=args.new_name)
    print(f"Renamed to {user.name}")


def cmd_user_email(args):
    user = users.update(users.find(args.name).id, email=args.email or None)
    print(f"{user.name}'s email is {user.email}" if user.email else f"{user.name} has no email now")


def cmd_user_admin(args):
    user = users.find(args.name)
    if args.off and user.is_admin and sum(u.is_admin for u in users.list_users()) == 1:
        raise users.UserError("Can't remove the last admin")
    users.update(user.id, is_admin=not args.off)
    print(f"{user.name} is {'no longer' if args.off else 'now'} an admin")


def cmd_user_proxies(args):
    user = users.update(users.find(args.name).id, can_proxy=not args.off)
    print(f"Proxy printing is {'on' if user.can_proxy else 'off'} for {user.name}")


def cmd_user_remove(args):
    user = users.find(args.name)
    heir = users.find(args.decks_to).id if args.decks_to else None
    moved = users.remove(user.id, decks_to=heir)
    print(f"Removed {user.name}" + (f"; {moved} deck(s) moved to {args.decks_to}" if moved else ""))


def cmd_decks_sync(args):
    from tcgnecro.deckbuilder import store, sync
    if args.deck_ids:
        decks = [store.load(i) for i in args.deck_ids]
    else:
        decks = [d for d in store.list_decks() if d.sync]
    if not decks:
        print("No synced decks. Import a deck from ArkhamDB (or use its Sync button) to link one.")
    for deck in decks:
        result = sync.sync_deck(deck.id, force=args.force)
        print(f"{deck.id}  {result.deck.name[:40]:40}  {result.message}")


def cmd_icons(args):
    """Encounter sets and packs the game's icon set has no icon for."""
    import json
    from tcgnecro.games import get_game
    module = get_game(args.game)
    find_pack = getattr(module, "pack_icon", None)
    find_enc = getattr(module, "encounter_icon", None)
    if not (find_pack or find_enc):
        print(f"{args.game} has no icon set")
        return
    conn = db.connect()
    missing_packs = [f"  {r['id']}: {r['name']} ({r['group_name'] or 'no cycle'})"
                     for r in conn.execute("SELECT id, name, group_name, group_order FROM packs WHERE game_id = ? "
                                           "ORDER BY group_order, sort_key", (args.game,))
                     if find_pack and not find_pack(r["id"], r["group_order"], r["name"])]
    sets = {}
    for r in conn.execute("SELECT attrs FROM cards WHERE game_id = ? AND attrs IS NOT NULL", (args.game,)):
        raw = json.loads(r["attrs"])
        code = raw.get("encounter_code") or raw.get("card_set_code")
        if code:
            sets.setdefault(code, raw.get("encounter_name") or raw.get("card_set_name") or code)
    conn.close()
    missing_sets = [f"  {code}: {name}" for code, name in sorted(sets.items(), key=lambda kv: kv[1])
                    if find_enc and not find_enc(code, name)]
    print(f"Packs without an icon ({len(missing_packs)}):", *missing_packs, sep="\n")
    print(f"Encounter sets without an icon ({len(missing_sets)} of {len(sets)}):", *missing_sets, sep="\n")


def cmd_art_sheet(args):
    from tcgnecro import art
    overrides = {}
    for item in args.box or []:
        key, _, value = item.partition("=")
        box = art.parse_box(value)
        if not box:
            raise SystemExit(f"bad --box {item!r}: want KIND=x,y,w,h (fractions)")
        overrides[key] = box
    sheet = art.contact_sheet(args.game, per=args.per, keys=args.kind, overrides=overrides, seed=args.seed)
    sheet.save(args.out)
    print(f"wrote {args.out} ({sheet.width}x{sheet.height})")


def cmd_serve(args):
    import logging
    import uvicorn
    # Show the app's own log lines (e.g. deck sync results) next to uvicorn's.
    logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(name)s: %(message)s")
    uvicorn.run("tcgnecro.web:app", host=args.host, port=args.port, reload=args.reload)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="tcgnecro", description="TCG Necropolis")
    sub = parser.add_subparsers(required=True)

    p = sub.add_parser("catalog", help="load card catalogs for supported games")
    p.add_argument("games", nargs="*", choices=GAME_MODULES + [[]], metavar="GAME")
    p.add_argument("--refresh", action="store_true",
                   help="re-download data for games that fetch it (e.g. ahlcg from ArkhamDB)")
    p.set_defaults(func=cmd_catalog)

    p = sub.add_parser("import", help="unzip a collection archive (.pnx or .zip) into the collections folder")
    p.add_argument("archive")
    p.add_argument("--name", help="collection name (default: file name)")
    p.add_argument("--game", choices=GAME_MODULES,
                   help="the game the cards are for; needed when the archive has no manifest.toml")
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("import-fmc", help="add an arkham.build fan-made content file (Arkham) as custom cards")
    p.add_argument("file", help="the fan-made content JSON ({meta, data: {cards, packs}})")
    p.add_argument("--prefix", required=True,
                   help="start of the new card and pack codes, e.g. zdm (cards zdm001..., pack zdm)")
    p.add_argument("--cycle", type=int,
                   help="cycle_position, which groups packs on the Collection page; give an earlier "
                        "import's number to group with it (default: a new group from 900 up)")
    p.add_argument("--images", metavar="COLLECTION",
                   help="also download card images into collections/ahlcg/COLLECTION/")
    p.add_argument("--overwrite-images", action="store_true", help="download images that are already there again")
    p.add_argument("--workers", type=int, default=6, help="images downloaded at once (default 6)")
    p.add_argument("--dry-run", action="store_true", help="show the cards and codes; write nothing")
    p.set_defaults(func=cmd_import_fmc)

    sub.add_parser("reindex", help="rescan collection folders").set_defaults(func=cmd_reindex)
    p = sub.add_parser("icons", help="list packs and encounter sets with no icon (Arkham)")
    p.add_argument("game", nargs="?", default="ahlcg")
    p.set_defaults(func=cmd_icons)
    sub.add_parser("list", help="list collections").set_defaults(func=cmd_list)

    p = sub.add_parser("remove", help="delete a collection folder")
    p.add_argument("name")
    p.add_argument("--game", choices=GAME_MODULES, help="needed if several games have a collection with this name")
    p.set_defaults(func=cmd_remove)

    p = sub.add_parser("pdf", help="build a print-and-play PDF")
    p.add_argument("--game", required=True, choices=GAME_MODULES)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--deck", help="decklist file, or - for stdin")
    src.add_argument("--pack", help="print a whole pack by id")
    p.add_argument("-o", "--output", default="proxies.pdf")
    p.add_argument("--page", choices=list(PAGE_SIZES), default="letter")
    p.add_argument("--layout", choices=LAYOUTS, default="edge")
    p.add_argument("--cut-lines", choices=CUT_LINES, default="margins")
    p.add_argument("--cut-line-thickness", type=float, default=0.5)
    p.add_argument("--double-sided", action="store_true")
    p.add_argument("--back-label", help="generic card back label, e.g. proxy")
    p.add_argument("--compact", action="store_true", help="300 DPI JPEG images, much smaller PDF")
    p.set_defaults(func=cmd_pdf)

    p = sub.add_parser("user", help="manage profiles (who can sign in, who owns decks)")
    usub = p.add_subparsers(required=True)
    usub.add_parser("list", help="list profiles and their deck counts").set_defaults(func=cmd_user_list)
    q = usub.add_parser("add", help="add a profile (the first one is always an admin)")
    q.add_argument("name")
    q.add_argument("--email")
    q.add_argument("--admin", action="store_true")
    q.add_argument("--proxies", action="store_true", help="let them print proxies")
    q.set_defaults(func=cmd_user_add)
    q = usub.add_parser("rename", help="rename a profile")
    q.add_argument("name")
    q.add_argument("new_name")
    q.set_defaults(func=cmd_user_rename)
    q = usub.add_parser("email", help="set the email a profile signs in with through Cloudflare Access ('' clears it)")
    q.add_argument("name")
    q.add_argument("email")
    q.set_defaults(func=cmd_user_email)
    q = usub.add_parser("admin", help="make a profile an admin (--off to undo)")
    q.add_argument("name")
    q.add_argument("--off", action="store_true")
    q.set_defaults(func=cmd_user_admin)
    q = usub.add_parser("proxies", help="let a profile print proxies in the web app (--off to undo)")
    q.add_argument("name")
    q.add_argument("--off", action="store_true")
    q.set_defaults(func=cmd_user_proxies)
    q = usub.add_parser("remove", help="delete a profile")
    q.add_argument("name")
    q.add_argument("--decks-to", metavar="NAME", help="profile that receives the removed profile's decks")
    q.set_defaults(func=cmd_user_remove)

    p = sub.add_parser("decks", help="deck maintenance")
    dsub = p.add_subparsers(required=True)
    q = dsub.add_parser("sync", help="update linked decks from their source site (e.g. ArkhamDB)")
    q.add_argument("deck_ids", nargs="*", metavar="DECK_ID", help="only these decks (default: every linked deck)")
    q.add_argument("--force", action="store_true", help="replace changes made here since the last sync")
    q.set_defaults(func=cmd_decks_sync)

    p = sub.add_parser("art-sheet", help="sample cards with their art boxes outlined, to tune [art] in deckbuilder.toml")
    p.add_argument("game")
    p.add_argument("--out", default="art-sheet.png")
    p.add_argument("--per", type=int, default=4, help="cards per kind (default 4)")
    p.add_argument("--kind", action="append", help="only this kind (repeatable)")
    p.add_argument("--box", action="append", metavar="KIND=x,y,w,h", help="try a box without editing the TOML (repeatable)")
    p.add_argument("--seed", type=int, default=1, help="pick other sample cards")
    p.set_defaults(func=cmd_art_sheet)

    p = sub.add_parser("serve", help="run the web UI")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--reload", action="store_true")
    p.set_defaults(func=cmd_serve)

    args = parser.parse_args(argv)
    try:
        args.func(args)
    except (collections.CollectionError, users.UserError, KeyError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
