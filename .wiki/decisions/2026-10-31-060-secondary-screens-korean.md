---
scope: project
severity: contract
triggers: ["화면", "vision", "프레임", "스크린", "캡처", "공유"]
domain: vision
title: "The Settings, Model, LoRA, and Character screens have been changed to Korean, and the truncated text and overflowing fields have been fixed."
pr: 60
merged: 2026-10-31
branch: "secondary-screens-korean"
---

# The Settings, Model, LoRA, and Character screens have been changed to Korean, and the truncated text and overflowing fields have been fixed.

What. The descriptions for each setting item have been changed to Korean. Since these descriptions are sent by the backend, they were changed in the backend's variable table. The rejection reasons that appear below the line when an incorrect value is entered have also been changed to Korean. The variable name that appeared before the reason was removed from the screen because it overlapped with the start of the line. - Location: `backend/studio/settings.py`, `frontend/src/Settings.tsx` - The value field on the settings screen has been widened to 480 pixels. Long local model names that were truncated in the selection box are now...

Why. These are the Settings, Model, LoRA, and Character screens at the top of the studio. Settings is the screen for changing values read by the backend (memory usage, external service keys, etc.). Model shows whether the model files used by the program exist. LoRA is the screen for selecting small additional model files that add art styles or characters, and Character is the screen where tags, LoRA, and reference images are bundled and inserted as a single chip for generation. The main screen was changed to Korean in a previous task, but these four screens remained in English. Long model names were truncated in the selection box, and LoRA chips overflowed outside the window in the character edit window.

Source. PR #60 · `secondary-screens-korean`
