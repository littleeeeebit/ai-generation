"""Check job 309's saved reference against the pinned graph at the native encoder inputs."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image
import torch
from accelerate import init_empty_weights
from diffusers import QwenImage21Pipeline
from transformers import Qwen2Tokenizer, Qwen3VLConfig, Qwen3VLForConditionalGeneration, Qwen3VLProcessor

from trace_panorama_denoising import FILES, MANIFEST, OUT, PREVIOUS
from studio.engine import qwen21
import lab


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check(tokenizer_dir):
    graph = lab.LAB / "upstream/panorama-stickers@6db991a7ef07/example_workflows/qwen-image-2.1-360-erp-outpaint.json"
    assert digest(graph) == "7cef71ecc3c568ef8a18f97803e84f5ff43d7c07790a7bb834ba1aaa752d1ee4"
    tokenizer_files = {
        "merges.txt": "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5",
        "tokenizer_config.json": "49292bd4a58a43382bf01311bc3ed7a151a7f16fe07d155e900ea1af281555db",
        "vocab.json": "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910",
    }
    assert {p.name: digest(p) for p in tokenizer_dir.iterdir() if p.is_file()} == tokenizer_files
    workflow = json.loads(graph.read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in workflow["nodes"]}
    links = {tuple(link[1:5]) for link in workflow["links"]}
    assert {(83, 1, 64, 1), (83, 1, 76, 0), (76, 0, 62, 0), (76, 1, 62, 1), (62, 0, 3, 3)} <= links
    assert nodes[83]["outputs"][1]["name"] == "first_frame" and nodes[64]["widgets_values"][-1] == 0
    previous = json.loads(PREVIOUS.read_text(encoding="utf-8"))
    source = FILES / previous["source_file"]
    assert digest(source) == previous["reference_sha256"]
    prompt = lab.load_manifest(MANIFEST)["workloads"]["station-outpaint"]["request"]["prompt"]
    with Image.open(source) as im:
        image = im.convert("RGBA")
    assert image.size == (2880, 1440) and image.getchannel("A").getextrema() == (255, 255)
    folder = lab.DATA / "models" / qwen21.FOLDER
    processor = Qwen3VLProcessor.from_pretrained(folder / "processor", local_files_only=True)
    config = Qwen3VLConfig.from_pretrained(folder / "text_encoder", local_files_only=True)
    with init_empty_weights():
        encoder = Qwen3VLForConditionalGeneration(config)
    pipe = QwenImage21Pipeline(None, None, encoder, processor, None)
    inputs = {}

    class ReachedEncoder(Exception):
        """The probe stops before evaluating any weights."""

    def capture(_, args, kwargs):
        inputs.update(kwargs)
        raise ReachedEncoder

    handle = encoder.register_forward_pre_hook(capture, with_kwargs=True)
    try:
        pipe.encode_prompt(prompt, [image], device=torch.device("cpu"))
    except ReachedEncoder:
        pass
    finally:
        handle.remove()
    ids = inputs["input_ids"][0]
    grid = inputs["image_grid_thw"]
    t, h, w = grid[0].tolist()
    assert (t, h, w) == (1, 90, 180)
    # Undo temporal duplication, 16px patching and 2x2 merge ordering to compare every RGB pixel.
    patch = inputs["pixel_values"].reshape(h//2, w//2, 2, 2, 3, 2, 16, 16)
    assert torch.equal(patch[..., 0, :, :], patch[..., 1, :, :])
    rgb = patch[..., 0, :, :].permute(0, 2, 5, 1, 3, 6, 4).reshape(image.height, image.width, 3)
    expected = torch.from_numpy(np.array(image)).float() / 255 * 2 - 1
    vision_error = float((rgb - expected[..., :3]).abs().max())
    vae = pipe.image_processor.preprocess(image, height=image.height, width=image.width)
    vae_error = float((vae[0].permute(1, 2, 0) - expected).abs().max())
    assert max(vision_error, vae_error) < 1e-6

    ref_tokenizer = Qwen2Tokenizer.from_pretrained(tokenizer_dir, local_files_only=True)
    wrapped = ("<|im_start|>system\nComprehend and analyze the provided prompt.<|im_end|>\n"
               "<|im_start|>user\n<image1><|vision_start|><|image_pad|><|vision_end|>"
               + prompt + "<|im_end|>\n<|im_start|>assistant\n")
    reference = ref_tokenizer.encode(wrapped, add_special_tokens=False)
    first = reference.index(151655)
    count = h * w // 4
    expanded = reference[:first] + [151655] * count + reference[first+1:]
    assert ids.tolist() == expanded and inputs["attention_mask"].all()
    system = reference.index(151644, 1)
    assert system == pipe._drop_idx
    positions, _ = encoder.model.get_rope_index(ids[None], inputs["mm_token_type_ids"], grid)
    # Text advances by one. The reference occupies a single time at a rectangular spatial grid.
    rows, cols = torch.meshgrid(torch.arange(h//2), torch.arange(w//2), indexing="ij")
    image_pos = torch.stack([torch.zeros_like(rows), rows, cols]).reshape(3,-1) + first
    tail = torch.arange(len(expanded)-first-count) + first + max(h,w)//2
    expected_pos = torch.cat([torch.arange(first).expand(3,-1), image_pos, tail.expand(3,-1)], dim=1)
    assert torch.equal(positions[:,0], expected_pos)
    return dict(graph_sha256=digest(graph), source_sha256=digest(source), grid_thw=[t,h,w],
                upstream_tokenizer_files=tokenizer_files,
                vision_max_abs_error=vision_error, vae_max_abs_error=vae_error,
                native_text_input_ids=len(ids), mismatched_input_ids=0, system_tokens_removed=system,
                retained_text_tokens=len(reference)-system-1, image_slot_after_text_tokens=first-system,
                vision_slots=count, latent_reference_tokens=count*4, target_tokens=16200,
                mismatched_language_model_positions=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tokenizer_dir", type=Path, help="qwen25_tokenizer files from the lab's reference ComfyUI revision")
    args = parser.parse_args()
    result = check(args.tokenizer_dir)
    (OUT / "conditioning-inputs.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))
