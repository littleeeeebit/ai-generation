"""Build the tag dictionary for prompt expansion: <data_dir>/models/taggers/gelbooru.csv
(`name,type,count`, names as Gelbooru stores them, sorted by count).

    python tools/fetch_gelbooru_tags.py [--min-count 50] [--resume] [--sleep 1] [--limit 100]
                                        [--split-hello]
    python tools/fetch_gelbooru_tags.py --from-csv PATH [--min-count 50]

Pages the tag API (`page=dapi&s=tag`) in count order with `pid` and stops at the first page whose
lowest count is under --min-count. Neither `pid` for tags nor `orderby=count` paging is in the docs;
both were measured to work on 2026-09-25 (offsets to 200 000; count 50 falls near 150 000 of 1.46 M
tags), where a full scan by id would take about 11 hours. Every fetched page goes to
`gelbooru.csv.partial`, so an interrupted run continues with --resume at the page after the last
whole one. Counts shifting during the run can repeat a tag across pages; the final CSV keeps one
row per name. GELBOORU_API_KEY and GELBOORU_USER_ID authenticate (an unauthenticated request got
401). On a network that resets the handshake to the site, --split-hello routes the requests
through tools/split_proxy.py started in-process; HTTPS_PROXY is honoured for any other proxy.
--from-csv imports a `name,type,count` file obtained another way instead. STUDIO_DATA_DIR as for the backend.
"""

import argparse
import csv
import html
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from pathlib import Path

from studio import settings as settings_mod

API = "https://gelbooru.com/index.php"
TYPES = range(7)  # 0 general, 1 artist, 3 copyright, 4 character, 5 metadata, 6 deprecated
CANARIES = {"1girl": 0, "hatsune_miku": 4, "vocaloid": 3}
MIN_ROWS = 10_000

Row = tuple[str, int, int]  # name, type, count


def fetch_page(pid: int, limit: int, creds: dict, sleep: float) -> list[dict]:
    """Page `pid` of all tags by count, highest first. Pages cap at 100 tags."""
    query = {"page": "dapi", "s": "tag", "q": "index", "json": 1, "limit": limit, "pid": pid,
             "orderby": "count", "order": "DESC", **creds}
    req = urllib.request.Request(
        f"{API}?{urllib.parse.urlencode(query)}", headers={"User-Agent": "studio-tag-fetch"}
    )
    for attempt in range(6):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.load(r)
            break
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise SystemExit(
                    "Gelbooru refused the request (401); set GELBOORU_API_KEY and "
                    "GELBOORU_USER_ID from your Gelbooru account options"
                ) from None
            if (e.code != 429 and e.code < 500) or attempt == 5:
                raise
        except (urllib.error.URLError, OSError):  # resets and timeouts, seen through a proxy
            if attempt == 5:
                raise
        time.sleep(sleep * 2 ** (attempt + 1))
    # An empty page carries only "@attributes".
    return data.get("tag", []) if isinstance(data, dict) else data


def read_partial(partial: Path) -> list[list[str]]:
    """The rows so far, first dropping a torn last line left by a run that died mid-write."""
    # Bytes first: a kill inside a multibyte name leaves a line that does not decode.
    data = partial.read_bytes()
    if data and not data.endswith(b"\n"):
        data = data[: data.rfind(b"\n") + 1]
        partial.write_bytes(data)
    return list(csv.reader(data.decode("utf-8").splitlines()))


