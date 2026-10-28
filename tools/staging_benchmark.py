"""Comic phase 19.5, item 2: does a render keep two people on the sides the scene stages them?

Through the running app (a scratch data dir: agent-authored sheets and prompts only), for two pairs
whose sheets differ in hair colour and length, it renders two shots (cowboy shot, upper body) at
four variants, four seeds each at one candidate and no face detail (64 renders):

    A  today's prompt
    B  the leads' tag order swapped
    C  A plus one caption sentence after the tags, naming each person by their identifying tags
       and a side (the scene's time tags carry it: the last layer prompts.resolve joins)
    D  C plus a two-person library pose, pinned: captured through phase 16's Save pose from a
       variant-A render that came out staged (any two-face one when none did)

Every render is then detected and identified by Place balloons (comic.bubbles: the face detector
and the tagger) and checked against the scene's staging (the first person stands right).

    python tools/staging_benchmark.py run --out artifacts/staging-benchmark [--api http://127.0.0.1:8765] [--hinted]
    python tools/staging_benchmark.py score --out artifacts/staging-benchmark --eye eye.json

It measured phase 19.5's backend before the render hint it decided was added (no commit holds
that build): once the app appends the hint, A and B carry it as well and C and D twice, so `run`
refuses a build whose preview has one. `--hinted` runs it there anyway, to measure the
identification again (two faces, identified, agreement with the eye, time per face), not the hint
decision. `score` still works on the files a run left.

`run` resumes where it stopped (state.json) and writes renders.json, staging-report.json and
contact-sheet.png. `score` adds the agent's eye check: eye.json maps each render's key to the
people seen left to right (cast refs, null for a face that cannot be told) and recomputes the
report with the identification's agreement and the adoption rules of the phase plan.
"""

import argparse
import io
import json
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SHOTS = ("cowboy", "bust")
VARIANTS = ("A", "B", "C", "D")
SEEDS = 4
PAIRS = {
    "girls": {
        "count": "2girls",
        "people": [("Mina", "1girl, blonde hair, long hair, blue eyes, white blouse", "the girl with long blonde hair"),
                   ("Hana", "1girl, black hair, short hair, red eyes, navy sweater", "the girl with short black hair")],
    },
    # The plan's silver hair is grey here: the tagger has no silver_hair, only grey_hair and white_hair.
    "boy_girl": {
        "count": "1boy, 1girl",
        "people": [("Yuna", "1girl, grey hair, long hair, purple eyes, green dress", "the girl with long grey hair"),
                   ("Jun", "1boy, brown hair, short hair, green eyes, black jacket", "the boy with short brown hair")],
    },
}  # fmt: skip
ACTION = "facing each other, talking, park, outdoors, daylight"
# Eight frames of one size (2 × 4, read right to left): every render has the same shape.
FRAMES = [(0.51 - c * 0.45, 0.05 + r * 0.225, 0.43, 0.21) for r in range(4) for c in range(2)]
ADOPT, MARGIN, VERIFY = 0.8, 0.2, 0.95


class ApiError(Exception):
    pass


