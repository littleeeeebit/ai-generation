"""Build the layout Choice comparison corpus (comic phase 12): 200 page questions, frozen.

    python tools/build_choice_corpus.py            writes assets/comic/choice/corpus-v1.json

Every page intent is agent-written: the Korean turn hooks and emphasis hints and the action tags
below, combined by a fixed seed into 1–8 panel pages of five kinds (dialogue-heavy, action,
quiet, a turn hook to reveal, and pages written against every usual layout, where NONE is a fair
answer). Each becomes exactly the question a page gets in the app (choice.question from the
shipped library's shortlist and the generated fallback), so Jev and Mica are asked the same
state, criteria, order and ids. The file's sha256 is pinned in choice.CORPORA: a rebuilt or edited
corpus is a new version, never the same one tuned after its scores were seen.
"""

import json
import random

from studio.comic import choice
from studio.comic import layouts as L

VERSION = "v1"
SEED = 12
COUNT = 200
# Panels per page: most pages hold 3–6, as manga pages do; 1 and 8 are the edges.
PANELS = {1: 8, 2: 18, 3: 28, 4: 34, 5: 34, 6: 32, 7: 24, 8: 22}
KINDS = {"dialogue": 50, "action": 50, "quiet": 30, "reveal": 40, "against": 30}
HOOKS = [
    "문이 열리고 낯선 그림자가 들어온다", "그녀가 뒤돌아보는 순간 편지가 떨어진다", "전화벨이 울린다, 발신자는 죽은 형이다",
    "칼끝이 멈춘 곳에 익숙한 얼굴이 있다", "창밖으로 거대한 날개가 지나간다", "시계탑이 열세 번 울린다",
    "그가 가면을 벗는다", "교실 문 앞에 전학생이 서 있다", "지하철이 멈추고 불이 꺼진다", "마지막 한 장의 사진이 뒤집힌다",
    "빗속에서 누군가 이름을 부른다", "봉인된 상자에서 빛이 새어 나온다", "동생의 손에 피 묻은 열쇠가 들려 있다",
    "무대 조명이 꺼지고 관객석이 텅 비었다", "적의 깃발이 언덕 위로 올라온다", "그녀가 처음으로 웃는다",
    "편의점 거울 속 내가 먼저 움직인다", "경기 종료 1초 전, 공이 떠오른다", "주인공의 휴대폰에 내일 날짜의 뉴스가 뜬다",
    "고양이가 사람 말로 대답한다",
]  # fmt: skip
HINTS = [
    "고백 장면을 가장 크게", "폭발 순간이 페이지의 중심", "침묵, 마지막 칸을 길게", "첫 칸에서 장소를 넓게 보여 준다",
    "두 사람의 눈빛 교환을 나란히", "추격의 속도감을 세로로", "반전은 마지막 칸에", "대사가 많은 설명 장면, 칸을 고르게",
    "주먹이 닿는 순간을 크게", "회상 장면은 작게 이어서", "",
]  # fmt: skip
ACTIONS = {
    "dialogue": ["sitting, cafe, holding cup", "looking at another, talking", "hand on own chest", "smile, blush",
                 "arms crossed, frown", "leaning forward, table", "phone, holding phone", "pointing, surprised"],
    "action": ["running, motion lines", "jumping, midair", "punching, impact", "sword, slashing", "explosion, debris",
               "falling, wind", "kick, dynamic pose", "car, speed lines, road"],
    "quiet": ["window, rain, looking outside", "cityscape, night, street lights", "classroom, empty room", "sky, clouds, rooftop",
              "tea, steam, still life", "walking, back view, sunset"],
}  # fmt: skip
SHOTS = {
    "dialogue": ["bust", "close_up", "bust", "cowboy"],
    "action": ["wide", "full_body", "cowboy", "full_body", "close_up"],
    "quiet": ["wide", "wide", "full_body", "close_up"],
}
ANGLES = ["eye_level", "eye_level", "eye_level", "above", "below", "dutch", None]


