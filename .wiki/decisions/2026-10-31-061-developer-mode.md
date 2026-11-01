---
scope: project
severity: contract
triggers: ["화면", "vision", "프레임", "스크린", "캡처", "공유"]
domain: vision
title: "The pose benchmark and layout comparison screens have been moved behind the 'Developer' switch in the header."
pr: 61
merged: 2026-10-31
branch: "developer-mode"
---

# The pose benchmark and layout comparison screens have been moved behind the 'Developer' switch in the header.

What. A 'Developer' switch has been placed at the far right of the header at the top of the screen. When turned off, the usual menus (Gallery, Manga, Character, LoRA, Model, Settings) are visible; when turned on, only the two menus, Pose Benchmark and Layout Comparison, are visible. These two menu lists are just two fixed lists, and there is no separate mechanism to check at runtime which screen belongs to which side. - Location: `views.ts`'s `NORMAL_VIEWS`, `DEVELOPER_VIEWS`, `App. …

Why. In the manga screen, two measurement screens were mixed in among the tabs for creating images. One is the Pose Benchmark, which scores tools that read the poses of characters in images from 120 images where the correct answers were marked by hand. The other is the Layout Comparison, which compares the answers from an external service (Jev) that selects page panel layouts with the model (Mica) running on this computer to decide which one to use as the default. Measurement screens that people creating images and manga would have no use for were mixed in between the work tabs, and those two screens remained in English.

Source. PR #61 · `developer-mode`
