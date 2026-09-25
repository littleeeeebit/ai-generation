"""SeedVR2's own CLI, run from its fetched code:

    python -m studio.pipelines.seedvr2_cli <code dir> <inference_cli.py arguments>

One change to it: the weight download and SHA-256 check is off. That step writes a validation
cache into the weights folder and deletes a weight whose hash differs, and the weights are read
in place from a folder this program must not write to (ComfyUI's, for now). The pipeline checks
that both files exist before it spawns this.
"""

import sys
from pathlib import Path

code = Path(sys.argv.pop(1))
if not (code / "inference_cli.py").is_file():
    sys.exit(f"SeedVR2 code not found in {code}; run `python tools/fetch_models.py seedvr2-code`")
sys.path.insert(0, str(code))

import inference_cli  # reads sys.argv at import (its --cuda_device pre-parse)

inference_cli.download_weight = lambda **_: True
inference_cli.main()
