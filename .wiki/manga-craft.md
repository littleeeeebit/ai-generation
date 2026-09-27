---
scope: project
severity: contract
triggers: ["(?i)layout|레이아웃|panel|패널|コマ|컷|칸|gutter|間白|여백|balloon|bubble|말풍선|フキダシ|吹き出し|reading order|읽는 순서|읽기 순서|시선|視線|eye.?(path|guid)|page split|페이지 분할|ネーム|네임|spread|見開き|bleed|断ち切り|タチキリ|manga|만화|漫画|comic|코믹|자연스러|natural|slop"]
repeat: rule
slots: []
reads: [docs/knowledge/manga-craft.md]
sources: [docs/knowledge/manga-craft.md#sources]
links: ["drive-the-frontend"]
---

# A page must read as natural manga, not merely be valid

Rule. Whenever code builds, ranks or judges a page's layout, panel sizes or shapes, balloon
placement or reading order, judge it against `docs/knowledge/manga-craft.md`, not only against
geometry (no overlap, inside the page). Right to left, then down. A page is tiers: the gutter
between tiers is straight across the page and about twice the gutter between panels in a tier,
and in-tier gutters do not line up from tier to tier. Every panel has exactly one obvious next
panel. A tall panel beside a stack sends the reader down the stack first. About 5 panels, 8 at
most, with one clearly dominant panel; importance shows as width, the peak spanning a tier.
Shaped panels and bleed are accents, never at the spine, with text inside the safe area.
Balloons set the eye path: within a panel each balloon sits upper right of the next, near its
speaker and off faces, and balloons of non-consecutive panels never sit side by side. The last
panel leads left, into the turn. Report what a page breaks, with the rule's evidence strength.

## Why

The phase 10 live check (2026-09-27) passed every numeric test while the exported page looked
wrong to the user. The library template's outer edges were ragged, gutters were equal both ways,
and the ranking had no notion of tier structure. The user asked for domain knowledge that
judges whether a layout is natural, loaded without having to ask for it. The rules come from
Shogakukan's and Jump's editorial training, working artists' guides, Cohn's reading-order
experiments, Cao et al.'s manga layout and composition models, Omori's eye tracking and
Manga109's statistics.

## What goes wrong

A layout that is only valid reads as generated: the reader hesitates at a junction, skips a
panel, or sees a flat grid with no beat. A check that measures overlap and margins alone
reports it as passing.