def lines(rng, kind: str) -> list[int]:
    if kind == "dialogue":
        return [rng.randint(6, 40) for _ in range(rng.choice([1, 2, 2, 3]))]
    if kind == "action":
        return [rng.randint(2, 8) for _ in range(rng.choice([0, 0, 1]))]
    return [rng.randint(4, 24) for _ in range(rng.choice([0, 1, 1]))]


def page(rng, n: int, kind: str, side: str) -> tuple[dict, dict]:
    """(want, intent) as layouts.intent and choice.page_intent give them for a written page."""
    base = kind if kind in SHOTS else rng.choice(list(SHOTS))
    panels = []
    for i in range(n):
        ls = lines(rng, base)
        panels.append({"panel": i + 1, "shot": rng.choice(SHOTS[base]), "angle": rng.choice(ANGLES),
                       "action": rng.choice(ACTIONS[base]), "line_lengths": ls, "emphasis": round(rng.uniform(0.3, 0.6), 2)})  # fmt: skip
    peak = rng.randrange(n)
    panels[peak]["emphasis"] = round(rng.uniform(0.85, 1.0), 2)
    hook = hint = None
    if kind == "reveal":
        hook = rng.choice(HOOKS)
        panels[-1]["emphasis"] = round(rng.uniform(0.8, 1.0), 2)
    elif rng.random() < 0.3:
        hook = rng.choice(HOOKS)
    if kind == "against":
        # Written against what a page's frames can give: a tiny close-up carrying every line, a
        # crowded wide shot marked as the peak, and a hint that asks for the opposite.
        for p in panels:
            p["shot"], p["line_lengths"], p["emphasis"] = "close_up", [rng.randint(30, 40) for _ in range(3)], 0.2
        panels[peak] |= {"shot": "wide", "line_lengths": [], "emphasis": 1.0, "action": "crowd, battlefield, from above"}
        hint = rng.choice(["모든 칸을 같은 크기로", "첫 칸 하나로 페이지 전체를", "대사 칸을 가장 크게"])
    elif rng.random() < 0.6:
        hint = rng.choice(HINTS) or None
    intent = {"side": side, "turn_hook": hook, "emphasis_hint": hint, "panels": panels}
    want = {"count": n, "shots": [p["shot"] for p in panels], "lines": [len(p["line_lengths"]) for p in panels],
            "emphasis": [p["emphasis"] for p in panels]}  # fmt: skip
    return want, intent


def main() -> None:
    rng = random.Random(SEED)
    lib = L.library()
    counts = [n for n, k in PANELS.items() for _ in range(k)]
    kinds = [k for k, m in KINDS.items() for _ in range(m)]
    assert len(counts) == len(kinds) == COUNT
    rng.shuffle(counts)
    rng.shuffle(kinds)
    items = []
    for i, (n, kind) in enumerate(zip(counts, kinds)):
        want, intent = page(rng, n, kind, "left" if i % 2 == 0 else "right")
        found, _ = L.shortlist(lib, want)
        if not found:
            raise SystemExit(f"item {i + 1}: no library layout for {n} panels")
        q = choice.question(intent, found, L.fallback(want), choice.input_hash(want, intent, lib.manifest_hash))
        items.append({"id": f"c{i + 1:03d}", "kind": kind, "panels": n, "question": q})
    corpus = {"id": VERSION, "count": COUNT, "seed": SEED, "question_version": choice.VERSION,
              "rank_version": L.RANK_VERSION, "library": lib.manifest_hash, "items": items}  # fmt: skip
    path = choice.CORPUS_DIR / f"corpus-{VERSION}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(corpus, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    tmp.replace(path)
    print(f"{path}: {COUNT} items, sha256 {choice.file_hash(path)}; levels "
          f"{sorted({it['question']['level'] for it in items})}, max {max(it['question']['tokens'] for it in items)} est. tokens")  # fmt: skip


if __name__ == "__main__":
    main()
