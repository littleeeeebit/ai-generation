---
scope: project
severity: preference
triggers: []
domain: ''
title: "Anima image generation speed improved from 19.8 seconds to 17.1 seconds, and the end-skipping ratio can now be selected."
pr: 55
merged: 2026-10-30
branch: "speed-cfg-tail-truncation"
---

# Anima image generation speed improved from 19.8 seconds to 17.1 seconds, and the end-skipping ratio can now be selected.

What. Added a 'CFG end' value (0.5~1.0) to image requests. Only up to this ratio of total steps is calculated twice, and subsequent steps are calculated once with the prompt. The default value for new requests is 0.6. - Location: `anima_base.py`'s `CFG_END`, `anima_base.py`'s `AnimaRequest`, `anima_base.py`'s `AnimaPipeline` - Old requests without this value are read using the existing method of calculating all steps twice. …

Why. The studio's image window and comic panel drawing are created by refining images over 30 steps using the Anima model. The model is run twice at each step. It is run once with the prompt and once without, and the difference between the two is amplified to make the image follow the prompt better. This method is called CFG, and most of the time spent per step is due to these two calculations. The final steps are for refining details, where calculating twice barely changes the image but takes twice as long.

Source. PR #55 · `speed-cfg-tail-truncation`