def call(api: str, method: str, path: str, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(api + path, data, {"Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        raise ApiError(f"{method} {path}: {e.code} {e.read().decode(errors='replace')}") from None
    return json.loads(raw) if raw else None


def wait(api: str, job_id: int, timeout: float = 1800) -> dict:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        job = call(api, "GET", f"/jobs/{job_id}")
        if job["status"] in ("done", "failed", "cancelled"):
            if job["status"] != "done":
                raise ApiError(f"job {job_id} {job['status']}: {job.get('error')}")
            return job
        time.sleep(1)
    raise ApiError(f"job {job_id} did not finish in {timeout} s")


def rect(x, y, w, h):
    return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]


def sentence(people: list[tuple[str, str, str]]) -> str:
    """The caption: the first person stands right. No commas, so it joins the prompt as one piece."""
    right, left = people[0][2], people[1][2]
    return f"{right[0].upper()}{right[1:]} stands on the right; {left} stands on the left."


class Vram:
    """Peak GPU memory in use (nvidia-smi, once a second) while the benchmark runs."""

    def __init__(self):
        self.peak, self.stop = 0, threading.Event()
        threading.Thread(target=self._poll, daemon=True).start()

    def _poll(self):
        while not self.stop.wait(1.0):
            try:
                out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
                                     capture_output=True, text=True, timeout=10, check=False).stdout  # fmt: skip
                used, self.total = (int(v) for v in out.split(",")[:2])
                self.peak = max(self.peak, used)
            except (OSError, ValueError, subprocess.SubprocessError):
                pass


def setup(api: str, state: dict) -> None:
    """The sheets, one episode per pair (four pages of eight panels: a page per shot and variant
    group) and its two scenes, each staging the pair's first person right."""
    for pair, spec in PAIRS.items():
        if pair in state["pairs"]:
            continue
        leads = [call(api, "POST", "/characters", {"name": n, "tags": t})["id"] for n, t, _ in spec["people"]]
        ep = call(api, "POST", "/comics", {"title": f"Staging benchmark: {pair}", "page_count": 4})
        staging = [f"lead:{i}" for i in leads]
        plain, caption = str(uuid.uuid4()), str(uuid.uuid4())
        scenes = [{"id": plain, "staging": staging},
                  {"id": caption, "staging": staging, "time_tags": sentence(spec["people"])}]  # fmt: skip
        # Page k: shot SHOTS[k // 2]; variants A, B on even pages, C, D on odd ones; four seeds each.
        panels = {}
        for k, page in enumerate(ep["pages"]):
            shot, pair_of = SHOTS[k // 2], ("A", "B") if k % 2 == 0 else ("C", "D")
            page["panels"], page["bubbles"], page["sfx"] = [], [], []
            for i, frame in enumerate(FRAMES):
                variant, seed = pair_of[i // SEEDS], i % SEEDS
                pid = str(uuid.uuid4())
                page["panels"].append({
                    "id": pid, "order": i, "polygon": rect(*frame), "shot": shot, "angle": "eye_level",
                    "prompt": f"{spec['count']}, {ACTION}", "leads": leads[::-1] if variant == "B" else leads,
                    "scene_id": caption if variant in ("C", "D") else plain, "pose": {"mode": "off"},
                })  # fmt: skip
                panels[f"{pair}/{shot}/{variant}/{seed}"] = {"panel_id": pid, "page_id": page["id"]}
        es = {**ep["settings"], "candidates": 1, "detail_faces": False, "colour_match": False,
              "unify": {**ep["settings"]["unify"], "enabled": False}}  # fmt: skip
        ep = call(api, "PATCH", f"/comics/{ep['id']}", {"expected_revision": ep["revision"], "pages": ep["pages"],
                                                          "settings": es, "scenes": scenes})  # fmt: skip
        state["pairs"][pair] = {"episode_id": ep["id"], "leads": staging, "names": [n for n, _, _ in spec["people"]]}
        state["panels"].update({k: {**v, "episode_id": ep["id"]} for k, v in panels.items()})


def episode(api: str, eid: str) -> dict:
    return call(api, "GET", f"/comics/{eid}")


def panel_of(ep: dict, pid: str) -> dict:
    return next(p for page in ep["pages"] for p in page["panels"] if p["id"] == pid)


def render(api: str, state: dict, keys: list[str], save) -> None:
    """Each named panel without an image rendered, one candidate, one at a time."""
    for k in keys:
        v = state["panels"][k]
        ep = episode(api, v["episode_id"])
        if panel_of(ep, v["panel_id"])["image_id"] is not None:
            continue
        run = call(api, "POST", f"/comics/{ep['id']}/runs", {"expected_revision": ep["revision"], "request_id": str(uuid.uuid4()),
                   "stage": "render", "panel_ids": [v["panel_id"]], "candidate_count": 1})  # fmt: skip
        began = time.monotonic()
        wait(api, run["job_id"])
        v["seconds"] = round(time.monotonic() - began, 1)
        print(f"{k}: {v['seconds']} s", flush=True)
        save()


def place(api: str, state: dict) -> None:
    """Place balloons on every page: detects and identifies each render not detected yet."""
    for pair in state["pairs"].values():
        ep = episode(api, pair["episode_id"])
        run = call(api, "POST", f"/comics/{ep['id']}/runs", {"expected_revision": ep["revision"], "request_id": str(uuid.uuid4()),
                   "stage": "bubbles", "page_ids": [p["id"] for p in ep["pages"]]})  # fmt: skip
        if run["job_id"] is not None:
            wait(api, run["job_id"])


def pose(api: str, state: dict, pair: str, shot: str) -> dict:
    """The two-person pose D pins for this pair and shot, captured once (phase 16's Save pose)."""
    key = f"{pair}/{shot}"
    if key in state["poses"]:
        return state["poses"][key]
    eid = state["pairs"][pair]["episode_id"]
    ep = episode(api, eid)
    rows = [collect_one(ep, state, f"{pair}/{shot}/A/{s}") for s in range(SEEDS)]
    # Staged renders first, then any showing two faces: the first whose extraction finds two people.
    for pick in sorted(rows, key=lambda r: (r["status"] != "staged", r["shown_faces"] != 2)):
        job = call(api, "POST", "/comic-poses/extract", {"episode_id": eid, "source_artifact_id": pick["image_id"], "panel_id": pick["panel_id"]})
        wait(api, job["job_id"])
        [found] = [a for a in call(api, "GET", f"/comics/{eid}/assets") if a["job_id"] == job["job_id"]]
        made = json.loads(found["request_json"])
        try:
            entry = call(api, "POST", "/comic-poses/capture", {
                "episode_id": eid, "source_artifact_id": pick["image_id"], "extraction_id": found["id"], "keypoints": made["keypoints"],
                "tags": {"shot": shot, "action_tags": ["facing each other", "talking"], "head_count": 2}})  # fmt: skip
        except ApiError as e:
            print(f"{pick['key']}: no two-person pose ({e})", flush=True)
            continue
        state["poses"][key] = {"pose_id": entry["id"], "pose_revision": entry["revision"], "from": pick["key"], "from_status": pick["status"]}
        return state["poses"][key]
    raise ApiError(f"no variant-A render of {key} gives a two-person pose")


def pin(api: str, state: dict) -> None:
    """D's panels pinned to their pair and shot's pose."""
    for pair, spec in state["pairs"].items():
        ep = episode(api, spec["episode_id"])
        changed = False
        for shot in SHOTS:
            got = pose(api, state, pair, shot)
            for s in range(SEEDS):
                p = panel_of(ep, state["panels"][f"{pair}/{shot}/D/{s}"]["panel_id"])
                want = {"mode": "pinned", "pose_id": got["pose_id"], "pose_revision": got["pose_revision"]}
                if {k: p["pose"].get(k) for k in want} != want:
                    p["pose"] = {**p["pose"], **want}
                    changed = True
        if changed:
            call(api, "PATCH", f"/comics/{ep['id']}", {"expected_revision": ep["revision"], "pages": ep["pages"]})


def collect_one(ep: dict, state: dict, key: str) -> dict:
    v = state["panels"][key]
    p = panel_of(ep, v["panel_id"])
    occ = ep["occupancy"].get(v["panel_id"]) or {}
    det = occ.get("detected") or {}
    st = ep["staging"].get(v["panel_id"]) or {}
    run = ep["panels"].get(v["panel_id"]) or {}
    pair, shot, variant, seed = key.split("/")
    return {
        "key": key, "pair": pair, "shot": shot, "variant": variant, "seed": int(seed), "panel_id": v["panel_id"],
        "image_id": p["image_id"], "render_seconds": v.get("seconds"), "prompt": (run.get("snapshot") or {}).get("prompt"),
        "faces": sum(1 for f in det.get("faces", [])), "shown_faces": len(st.get("order", [])),
        "face_tags": [f.get("tags", {}) for f in det.get("faces", [])], "identified": [f.get("identified") for f in det.get("faces", [])],
        "tag_seconds": det.get("tag_seconds", []), "tag_error": det.get("tag_error"),
        "status": st.get("status"), "order": st.get("order", []), "reason": st.get("reason"),
    }  # fmt: skip


def collect(api: str, state: dict) -> list[dict]:
    eps = {s["episode_id"]: episode(api, s["episode_id"]) for s in state["pairs"].values()}
    return [collect_one(eps[v["episode_id"]], state, k) for k, v in state["panels"].items()]


def share(n: int, d: int) -> float | None:
    return round(n / d, 3) if d else None


def report(rows: list[dict], state: dict, eye: dict | None) -> dict:
    """Per variant and shot: two faces, identified, first staged person right, and the eye check."""
    cells = {}
    for v in VARIANTS:
        for shot in SHOTS:
            rs = [r for r in rows if r["variant"] == v and r["shot"] == shot]
            two = [r for r in rs if r["shown_faces"] == 2]
            ided = [r for r in two if r["status"] in ("staged", "reversed")]
            cells[f"{v}/{shot}"] = {
                "renders": len(rs), "two_faces": share(len(two), len(rs)), "identified": share(len(ided), len(two)),
                "staged": share(sum(r["status"] == "staged" for r in ided), len(ided)), "n_identified": len(ided),
            }  # fmt: skip
    out = {"cells": cells, "poses": state["poses"], "vram_peak_mib": state.get("vram_peak_mib"),
           "vram_total_mib": state.get("vram_total_mib"),
           "render_seconds": sorted(r["render_seconds"] for r in rows if r["render_seconds"]),
           "tag_seconds": sorted(s for r in rows for s in r["tag_seconds"])}  # fmt: skip
    if eye is not None:
        # Agreement: each face the identification named, against who the eye sees there.
        named = agree = 0
        seen_staged = {}
        for r in rows:
            seen = eye.get(r["key"])
            if seen is None:
                continue
            ids = [x for x in r["order"]]  # left to right, as the check read them
            for got, want in zip(ids, seen):
                if got is not None:
                    named += 1
                    agree += got == want
            lead = state["pairs"][r["pair"]]["leads"]
            seen_staged[r["key"]] = [x for x in seen if x] == lead[::-1] if len([x for x in seen if x]) == 2 else None
        out["eye"] = {"faces_named": named, "agreeing": agree, "agreement": share(agree, named),
                      "disagreements": [r["key"] for r in rows if r["key"] in eye and any(
                          g is not None and g != w for g, w in zip(r["order"], eye[r["key"]]))]}  # fmt: skip
        for key, cell in cells.items():
            v, shot = key.split("/")
            told = [seen_staged[r["key"]] for r in rows if r["variant"] == v and r["shot"] == shot and seen_staged.get(r["key"]) is not None]
            cell["eye_staged"] = share(sum(told), len(told))
    out["decision"] = decide(cells, out.get("eye"))
    return out


def decide(cells: dict, eye: dict | None) -> dict:
    """The plan's rules: a variant is the hint when it keeps the requested side in at least 80% of
    its identified renders in both shots and beats A by 20 points; C before D. Identification may
    propose anchors when it agrees with the eye on at least 95% of faces."""
    def ok(v):
        return all((cells[f"{v}/{s}"]["staged"] or 0) >= ADOPT and (cells[f"{v}/{s}"]["staged"] or 0) - (cells[f"A/{s}"]["staged"] or 0) >= MARGIN
                   for s in SHOTS)  # fmt: skip

    passing = [v for v in ("C", "D") if ok(v)]
    return {"passing": passing, "hint": passing[0] if passing else None,
            "verified": eye is not None and (eye["agreement"] or 0) >= VERIFY}  # fmt: skip


def font(size: int):
    for name in ("malgun.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def sheet(api: str, rows: list[dict], state: dict, path: Path) -> None:
    """A grid: a row per pair, shot and variant, its four renders, each labelled with what the check read."""
    cell, pad, label = 300, 8, 58
    order = [(pair, shot, v) for pair in PAIRS for shot in SHOTS for v in VARIANTS]
    names = {r: n for pair in state["pairs"].values() for r, n in zip(pair["leads"], pair["names"])}
    w = 150 + SEEDS * (cell + pad)
    h = len(order) * (cell * 3 // 4 + label + pad) + 40
    out = Image.new("RGB", (w, h), (23, 23, 23))
    d, f, small = ImageDraw.Draw(out), font(18), font(14)
    d.text((pad, 10), "Staging benchmark: first person staged right. Label: status, faces left to right as identified", fill=(250, 250, 250), font=f)
    y = 40
    for pair, shot, v in order:
        d.text((pad, y + 10), f"{pair}\n{shot}\n{v}", fill=(250, 250, 250), font=f)
        for s in range(SEEDS):
            r = next(x for x in rows if x["key"] == f"{pair}/{shot}/{v}/{s}")
            x = 150 + s * (cell + pad)
            if r["image_id"] is not None:
                with urllib.request.urlopen(f"{api}/artifacts/{r['image_id']}/file", timeout=30) as resp:
                    im = Image.open(io.BytesIO(resp.read())).convert("RGB")
                im.thumbnail((cell, cell * 3 // 4))
                out.paste(im, (x, y))
            who = " | ".join(names.get(o, "?") if o else "?" for o in r["order"])
            d.text((x, y + cell * 3 // 4 + 2), f"#{s} {r['status']}\n{who}", fill=(161, 161, 161), font=small)
        y += cell * 3 // 4 + label + pad
    out.save(path)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=("run", "score"))
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--api", default="http://127.0.0.1:8765")
    ap.add_argument("--eye", type=Path)
    ap.add_argument("--hinted", action="store_true", help="run on a build that appends the render hint")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    path = a.out / "state.json"
    state = json.loads(path.read_text()) if path.exists() else {"pairs": {}, "panels": {}, "poses": {}}

    def save():
        path.write_text(json.dumps(state, indent=1))

    if a.mode == "run":
        if not a.hinted and "hint" in call(a.api, "GET", "/openapi.json")["components"]["schemas"]["Resolved"]["properties"]:
            raise SystemExit("this build appends the render hint to every render of two staged people, so A and B "
                             "would carry it too and C and D twice; the comparison ran on phase 19.5 before the hint, "
                             "which no commit holds (its results: docs/plans/comic/19.5-speaker-staging.md, Outcome); "
                             "--hinted measures the identification on this build")
        vram = Vram()
        setup(a.api, state)
        save()
        keys = list(state["panels"])
        render(a.api, state, [k for k in keys if "/D/" not in k], save)
        place(a.api, state)
        pin(a.api, state)
        save()
        render(a.api, state, [k for k in keys if "/D/" in k], save)
        place(a.api, state)
        vram.stop.set()
        state["vram_peak_mib"] = max(state.get("vram_peak_mib") or 0, vram.peak)
        state["vram_total_mib"] = getattr(vram, "total", None)
        save()
    rows = collect(a.api, state)
    (a.out / "renders.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
    eye = json.loads(a.eye.read_text()) if a.eye else None
    rep = report(rows, state, eye)
    (a.out / "staging-report.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False))
    if a.mode == "run":
        sheet(a.api, rows, state, a.out / "contact-sheet.png")
    print(json.dumps({"cells": rep["cells"], "decision": rep["decision"], "vram_peak_mib": rep["vram_peak_mib"]}, indent=1))


if __name__ == "__main__":
    main()
