---
scope: project
severity: contract
triggers: ["(?s).+"]
slots: []
sources: []
sources_withheld: true
links: []
---

# Never run ComfyUI; look at the structure of the user's tools, never at what they made

Rule. Never run ComfyUI, in any form, for any reason: no `main.py`, no
`run_nvidia_gpu.bat`, nothing run with its embedded Python (library-only
scripts such as `tools/comfy_reference.py` included, until the user says
otherwise), and no file
created, linked, moved or deleted anywhere under `C:\ComfyUI_windows_portable`.
An answer to an option question, a plan's check list or "the parity needs it"
is not permission; a check that needs a running ComfyUI is dropped, or handed
to the user as a command. In ComfyUI and everything around it, read structure only: folder
names, file names of models, and the code of ComfyUI and its custom nodes.
Never open records, logs, images or LoRA metadata, and never read TIPO at all.
This holds for every task in this repository, including planning and research.
It is a mandatory instruction from the user (2026-09-25) and it does not lapse.

## What is closed

| Closed | Where it lives, as far as known |
| --- | --- |
| TIPO, in any form | Its custom-node folder in `custom_nodes/`, `models/kgen/`, its repositories, model cards and papers. Do not propose it either |
| Images | ComfyUI `output/`, `input/`, `temp/`; this app's `outputs/`; `docs/plans/studio/assets/`; any PNG, JPG or WebP the user made, and the metadata embedded in them |
| Records | ComfyUI `user/` (workflows, settings, queue history), the `/history` and `/queue` APIs of a running ComfyUI, this app's `studio.db` rows (prompts live in `request_json`) |
| Logs | Every `*.log`, ComfyUI's console output, Ollama's server log, and tool output that echoes any of them |
| Secrets | `.env` at the repository root. `.env.example` (names only) is open |
| LoRA metadata | The safetensors header of any file in `models/loras` (`ss_tag_frequency`, trained tags, dataset names), and `GET /loras` against the real folder, which returns it |

Open: directory listings outside the closed places above, model file names,
custom-node source code, ComfyUI core source, `requirements.txt` and
`pyproject.toml` files. A closed folder is not listed either — file names there
can carry prompts.

## How work still gets verified

- Tests run on synthetic data in temp dirs — synthetic safetensors headers,
  synthetic prompts, fake pipelines. That is already how the suite is built.
- A live check reports what the API says about the run: status, size, counts,
  timings. The prompts and ideas in it are ones the agent wrote for the check.
- Images the agent generated from its own prompts are open to it (user,
  2026-09-25: they are not the user's privacy). Look at them and judge the
  result before handing it over, in a grid with the prompt and the masked area
  drawn in (`tools/contact_sheet.py`). Closed stays closed: an image the user
  made, or a gallery that holds them, is never opened or screenshotted — when
  a check needs a browser, point the app at a scratch data dir.
- When a check would need something closed, stop and ask the user to run it
  and report the number, rather than reading it.

## Why

Personal privacy. What the user generates, prompts, trains and logs is
theirs; an agent that reads it to "understand the setup" has already leaked it
into a transcript.

The rule limits what the agent looks at, not what the repository holds. The
program itself reads LoRA headers and stores prompts, which is its job, and
records already written — the phase 2 outcome included — stay exactly as they
are. Do not remove, rewrite or redact them to "clean up"; that would need
reading them, and the user wants them kept.

## What goes wrong

On 2026-09-25 (phase 5) the agent hardlinked a weight into ComfyUI's
`models/model_patches` and started ComfyUI for an inpainting image pair,
taking an option the user had picked as leave to. The user stopped it and
made the ban above the first line of this page. Our own measurements replaced
the pair; nothing in the phase needed ComfyUI to run.

A single `cat`, a listing of an output folder, or a header dump puts
private content into a session log, a PR body or a plan, where it cannot be
taken back.
