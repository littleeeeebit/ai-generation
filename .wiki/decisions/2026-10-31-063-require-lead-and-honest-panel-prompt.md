---
scope: project
severity: contract
triggers: ["대화\\s*(모델|프롬프트|응답|생성)", "응답\\s*(정책|수리|스키마)", "페르소나", "말투", "gemini", "openai"]
domain: dialogue
title: "Comic episodes with no characters selected do not generate scripts."
pr: 63
merged: 2026-10-31
branch: "require-lead-and-honest-panel-prompt"
---

# Comic episodes with no characters selected do not generate scripts.

What. If you ask to create a story flow without selecting any characters, the server will refuse. If there are no characters in an already saved story flow, it will not create page splits or panel scripts, and it will also refuse to finalize that flow. The refusal message has been unified to 'Select one or more characters: Without a character sheet, you cannot draw the same person in every panel.' - Location: `service.py`'s `start_script`, `service.py`'s `_accept_script`, `service. …

Why. A comic episode begins with a single line of situation written by the user and the selected characters (character sheets). The language model writes the story flow, page splits, and panel scripts in sequence, and draws the characters with the same appearance in each panel. A panel script describes who appears and what they say in each panel. Even in episodes without characters, the instructions told the model to use the character numbers from the list. Therefore, the model invented non-existent numbers, and even when sent again to be corrected, it received the same instructions and failed again. Since the same state could be reached with a manually written story flow, both the input stage and the instructions were blocked.

Source. PR #63 · `require-lead-and-honest-panel-prompt`
