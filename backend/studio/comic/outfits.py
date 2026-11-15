"""Scoped wardrobe tags: replace clothes without replacing the person wearing them."""

from studio.engine.tags import TOKEN
from studio.pipelines.cast import BODY, CLOTHING, DROP

MAX_TAGS = 200


def clothing(tag: str) -> bool:
    return bool(set(TOKEN.findall(tag.lower())) & CLOTHING)


def validate(value: str) -> str:
    from studio.comic.prompts import _group, _pieces, split

    value = value.strip()
    parts = split(value)
    if not parts:
        raise ValueError('an outfit needs garment tags')
    _pieces(value)  # Reject unbalanced weighted syntax before any sampling request.
    for part in parts:
        if group := _group(part):
            validate(group[0])
            continue
        words = set(TOKEN.findall(part.lower()))
        # Hair accessories are wardrobe; hair itself and all other body traits are not.
        body = words & BODY - ({'hair'} if words & {'ornament', 'ribbon', 'bow', 'hairband', 'hairclip'} else set())
        if not clothing(part) or body or words & (DROP - {'open', 'closed'}):
            raise ValueError('outfits contain garment/accessory tags, without identity, pose or expression tags')
    return value


def wearing(tags: str, outfit: str | None) -> str:
    """None keeps sheet clothes; an explicit outfit replaces all of that person's wardrobe."""
    from studio.comic.prompts import _group, join, split

    if outfit is None:
        return tags
    kept = []
    for part in split(tags):
        if group := _group(part):
            if body := wearing(group[0], ''):
                kept.append(f'({body}{group[1]})')
        elif not clothing(part):
            kept.append(part)
    return join(', '.join(kept), outfit)
