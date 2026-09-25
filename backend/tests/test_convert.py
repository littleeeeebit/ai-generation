import importlib.util
import json
import struct
import subprocess
import sys

import pytest
from studio.engine.registry import check_modular_index
from studio.settings import REPO_ROOT

spec = importlib.util.spec_from_file_location(
    "convert_anima29b", REPO_ROOT / "tools" / "convert_anima29b.py"
)
convert = importlib.util.module_from_spec(spec)
spec.loader.exec_module(convert)


def write_header(path, blocks, adapter_blocks=6):
    keys = [f"net.blocks.{i}.self_attn.q_proj.weight" for i in range(blocks)]
    keys += [
        f"net.llm_adapter.blocks.{i}.self_attn.q_proj.weight"
        for i in range(adapter_blocks)
    ]
    header = json.dumps(
        {k: {"dtype": "BF16", "shape": [1], "data_offsets": [0, 2]} for k in keys}
    ).encode()
    path.write_bytes(struct.pack("<Q", len(header)) + header + b"\0\0")


def test_39_block_checkpoint_is_refused(tmp_path):
    write_header(tmp_path / "ok.safetensors", 40)
    convert.check_header(tmp_path / "ok.safetensors")
    write_header(tmp_path / "bad.safetensors", 39)
    with pytest.raises(SystemExit, match="found 39"):
        convert.check_header(tmp_path / "bad.safetensors")


def test_moved_model_folder_names_the_fix(tmp_path):
    entry = lambda p: [
        "diffusers",
        "X",
        {"pretrained_model_name_or_path": str(p), "subfolder": "vae"},
    ]
    (tmp_path / "modular_model_index.json").write_text(
        json.dumps({"_class_name": "P", "vae": entry(tmp_path)})
    )
    check_modular_index(tmp_path)
    (tmp_path / "modular_model_index.json").write_text(
        json.dumps({"vae": entry("C:/old/place")})
    )
    with pytest.raises(RuntimeError, match="--force"):
        check_modular_index(tmp_path)


@pytest.mark.skipif(sys.platform != "win32", reason="directory junctions are Windows")
def test_a_junction_to_the_model_folder_is_the_same_folder(tmp_path):
    real, link = tmp_path / "real", tmp_path / "link"
    real.mkdir()
    entry = ["diffusers", "X", {"pretrained_model_name_or_path": str(real), "subfolder": "vae"}]
    (real / "modular_model_index.json").write_text(json.dumps({"vae": entry}))
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(real)], check=True, capture_output=True)
    check_modular_index(link)  # a data dir sharing models/ through a junction
