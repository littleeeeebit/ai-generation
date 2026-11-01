---
scope: project
severity: preference
triggers: []
domain: ''
title: "Export and re-import comic episodes as PDF, CBZ, or layered bundles."
pr: 45
merged: 2026-10-27
branch: "comic-phase22-exports"
---

# Export and re-import comic episodes as PDF, CBZ, or layered bundles.

What. Before exporting, display items that need to be blocked or checked first. Block if panel art is missing or post-processing like color matching is incomplete. For items that can be exported as-is, such as speech bubbles without tails, the user must select 'Export Anyway' to proceed, and such items are recorded in the result file list. - Location: `export.py`'s `preflight`, `ExportPanel. …

Why. Until now, episodes completed in the comic editor could only be exported as PNG images page by page. With this change, you can also export files for reading like a book (PDF, CBZ for comic viewers) and layered bundles that can be reopened and edited later. A layered bundle is a ZIP file containing page documents, all layers of panel art, and fonts. There was no way to read completed episodes like a book or reopen and edit them elsewhere. Page images alone did not allow for re-editing panel art and text.

Source. PR #45 · `comic-phase22-exports`
