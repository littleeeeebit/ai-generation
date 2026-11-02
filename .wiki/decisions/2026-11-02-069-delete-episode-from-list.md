---
scope: project
severity: preference
triggers: []
domain: ''
title: "Delete episodes from the comic list and prevent deletion while running."
pr: 69
merged: 2026-11-02
branch: "delete-episode-from-list"
---

# Delete episodes from the comic list and prevent deletion while running.

What. Added a delete button to each episode card. After confirming the title and the warning that it cannot be undone, the card disappears without a refresh upon deletion; if the confirmation window is canceled, no deletion request is sent. - Location: `frontend/src/Comics.tsx`'s `EpisodeCard` - If any of the individual generation tasks, end-to-end automated production, or file export are running, the server rejects the deletion. The screen leaves the card in place and displays the reason for rejection in Korean. …

Why. On the comic screen, create episodes consisting of multiple pages, generate scripts and images, and export them as files. Clicking a card in the list opens the corresponding episode for editing. This allows for cleaning up unnecessary episodes from the list while preventing the risk of the target episode disappearing while a task is saving its results. Confirming the title before irreversible deletion reduces the chance of deleting the wrong target.

Source. PR #69 · `delete-episode-from-list`