def scan(
    partial: Path, fetch: Callable[[int], list[dict]], limit: int, min_count: int, sleep: float
) -> int:
    """Append pages to `partial` until a page is short, empty, or dips under min_count. -> pages."""
    rows = read_partial(partial)
    whole = len(rows) // limit * limit
    if whole < len(rows):  # a page cut short by a kill: drop it, so the page cursor stays exact
        with partial.open("w", encoding="utf-8", newline="") as f:
            csv.writer(f, lineterminator="\n").writerows(rows[:whole])
    pid, pages, first = whole // limit, 0, None
    with partial.open("a", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        while page := fetch(pid):
            if page[0]["id"] == first:
                raise SystemExit(f"page {pid} repeats page {pid - 1}; pid paging did not advance")
            first = page[0]["id"]
            w.writerows(
                (t["id"], html.unescape(t["name"]), t["type"], t["count"]) for t in page
            )
            f.flush()
            pid, pages = pid + 1, pages + 1
            if len(page) < limit or min(int(t["count"]) for t in page) < min_count:
                break
            time.sleep(sleep)
    return pages


def check(rows: list[Row]) -> None:
    odd = {t for _, t, _ in rows} - set(TYPES)
    if odd:
        raise SystemExit(f"unexpected tag type codes {sorted(odd)}; expected 0–6")
    if len(rows) < MIN_ROWS:
        raise SystemExit(f"only {len(rows)} tags; expected at least {MIN_ROWS}")
    types = {n: t for n, t, _ in rows}
    for name, want in CANARIES.items():
        if types.get(name) != want:
            raise SystemExit(f"canary {name!r} has type {types.get(name)}, expected {want}")


def finish(rows: Iterable[Row], out: Path, min_count: int) -> int:
    """Check the rows at or above min_count and write them, one per name (the highest count);
    a failed check leaves `out` as it was."""
    kept, seen = [], set()
    for r in sorted((r for r in rows if r[2] >= min_count), key=lambda r: -r[2]):
        if r[0] and r[0] not in seen:  # Gelbooru lists one tag with an empty name
            seen.add(r[0])
            kept.append(r)
    check(kept)
    tmp = out.with_name(out.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(("name", "type", "count"))
        w.writerows(kept)
    os.replace(tmp, out)
    return len(kept)


def main(argv: list[str] | None = None, fetch: Callable[[int], list[dict]] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--min-count", type=int, default=50)
    ap.add_argument("--resume", action="store_true", help="continue from gelbooru.csv.partial")
    ap.add_argument("--sleep", type=float, default=1.0, help="seconds between requests")
    ap.add_argument("--limit", type=int, default=100, help="tags per request (Gelbooru caps at 100)")
    ap.add_argument("--from-csv", type=Path, help="import a name,type,count file instead")
    ap.add_argument(
        "--split-hello",
        action="store_true",
        help="go through tools/split_proxy.py, started in-process (for SNI-filtered networks)",
    )
    args = ap.parse_args(argv)

    out = settings_mod.load().tags_path  # load() also reads .env for the credentials
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.from_csv:
        with args.from_csv.open(encoding="utf-8", newline="") as f:
            rows = [(r["name"], int(r["type"]), int(r["count"])) for r in csv.DictReader(f)]
        n = finish(rows, out, args.min_count)
        print(f"{n} tags with count >= {args.min_count} written to {out}")
        return

    partial = out.with_name(out.name + ".partial")
    if partial.exists() and not args.resume:
        raise SystemExit(f"{partial} exists; pass --resume to continue it, or delete it")
    partial.touch()
    if fetch is None:
        creds = {"api_key": os.environ.get("GELBOORU_API_KEY"),
                 "user_id": os.environ.get("GELBOORU_USER_ID")}
        if not all(creds.values()):
            creds = {}
            print("GELBOORU_API_KEY / GELBOORU_USER_ID not set: trying unauthenticated",
                  file=sys.stderr)
        fetch = lambda pid: fetch_page(pid, args.limit, creds, args.sleep)
    if args.split_hello:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import split_proxy

        listener, port = split_proxy.start()
        # urllib's default opener reads the proxy from the environment on its first request.
        os.environ["HTTPS_PROXY"] = f"http://127.0.0.1:{port}"
        print(f"through the split proxy on port {port}", file=sys.stderr)

    start = time.monotonic()
    try:
        pages = scan(partial, fetch, args.limit, args.min_count, args.sleep)
    finally:
        if args.split_hello:
            listener.close()
    rows = [(r[1], int(r[2]), int(r[3])) for r in read_partial(partial)]
    n = finish(rows, out, args.min_count)
    partial.unlink()
    print(
        f"{n} tags (count >= {args.min_count}, {len(rows)} rows fetched) written to {out}; "
        f"{pages} pages this run in {time.monotonic() - start:.0f} s"
    )


if __name__ == "__main__":
    main()
