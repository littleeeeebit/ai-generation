---
scope: project
severity: contract
triggers: ["대화\\s*(모델|프롬프트|응답|생성)", "응답\\s*(정책|수리|스키마)", "페르소나", "말투", "gemini", "openai"]
domain: dialogue
title: "You can choose DeepSeek in addition to Gemini as an external AI for writing, and DeepSeek is the default for image tag expansion."
pr: 48
merged: 2026-10-28
branch: "deepseek-flash-provider"
---

# You can choose DeepSeek in addition to Gemini as an external AI for writing, and DeepSeek is the default for image tag expansion.

What. I attached DeepSeek as a second external model alongside Gemini. Requests are sent to DeepSeek's own server as a flash model, and the connection object is created once upon first use and reused until the server shuts down. DeepSeek rejected the method of pre-defining the structure of the answer (HTTP 400 in actual calls). Therefore, I include the desired shape of the answer in the instructions, and if the returned answer is checked and found to be incorrect, I ask again once using the existing retry mechanism. …

Why. This studio sends ideas written by the user in a single line to an external AI language model to receive text. The received text consists of a list of tags for images (tag expansion), action descriptions for videos, and comic plots, page divisions, and panel scripts. Until now, the only model available beyond the internet was Gemini, and otherwise, there were only local models running on this PC. Because it relied solely on Gemini, there was no way to switch to another external model if Gemini quietly blocked an idea.

Source. PR #48 · `deepseek-flash-provider`
