---
scope: project
severity: contract
triggers: ["화면", "vision", "프레임", "스크린", "캡처", "공유"]
domain: vision
title: "Create a lead in the comic editing screen, modify their appearance, and connect them directly to the script."
pr: 71
merged: 2026-11-02
branch: "cast-stage-before-situation"
---

# Create a lead in the comic editing screen, modify their appearance, and connect them directly to the script.

What. Place an area for preparing characters above the situation input field. Create up to 8 people by gender, number of people, and name; candidates and selection results are saved to the episode and maintained even when reopened. - Location: `frontend/src/comic/EpisodeEditor.tsx`, `frontend/src/comic/CastPanel.tsx`, `backend/studio/comic/cast_stage.py`'s `write` - You can create and select 1 to 8 candidate drawings for each character. …

Why. Comic production creates scripts and cuts based on situation descriptions and character sheets. A character sheet is a record containing drawings and appearance descriptions used as a reference when drawing the same character in multiple cuts. Starting without a character sheet blocked script generation, forcing first-time users to leave the editing screen. While maintaining the restriction that prevents creating a script without characters, allow character preparation to be completed on the same screen.

Source. PR #71 · `cast-stage-before-situation`
