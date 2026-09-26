"""Download a model the backend reads from <data_dir>/models, at a pinned revision.

python tools/fetch_models.py sam2.1-hiera-large wd-eva02-large-tagger-v3
python tools/fetch_models.py lllite-pose lllite-depth lllite-any dwpose depth-anything-v2 face-yolo
python tools/fetch_models.py seedvr2-code
python tools/fetch_models.py h3-configs h3-vae h3-audio-vae h3-encoder-int8
python tools/fetch_models.py --list

Files already present are skipped (a partial download resumes). The entries are in
backend/studio/engine/catalogue.py.
Code entries unpack a GitHub commit's archive into <data_dir>/vendor instead.
"""

import argparse
import io
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from huggingface_hub import hf_hub_download
from studio import settings as settings_mod
from studio.engine.catalogue import CODE, ENTRIES, STAMP, Code


def fetch_code(name: str, c: Code, vendor: Path) -> None:
    dest = vendor / c.dir
    if (dest / STAMP).is_file() and (dest / STAMP).read_text().strip() == c.commit:
        print(f"{name}: {c.commit[:8]} present")
        return
    print(f"{name}: fetching {c.repo}@{c.commit[:8]}")
    url = f"https://codeload.github.com/{c.repo}/zip/{c.commit}"
    with urllib.request.urlopen(url, timeout=60) as r:
        data = r.read()
    vendor.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=vendor) as tmp:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            zf.extractall(tmp)  # zipfile drops absolute and ".." parts of member names
            [top] = {n.split("/")[0] for n in zf.namelist()}
        shutil.rmtree(dest, ignore_errors=True)
        shutil.move(Path(tmp) / top, dest)
    (dest / STAMP).write_text(c.commit)
    print(f"{name}: ready in {dest}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("names", nargs="*")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    unknown = [n for n in args.names if n not in ENTRIES and n not in CODE]
    if unknown:
        ap.error(f"unknown {', '.join(unknown)}; one of {', '.join([*ENTRIES, *CODE])}")
    if args.list or not args.names:
        for name, e in ENTRIES.items():
            print(f"{name:28} {e.repo}@{e.revision[:8]} -> models/{e.dir}")
        for name, c in CODE.items():
            print(f"{name:28} github.com/{c.repo}@{c.commit[:8]} -> vendor/{c.dir}")
        return
    settings = settings_mod.load()
    models = settings.models_dir
    for name in args.names:
        if name in CODE:
            fetch_code(name, CODE[name], settings.data_dir / "vendor")
            continue
        e = ENTRIES[name]
        dest = models / e.dir
        for f in e.files:
            if (dest / f).is_file():
                print(f"{name}: {f} present")
                continue
            print(f"{name}: fetching {f}")
            hf_hub_download(e.repo, f, revision=e.revision, local_dir=dest)
        print(f"{name}: ready in {dest}")


if __name__ == "__main__":
    main()
