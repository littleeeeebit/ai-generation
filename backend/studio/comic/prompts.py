"""A panel's render request resolved from the episode: its prompt and LoRAs (phase 4).

Tags join in layers: the panel's own prompt (an accepted panel script writes its action,
composition and visual tags there), its shot size and camera angle (phase 7, SHOTS and ANGLES),
then each lead's tags in lead order, the extras' (phase 7), the location's, the scene's lighting
and time of day. A tag a layer before already holds is left out, so each appears once; the panel's prompt is
kept as typed, weights and schedules included, and a later layer is cut only at top-level commas,
so a weighted group stays whole. LoRAs join in the same order: the panel's own (none yet), the
leads', the location's; a name already there keeps the earlier strengths.

The sheets are the episode's copies (models.Script.sheets), so a live sheet edited or deleted
after binding changes no render until the episode refreshes it. The request this makes carries
no `characters`: the queue must not add the same tags again.
"""

import hashlib
import json
from dataclasses import dataclass

from studio.comic.models import Extra, Panel, Scene, Script, Sheet
from studio.engine import tags
from studio.pipelines import cast


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def sheet(row) -> Sheet:
    """A store.Character or store.Location row as the episode keeps it: its tags and its Anima
    LoRAs (a sheet with none for Anima brings none)."""
    t, loras = cast.clean(row.tags), list((row.loras or {}).get("anima", []))
    return Sheet(id=row.id, name=row.name, tags=t, loras=loras, hash=digest({"tags": t, "loras": loras}))


def split(text: str) -> list[str]:
    """The comma-separated tags of `text` at the top level: `(a, b:1.2)` and `\\(` stay whole."""
    out, cur, depth, escaped = [], "", 0, False
    for ch in text:
        if escaped:
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif ch == "," and depth == 0:
            out.append(cur)
            cur = ""
            continue
        cur += ch
    out.append(cur)
    return [t.strip() for t in out if t.strip()]


def join(first: str, *layers: str) -> str:
    """`first` as typed, then each later layer's tags not already there (tags.normalise decides
    "the same": case, and spaces against underscores)."""
    seen = {tags.normalise(t) for t in split(first)}
    added = []
    for layer in layers:
        for t in split(layer):
            if (k := tags.normalise(t)) not in seen:
                seen.add(k)
                added.append(t)
    if not added:
        return first  # a panel with nothing bound renders (and hashes) exactly as before phase 4
    head = cast.clean(first)
    return ", ".join([head, *added] if head else added)


def merge(*groups: list[dict]) -> list[dict]:
    """LoRA refs in precedence order; an exact name already taken keeps the earlier ref."""
    out, have = [], set()
    for group in groups:
        for ref in group:
            if ref["name"] not in have:
                have.add(ref["name"])
                out.append(ref)
    return out


# The panel script's closed camera fields as Danbooru tags, one place to maintain them. Eye level
# is the default view and adds nothing.
SHOTS = {"close_up": "close-up", "bust": "upper body", "cowboy": "cowboy shot", "full_body": "full body", "wide": "wide shot"}
ANGLES = {"eye_level": "", "above": "from above", "below": "from below", "dutch": "dutch angle"}


@dataclass
class Resolved:
    prompt: str
    loras: list[dict]
    leads: list[Sheet]
    location: Sheet | None
    scene: Scene | None
    extras: list[Extra]


class Unbound(ValueError):
    """A panel names a scene or a sheet the episode does not hold."""


def resolve(p: Panel, sc: Script) -> Resolved:
    scene = None
    if p.scene_id is not None:
        scene = next((s for s in sc.scenes if s.id == p.scene_id), None)
        if scene is None:
            raise Unbound(f"panel {p.order + 1} names a scene the episode does not have")
    leads = []
    for id in p.leads:
        if id not in sc.sheets.characters:
            raise Unbound(f"panel {p.order + 1}: character #{id} is not bound to the episode")
        leads.append(sc.sheets.characters[id])
    held = {e.id: e for e in sc.extras}
    extras = []
    for id in p.extras:
        if id not in held:
            raise Unbound(f"panel {p.order + 1} names an extra the episode does not have")
        extras.append(held[id])
    location = None
    if scene is not None and scene.location_id is not None:
        location = sc.sheets.locations.get(scene.location_id)
        if location is None:
            raise Unbound(f"location #{scene.location_id} is not bound to the episode")
    camera = ", ".join(t for t in (SHOTS.get(p.shot or ""), ANGLES.get(p.angle or "")) if t)
    layers = [camera, *(s.tags for s in leads), *(e.tags for e in extras), location.tags if location else ""]
    if scene is not None:
        layers += [scene.lighting_tags, scene.time_tags]
    loras = merge(*(s.loras for s in leads), location.loras if location else [])
    return Resolved(join(p.prompt, *layers), loras, leads, location, scene, extras)
