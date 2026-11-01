---
scope: project
severity: preference
triggers: []
domain: ''
title: "For every image created from an idea, it shows whether the requested tags actually appeared in the picture."
pr: 50
merged: 2026-10-28
branch: "tag-adherence"
---

# For every image created from an idea, it shows whether the requested tags actually appeared in the picture.

What. Images created by expanding ideas record both the requested general tags and character tag lists in the picture. When black-and-white manga panels are converted to black and white, the removed color tags are also removed from this list. - Location: `anima_base.py`'s `requested`, `comic.py` - When saving tags attached by the tagger, they are compared with the request list. For each requested tag, it is classified as found, missed, or not counted because the tagger cannot originally produce the word, and is left in the image record. ...

Why. In the studio, a one-line idea is expanded by an external AI into an image tag list, and the picture is drawn using those tags. Once the picture is saved, an image tagger (a model that looks at the picture and reads tags, PixAI) attaches tags to be used for gallery search. Until now, it was impossible to know if the requested tags actually appeared in the picture. Since one had to judge only by eye whether the expanded tags were reflected in the picture, there was no way to count which AI provider or which tags are frequently ignored.

Source. PR #50 · `tag-adherence`
