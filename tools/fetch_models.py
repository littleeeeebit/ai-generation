"""Download a model the backend reads from <data_dir>/models, at a pinned revision.

python tools/fetch_models.py sam2.1-hiera-large pixai-tagger-v1.0
python tools/fetch_models.py lllite-inpainting lllite-pose lllite-depth lllite-any dwpose depth-anything-v2 face-yolo
python tools/fetch_models.py seedvr2 seedvr2-code
python tools/fetch_models.py wan22-high wan22-low wan22-umt5 wan21-vae
python tools/fetch_models.py h3-configs h3-vae h3-audio-vae h3-encoder-int8
python tools/fetch_models.py moss-base-int8 moss-sft-int8 moss-encoder-int8 moss-vae moss-configs
python tools/fetch_models.py snapref-v1a
python tools/fetch_models.py snapref-v2a-pre2
python tools/fetch_models.py freefield       # all pinned weights stored under models/freefield
python tools/fetch_models.py --list

Files already present are skipped (a partial Hugging Face download resumes). The entries are in
backend/studio/engine/catalogue.py.
Civitai entries stream through a `.part` file and are kept only when their sha256 matches the pin;
a file already there is hashed too, and fetched again when it does not match. CIVITAI_TOKEN is sent
as a bearer header when set.
Code entries unpack a GitHub commit's archive into <data_dir>/vendor instead.
"""

import argparse
import io
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from fetch_mica import download  # the same streamed, hash-checked download
from huggingface_hub import hf_hub_download
from studio import settings as settings_mod
from studio.engine.catalogue import CIVITAI, CODE, ENTRIES, STAMP, Civitai, Code
from studio.engine.comic_dependencies import valid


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


def fetch_civitai(name: str, c: Civitai, models: Path) -> None:
    dest = models / c.dir / c.file
    req = urllib.request.Request(c.url, headers={"User-Agent": "studio-fetch"})
    if token := os.environ.get("CIVITAI_TOKEN"):
        req.add_header("Authorization", f"Bearer {token}")
    print(f"{name}: {c.url}")
    download(req, dest, c.sha256)  # a present file is kept only when its hash is the pin
    print(f"{name}: ready in {dest.parent}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("names", nargs="*")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    if "freefield" in args.names:
        names = [n for n in args.names if n != "freefield"]
        args.names = list(dict.fromkeys(names + [n for n, e in ENTRIES.items()
                                                if e.dir.startswith(("freefield/", "tokenizers/flux3", "tokenizers/qwen2509"))]))
    unknown = [n for n in args.names if n not in ENTRIES and n not in CIVITAI and n not in CODE]
    if unknown:
        ap.error(f"unknown {', '.join(unknown)}; one of {', '.join([*ENTRIES, *CIVITAI, *CODE])}")
    if args.list or not args.names:
        for name, e in ENTRIES.items():
            print(f"{name:28} {e.repo}@{e.revision[:8]} -> models/{e.dir}")
        for name, c in CIVITAI.items():
            print(f"{name:28} civitai {c.url.rsplit('/', 1)[-1]} -> models/{c.dir}")
        for name, c in CODE.items():
            print(f"{name:28} github.com/{c.repo}@{c.commit[:8]} -> vendor/{c.dir}")
        return
    settings = settings_mod.load()
    models = settings.models_dir
    for name in args.names:
        if name in CODE:
            fetch_code(name, CODE[name], settings.data_dir / "vendor")
            continue
        if name in CIVITAI:
            fetch_civitai(name, CIVITAI[name], models)
            continue
        if name == "moss-charref":
            from studio.engine.comic_dependencies import Installer

            Installer(models)._download()
            print(f"{name}: verified in {models / ENTRIES[name].dir}")
            continue
        e = ENTRIES[name]
        dest = models / e.dir
        for f in e.files:
            present = (dest / e.saved(f)).is_file()
            if present and (not e.sha256 or valid(dest / e.saved(f), e.sha256)):
                print(f"{name}: {e.saved(f)} present")
                continue
            print(f"{name}: fetching {f}")
            got = Path(hf_hub_download(e.repo, f, revision=e.revision, local_dir=dest, force_download=present))
            if e.flat:  # local_dir keeps the repository subfolder; lift the file out of it
                got.replace(dest / e.saved(f))
                shutil.rmtree(dest / f.split("/")[0], ignore_errors=True)
        if e.sums is not None:
            bad = check_sums(dest, e)
            if bad:
                for f in bad:
                    (dest / f).unlink(missing_ok=True)  # fetched again next time
                raise SystemExit(f"{name}: {', '.join(bad)} do not match {e.sums}; removed")
            print(f"{name}: {len(e.files) - 1} files match {e.sums}")
        if e.sha256:
            if not all(valid(dest / e.saved(f), e.sha256) for f in e.files):
                raise SystemExit(f"{name}: file does not match its pinned SHA256; installation is not ready")
        print(f"{name}: ready in {dest}")


def check_sums(dest: Path, e) -> list[str]:
    """The entry's files whose sha256 is not the one its SHA256SUMS (`sha  *./path` lines) names;
    a file the sums do not list counts as not matching."""
    import hashlib

    from studio.engine.snapref import read_sums

    sums = read_sums(dest / e.sums)
    bad = []
    for f in e.files:
        if f == e.sums:
            continue
        h = hashlib.sha256()
        with open(dest / e.saved(f), "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 22), b""):
                h.update(chunk)
        if sums.get(f) != h.hexdigest():
            bad.append(f)
    return bad


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
