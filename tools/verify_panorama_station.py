"""Replay the frozen station diagnostic and associate its measured head with the original trials."""

import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import numpy as np
from PIL import Image

import lab

PREVIOUS = "20261118-station-whole-reference-repeat"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify_comparison(head, current, previous):
    for key in ("source", "reported_by"):
        if current[key]["head"] != head or current[key]["dirty"]:
            raise ValueError("The measured and reporting checkouts must both match the requested head")
    if current["manifest_sha256"] != previous["manifest_sha256"] or current["lock"] != previous["lock"]:
        raise ValueError("The frozen request, trials, packages and model identities must match")


def run(head):
    previous = read(lab.DOCS / "results" / f"{PREVIOUS}.json")
    earlier = read(lab.DOCS / "results" / f"{PREVIOUS}-pixels.json")
    inputs = lab.RUNS / PREVIOUS / "inputs"
    manifest = lab.load_manifest(inputs / "manifest.json")
    lock = lab.check_frozen(manifest, inputs / "manifest.lock.json")
    checkout = lab.source()
    verify_comparison(head, dict(source=checkout, reported_by=checkout, lock=lock,
                                 manifest_sha256=lab.digest(manifest)), previous)
    source = lab.ROOT / manifest["diagnostic_source"]["path"]
    if hashlib.sha256(source.read_bytes()).hexdigest() != earlier["source_sha256"]:
        raise ValueError("Saved station input differs from the earlier measurement")
    name = f"station-{head[:12]}-{lab.now().replace(':','').replace('+','_')}"
    trial = lab.Run(name, manifest, None, inputs / "manifest.lock.json")
    trial.go()
    current = lab.report(name, trial.dir)
    verify_comparison(head, current, previous)
    old_name = "20261118-station-2mp"
    old_run = read(lab.DOCS / "results" / f"{old_name}.json")
    old_manifest = lab.load_manifest(lab.RUNS / old_name / "inputs/manifest.json")
    before = next(r for r in lab.read_journal(lab.RUNS / old_name / "results.jsonl") if r["type"] == "attempt")
    assert lab.digest(old_manifest) == old_run["manifest_sha256"]
    assert old_run["lock"]["identity"] == lock["identity"]
    assert all(earlier["request"][k] == v for k, v in old_manifest["workloads"]["station-outpaint"]["request"].items())
    images = []
    with Image.open(source) as im:
        original = np.array(im.convert("RGBA"))
    green = (original == [0, 255, 0, 255]).all(axis=2)
    attempts = [row for row in lab.read_journal(trial.dir / "results.jsonl") if row["type"] == "attempt"]
    current["failed_attempts"] = [row for row in attempts if row.get("reason")]
    for row in attempts:
        if not row.get("files"):
            continue
        with Image.open(trial.dir / row["reference"]) as im:
            assert np.array_equal(np.array(im.convert("RGBA")), original)
        with Image.open(trial.dir / row["files"][0]) as im:
            a = np.array(im.convert("RGBA"))
        rgba = a[green]
        fill = (rgba[:, 3] >= 245) & ((rgba[:, 0] > 5) | (rgba[:, 1] < 250) | (rgba[:, 2] > 5))
        artifact, = row["artifacts"]
        with closing(sqlite3.connect((lab.DATA / "studio.db").as_uri() + "?mode=ro", uri=True)) as db:
            tags, = db.execute("SELECT COUNT(*) FROM artifact_tag WHERE artifact_id = ?", (artifact,)).fetchone()
        images.append(dict(job=row["job"], artifact=artifact, stored_tags=tags, warmth=row["warmth"], fill=float(fill.mean()),
                           rgba_sha256=hashlib.sha256(a.tobytes()).hexdigest(), host=row["host"], timings=row["timings"]))
    current["comparisons"] = [dict(before_run=old_name, before_head=old_run["source"]["head"], before=before,
                                   prior_repeat_head=previous["source"]["head"], source_sha256=earlier["source_sha256"],
                                   prior_repeat_images=[a["image"] for a in earlier["attempts"]],
                                   after_head=head, after_run=name, after=images)]
    result = trial.dir / f"{name}.json"
    lab.write_atomic(result, json.dumps(current, indent=2) + "\n")
    print(json.dumps({"report":str(result), "counts":current["counts"], **current["comparisons"][0]}, ensure_ascii=True))
    assert current["counts"]["passed"] == 2 and len(images) == 2
    assert all(image["stored_tags"] > 0 for image in images)
    assert all(a["rgba_sha256"] == b["image"]["rgba_sha256"] for a, b in zip(images, earlier["attempts"], strict=True))


if __name__ == "__main__":
    run(sys.argv[1])
