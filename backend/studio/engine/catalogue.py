"""Every model the program uses: its files, where they are, whether they are there, what needs
them, and the command that fetches what is missing. The models screen (GET /models) reads it.

ENTRIES, CIVITAI and CODE are tools/fetch_models.py's table (pinned revisions); the specs name
their files from it, so the screen's fetch command and the tool agree. Models sit in one folder per
kind under <data_dir>/models (settings.py).
"""

import json
from dataclasses import dataclass, replace
from pathlib import Path

from studio.settings import LOCAL_MODELS, Settings


@dataclass(frozen=True)
class Entry:
    repo: str
    revision: str  # a commit, so the files never change under the backend
    files: tuple[str, ...]
    dir: str  # under <data_dir>/models; settings.py reads it from there
    flat: bool = False  # saved by file name alone, not under its repository subfolder
    sums: str | None = None  # one of `files`: the repository's SHA256SUMS, which every other file must match
    sha256: str | None = None

    file_hashes: dict[str, str] | None = None

    def expected_hash(self, filename: str) -> str | None:
        return self.file_hashes[filename] if self.file_hashes is not None else self.sha256

    def saved(self, f: str) -> str:
        return f.rsplit("/", 1)[-1] if self.flat else f


ENTRIES = {
    "moge2-vitl": Entry(
        "Comfy-Org/MoGe", "1484985258ba7ef45c314144fcf0e90924ffbf44",
        ("geometry_estimation/moge_2_vitl_normal_fp16.safetensors",), "depth/moge2",
        sha256="cb1a692d03235671e959e81360d7b4d9f44aefadb1f852d6ca6aa17799d5e31f",
    ),
    "ltx23-checkpoint": Entry(
        "Lightricks/LTX-2.3-fp8", "91eda216f820e5ecb3d17dc9fe3b7cdaf56b587d",
        ("ltx-2.3-22b-dev-fp8.safetensors",), "diffusion_models/ltx-2.3",
        sha256="28606c5b5a06ce56f896d4dfcb20f212739e07a68fbe48e53638188449d26450",
    ),
    "ltx23-distilled": Entry(
        "Lightricks/LTX-2.3", "c1521179de480464f366a98a9d9b2acc4cc097b9",
        ("ltx-2.3-22b-distilled-lora-384.safetensors",), "diffusion_models/ltx-2.3",
        sha256="2943ab994f3c9d88052e5a2a34cca14e4a2dfc36b1d8c407931d52d5c25dd72b",
    ),
    "ltx23-upscaler": Entry(
        "Lightricks/LTX-2.3", "c1521179de480464f366a98a9d9b2acc4cc097b9",
        ("ltx-2.3-spatial-upscaler-x2-1.1.safetensors",), "diffusion_models/ltx-2.3",
        sha256="5f416311fa8172b65af67530758964708d29a317b830d689a51143b7f91913ed",
    ),
    "ltx23-gemma": Entry(
        "Comfy-Org/ltx-2", "ccde4ba417d7900669fd56dd292a883cee11ff37",
        ("split_files/text_encoders/gemma_3_12B_it_fp8_scaled.safetensors",), "diffusion_models/ltx-2.3",
        sha256="60216ce97c01c3a8753c2dfd0a89fc76e16fbe446d1a32ef8f1b528ac8bae466",
    ),
    "h3-crossview-transformer": Entry(
        "Comfy-Org/MiniMax-H3", "4b53a35191437de05370da548e59aeabe2a5a09a",
        ("diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors",), "diffusion_models/minimax-h3-crossview",
        sha256="9255f52b6677845ad238f20dfaafa94727053694127ab7f255c048f0f9365779",
    ),
    "h3-crossview-flex": Entry(
        "Comfy-Org/MiniMax-H3", "4b53a35191437de05370da548e59aeabe2a5a09a",
        ("loras/pika_h3_flex_ref2va_v1_bf16.safetensors",), "diffusion_models/minimax-h3-crossview",
        sha256="de3745ceb7d8d5c20898dd8fa3a05f1c0b00089ccd55297b2a8bab95c766b0e0",
    ),
    "h3-crossview-encoder": Entry(
        "Comfy-Org/MiniMax-H3", "4b53a35191437de05370da548e59aeabe2a5a09a",
        ("text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",), "diffusion_models/minimax-h3-crossview",
        sha256="35a88d51044231fe332301d7a62aa81e3f2cba62febeb446e2c1e3e0ef76f2c6",
    ),
    "h3-crossview-audio": Entry(
        "Comfy-Org/MiniMax-H3", "4b53a35191437de05370da548e59aeabe2a5a09a",
        ("vae/minimax_h3_audio_vae_fp32.safetensors",), "diffusion_models/minimax-h3-crossview",
        sha256="8e505d95dd1561d47abd43d4238fd40d9bb1ae9e147ed0a4cba778d76ae4db48",
    ),
    "h3-crossview-vae": Entry(
        "Comfy-Org/MiniMax-H3", "4b53a35191437de05370da548e59aeabe2a5a09a",
        ("vae/minimax_h3_video_vae_int8_convrot.safetensors",), "diffusion_models/minimax-h3-crossview",
        sha256="52a2c8c73583c86e4f41cdcce3a6ad0ea562987bc0bf3d60a0cef5f5c8e60c0e",
    ),
    "h3-crossview-warp": Entry(
        "Cseti/MiniMax-H3_Ref2VA-LoRA-CrossView-Warp_v1", "94dc2a07c5a3f7e10b7c1d053cc700762d15c35d",
        ("MiniMax-H3_Ref2VA-LoRA-CrossView-Warp_v1_3500.safetensors",), "diffusion_models/minimax-h3-crossview",
        sha256="aab492964261f6611ced672c70866ce9d64bab66fbd28fd39d26bcd09c852f91",
    ),
    "moge3-vitg": Entry(
        "Comfy-Org/MoGe", "1484985258ba7ef45c314144fcf0e90924ffbf44",
        ("geometry_estimation/moge_3_vitg_fp16.safetensors",), "depth/moge3",
        sha256="a587e42936ae7080b419df4c047b0f0b075d3492418f76ce81fb0779925a1fe6",
    ),
    "qwen21-anyangle": Entry(
        "lilylilith/QI_2.1_AnyAngle", "5c8b4c8e05ba6328d54bf8d34ec724fef5a414ae",
        ("QI2.1_AnyAngle.safetensors",), "diffusion_models/qwen-image-2.1",
        sha256="e4d7a0d44a45ed62daabd0f2484a1a59046618a4c47e76b1eab5e386a7a35d8a",
    ),
    "qwen21-transformer": Entry(
        "Comfy-Org/Qwen-Image-2.1", "aacf31a6d48e707f352ecba714cee0680da3479b",
        ("diffusion_models/qwen_image_2.1_int8_convrot.safetensors",), "diffusion_models/qwen-image-2.1",
        sha256="cb74113cb03faecd79611b01fd7fd642f0aa60d6f0b95086abee214d75eaa57d",
    ),
    "qwen21-encoder": Entry(
        "Comfy-Org/Qwen-Image-2.1", "aacf31a6d48e707f352ecba714cee0680da3479b",
        ("text_encoders/qwen3vl_8b_int8_convrot.safetensors",), "diffusion_models/qwen-image-2.1",
        sha256="8bfd0f6e12abf2d2d697ecc888e5e90b0d6741d6708f05799f53afa560452e8f",
    ),
    "qwen21-vae": Entry(
        "Comfy-Org/Qwen-Image-2.1", "aacf31a6d48e707f352ecba714cee0680da3479b",
        ("vae/qwen_image_2.1_vae_bf16.safetensors",), "diffusion_models/qwen-image-2.1",
        sha256="bb21f7473051e1ac368515dd3f2e15cd44d7a11748ee8823e1ddca3e4876b7c9",
    ),
    "qwen21-panorama-lora": Entry(
        "nomadoor/qwen-image-2.1-360-panorama-outpaint-lora", "e559d4437d9d4a997f21a98713d501c8743cce1d",
        ("qwen_image_2_1_360_panorama_outpaint_lora_v0_1.safetensors",), "diffusion_models/qwen-image-2.1",
        sha256="340453ec90c87d241f73979adc1be149e591867d45d92df250ddeb8446393dd6",
    ),
    "qwen21-configs": Entry(
        "Qwen/Qwen-Image-2.1", "d26bb61231c349cf6b7896fa83353113880e1ba3",
        ("model_index.json", "LICENSE", "transformer/config.json", "text_encoder/config.json", "vae/config.json",
         "scheduler/scheduler_config.json", "processor/added_tokens.json", "processor/chat_template.jinja",
         "processor/merges.txt", "processor/preprocessor_config.json", "processor/special_tokens_map.json",
         "processor/tokenizer.json", "processor/tokenizer_config.json", "processor/video_preprocessor_config.json",
         "processor/vocab.json"), "diffusion_models/qwen-image-2.1",
    ),
    # Apache-2.0, ungated. transformers' Sam2Model layout (not the .pt checkpoint).
    "sam2.1-hiera-large": Entry(
        "facebook/sam2.1-hiera-large",
        "665f8e2ad61cf5f53d65644ff27c8ee525124610",
        ("config.json", "model.safetensors", "preprocessor_config.json", "processor_config.json"),
        "segmentation/sam2.1-hiera-large",
    ),
    # Apache-2.0. config.json holds the architecture, the tag list and the per-category
    # thresholds; the model code is vendored (engine/pixai_model.py), so tagger_pipeline.py is not
    # fetched and nothing runs remote code.
    "pixai-tagger-v1.0": Entry(
        "pixai-labs/pixai-tagger-v1.0",
        "9fe10addf9326e292da8a85a98ea74cd91b41771",
        ("config.json", "model.safetensors"),
        "taggers/pixai-tagger-v1.0",
    ),
    # Control and inpainting LLLites: circlestone-labs non-commercial licence (personal use). All
    # are 28-block weights, placed on 2.9B through the block map.
    "lllite-inpainting": Entry(
        "kohya-ss/Anima-LLLite",
        "36ba7f2f498a1ca63cc77fc7a1298652f72d4524",
        ("anima-lllite-inpainting-v2.safetensors",),
        "controlnet",
    ),
    "lllite-pose": Entry(
        "kohya-ss/Anima-LLLite",
        "36ba7f2f498a1ca63cc77fc7a1298652f72d4524",
        ("anima-lllite-pose-1.safetensors",),
        "controlnet",
    ),
    "lllite-depth": Entry(
        "kohya-ss/Anima-LLLite",
        "36ba7f2f498a1ca63cc77fc7a1298652f72d4524",
        ("anima-lllite-depth-1.safetensors",),
        "controlnet",
    ),
    "lllite-any": Entry(
        "kohya-ss/Anima-LLLite",
        "36ba7f2f498a1ca63cc77fc7a1298652f72d4524",
        ("anima-lllite-any-test-like-v2.safetensors",),
        "controlnet",
    ),
    # circlestone-labs non-commercial licence (personal use). The official Anima Turbo distillation
    # as a LoRA: a 28-block (base Anima) LoRA with the text conditioner (`llm_adapter`), placed on
    # 2.9B through the block map like every base LoRA. The image window's Turbo mode uses it
    # (speed plan 1); no 2.9B Turbo checkpoint exists.
    "anima-turbo-lora": Entry(
        "circlestone-labs/Anima-Official-LoRAs",
        "218b5466a07e8a79328dd8b73ff810706d73cb86",
        ("anima-turbo-lora-v0.2.safetensors",),
        "loras",
    ),
    # CircleStone Labs Non-Commercial License v1.2 (personal use), as the LLLites. SnapRef v1a, a
    # reference adapter for base Anima (28 blocks; ref and tgt LoRA streams, format anima_ref_kv/1),
    # placed on 2.9B through the block map (engine/snapref.py, comic plan 24). The repository's
    # SHA256SUMS is fetched with it and checked.
    "snapref-v1a": Entry(
        "0ppxnhximxr/snapref-v1a",
        "1771ed53fc2bdc279fca7c5b3c65ceefb825844a",
        ("SHA256SUMS", "snapref_v1a.safetensors", "LICENSE.md", "NOTICE.txt"),
        "controlnet/snapref-v1a",
        sums="SHA256SUMS",
    ),
    # Same BF16 anima_ref_kv/1 format; opt-in preview, under the same non-commercial licence.
    "snapref-v2a-pre2": Entry(
        "0ppxnhximxr/snapref-v2a-pre2",
        "50defbc0454738cdfc5ee104ff9e9649dd64c71e",
        ("SHA256SUMS", "snapref_v2a_pre2.safetensors", "LICENSE.md", "NOTICE.txt"),
        "controlnet/snapref-v2a-pre2",
        sums="SHA256SUMS",
    ),
    # Apache-2.0. YOLOX-L person boxes and the 133-keypoint whole-body model, run by onnxruntime.
    "dwpose": Entry(
        "yzd-v/DWPose",
        "1a7144101628d69ee7a3768d1ee3a094070dc388",
        ("yolox_l.onnx", "dw-ll_ucoco_384.onnx"),
        "pose/dwpose",
    ),
    # CC-BY-NC-4.0 (personal use). transformers' depth_anything layout.
    "depth-anything-v2": Entry(
        "depth-anything/Depth-Anything-V2-Large-hf",
        "7581137eff8d4e94f6e796d3baea0e9fa79b22d2",
        ("config.json", "model.safetensors", "preprocessor_config.json"),
        "depth/depth-anything-v2-large",
    ),
    # Apache-2.0. A pickle: pinned by revision, and loaded only from this fetched path.
    "face-yolo": Entry(
        "Bingsu/adetailer",
        "53cc19de382014514d9d4038601d261a7faa9b7b",
        ("face_yolov9c.pt",),
        "detection",
    ),
    # Phase 9, MiniMax H3 (MiniMax H3 Community License). The checkpoint and turbo LoRA were put in
    # diffusion_models/minimax-h3/ by hand; these add the rest beside them, each in its
    # repository's own subfolder.
    # Qwen3-VL-32B cut at layer 50 (what H3 reads), INT8 ConvRot: 25.3 GiB, streamed per job.
    "h3-encoder-int8": Entry(
        "Comfy-Org/MiniMax-H3",
        "bf92c4091e333e69b8ca1998e0a669f15cb0832b",
        ("text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors",),
        "diffusion_models/minimax-h3",
    ),
    # diffusers layout, fp32 on disk (9.7 GiB), loaded as bf16.
    "h3-vae": Entry(
        "MiniMaxAI/MiniMax-H3",
        "42ed227ee7df40d41602854ae760620d6eb651fe",
        (
            "vae/config.json",
            "vae/diffusion_pytorch_model.safetensors.index.json",
            *(f"vae/diffusion_pytorch_model-0000{i}-of-00003.safetensors" for i in (1, 2, 3)),
        ),
        "diffusion_models/minimax-h3",
    ),
    "h3-audio-vae": Entry(
        "MiniMaxAI/MiniMax-H3",
        "42ed227ee7df40d41602854ae760620d6eb651fe",
        ("audio_vae/config.json", "audio_vae/diffusion_pytorch_model.safetensors"),
        "diffusion_models/minimax-h3",
    ),
    # Configs for the transformer and the encoder, the schedulers, and the tokenizer and processor.
    "h3-configs": Entry(
        "MiniMaxAI/MiniMax-H3",
        "42ed227ee7df40d41602854ae760620d6eb651fe",
        (
            "modular_model_index.json",
            "transformer/config.json",
            "text_encoder/config.json",
            "scheduler/scheduler_config.json",
            "audio_scheduler/scheduler_config.json",
            *(f"tokenizer/{f}" for f in ("merges.txt", "tokenizer.json", "tokenizer_config.json", "vocab.json")),
            *(
                f"processor/{f}"
                for f in (
                    "chat_template.json", "merges.txt", "preprocessor_config.json", "tokenizer.json",
                    "tokenizer_config.json", "video_preprocessor_config.json", "vocab.json",
                )
            ),
        ),
        "diffusion_models/minimax-h3",
    ),
    # MOSS-Image (Apache-2.0), Comfy-Org's repackaged files. The transformers in INT8 ConvRot
    # (5.0 GiB each, resident on the GPU); Qwen3.5-9B INT8 ConvRot (9.1 GiB, streamed per prompt);
    # the FLUX.2 VAE with the small decoder MOSS ships, under diffusers' key names.
    "moss-base-int8": Entry(
        "Comfy-Org/MOSS-Image",
        "530a4c94f92c35ef6818b1b035a983fe9dcf5f54",
        ("diffusion_models/moss_image_base_int8_convrot.safetensors",),
        "diffusion_models/moss-image",
    ),
    "moss-sft-int8": Entry(
        "Comfy-Org/MOSS-Image",
        "530a4c94f92c35ef6818b1b035a983fe9dcf5f54",
        ("diffusion_models/moss_image_sft_int8_convrot.safetensors",),
        "diffusion_models/moss-image",
    ),
    "moss-encoder-int8": Entry(
        "Comfy-Org/MOSS-Image",
        "530a4c94f92c35ef6818b1b035a983fe9dcf5f54",
        ("text_encoders/qwen3.5_9b_int8_convrot.safetensors",),
        "diffusion_models/moss-image",
    ),
    "moss-vae": Entry(
        "Comfy-Org/MOSS-Image",
        "530a4c94f92c35ef6818b1b035a983fe9dcf5f54",
        ("vae/flux2-vae_small.safetensors",),
        "diffusion_models/moss-image",
    ),
    # The configs (Base and SFT share them) and the tokenizer with its chat template. The pipeline
    # code is vendored (engine/pipeline_moss_image.py), so nothing runs remote code.
    "moss-configs": Entry(
        "OpenMOSS-Team/MOSS-Image-Base",
        "85975793d8b3d432f1b6e27f352abaa4c2a4c0d3",
        (
            "transformer/config.json",
            "text_encoder/config.json",
            "vae/config.json",
            "scheduler/scheduler_config.json",
            *(f"tokenizer/{f}" for f in ("chat_template.jinja", "tokenizer.json", "tokenizer_config.json")),
        ),
        "diffusion_models/moss-image",
        file_hashes={
            "transformer/config.json": "3291c3a1c7adc22b8182a0de25ca8ec97474d72715ce84adbab09cc0be24f666",
            "text_encoder/config.json": "b31ee18a242bcfcccbe740f825f6b1d3ae231b0655eeecb5de3e98d504b7d68c",
            "vae/config.json": "cc77f3f0ce0357039c71018dc19edaa4fcceb0c2f7488fdc2b9c0580d6baafa1",
            "scheduler/scheduler_config.json": "707322832cc507dfb8c51c0e0cd04d44ee2d30a9b036b6f3c47d6c17aa71adf0",
            "tokenizer/chat_template.jinja": "a4aee8afcf2e0711942cf848899be66016f8d14a889ff9ede07bca099c28f715",
            "tokenizer/tokenizer.json": "06b9509352d2af50381ab2247e083b80d32d5c0aba91c272ca9ff729b6a0e523",
            "tokenizer/tokenizer_config.json": "bee8eba30f0eb4af73c0fe2cd06d0f89b657d7819941c438157ec42f7c80ea87",
        },
    ),
    # Apache-2.0. CharRef v2: a rank-32 LoRA on MOSS-Image Base's block projections, trained in
    # ai-toolkit's edit mode; t2i.moss applies it when a reference picture is given (MOSS plan 2).
    "moss-charref": Entry(
        "7err4/MOSS-Image-CharRef",
        "70db7d88c478bff21c86a3709673d17655f6e162",
        ("moss_image_charref_v2.safetensors",),
        "loras",
        sha256="1a77e98228242d7ca79dd01df737d751f211f2ae676f16cce664987dbf0bac05",
    ),
    # Apache-2.0. SeedVR2 3B (fp8) and its VAE: the CLI reads both from one folder.
    "seedvr2": Entry(
        "numz/SeedVR2_comfyUI",
        "09ced71023636e9bc8cdf9cdecfb2625d1e691e8",
        ("seedvr2_ema_3b_fp8_e4m3fn.safetensors", "ema_vae_fp16.safetensors"),
        "upscale/seedvr2",
    ),
    # Apache-2.0. Wan2.2 I2V's text encoder (umT5-XXL, scaled fp8; its tokenizer is inside).
    "wan22-umt5": Entry(
        "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
        "123acf1cc74bccbb9bfff8ac1ee72edc08c2341d",
        ("split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",),
        "text_encoders",
        flat=True,
    ),
    # Apache-2.0. The Wan2.1 VAE Wan2.2 14B uses, fp32 on disk, loaded as bf16.
    "wan21-vae": Entry(
        "Kijai/WanVideo_comfy",
        "8260d429d19fd7a72304cad059160b95d843913f",
        ("Wan2_1_VAE_fp32.safetensors",),
        "vae",
    ),
}


FREEFIELD_USES: dict[str, tuple[str, ...]] = {}
FREEFIELD_SHARED = {
    "moge_2_vitl_normal_fp16": "moge2-vitl",
    "moss_image_sft_int8_convrot": "moss-sft-int8",
    "flux2-vae_small": "moss-vae",
}
for stem, asset in json.loads(Path(__file__).with_name("freefield_models.json").read_bytes()).items():
    name = FREEFIELD_SHARED.get(stem, f"freefield-{stem}")
    if name in ENTRIES:
        # The MOSS checkpoint and VAE at Studio's earlier revision have the same SHA-256.
        ENTRIES[name] = replace(ENTRIES[name], sha256=asset["sha256"])
    else:
        ENTRIES[name] = Entry(asset["repo"], asset["revision"], (asset["file"],),
                              f"freefield/{asset['repo']}", sha256=asset["sha256"])
    FREEFIELD_USES[name] = tuple(f"freefield.{app}" for app in asset["required_by"])

# The quantized FLUX text encoder ships separately from its vocabulary and configuration.
for file, digest in (
    ("tokenizer.json", "a5d85b6dcc535e6b93115a9ef287e6132fdbf30270da6218194ba742261173c7"),
    ("config.json", "edac7703329133edfc53e46ac0081835144c99d7eebf28b71c732694d435224d"),
):
    name = f"flux3-{Path(file).stem}"
    ENTRIES[name] = Entry("Qwen/Qwen3-VL-4B-Instruct", "ebb281ec70b05090aa6165b016eac8ec08e71b17",
                          (file,), "tokenizers/flux3", sha256=digest)
    FREEFIELD_USES[name] = FREEFIELD_USES["freefield-qwen3vl_4b_int8_convrot"]

ENTRIES["qwen2509-configs"] = Entry(
    "Qwen/Qwen-Image-Edit-2509", "d3968ef930e841f4c73640fb8afa3b306a78167e",
    ("transformer/config.json", "text_encoder/config.json", "vae/config.json", "processor/tokenizer.json",
     "processor/tokenizer_config.json", "processor/preprocessor_config.json", "processor/video_preprocessor_config.json"),
    "tokenizers/qwen2509",
    file_hashes={
        "transformer/config.json": "247c94f9b923a7d6b6035ca76d27b556bd0efd1a8c7672f31f037644fcce340e",
        "text_encoder/config.json": "69d6fa84068de4839c750b05b9e9b0030240a64b22d04e012842070c32f9c029",
        "vae/config.json": "c448160dba5ce79c965cb075ee02e18d1c42eb6424f787e5869790d577b56a65",
        "processor/tokenizer.json": "9c5ae00e602b8860cbd784ba82a8aa14e8feecec692e7076590d014d7b7fdafa",
        "processor/tokenizer_config.json": "1b20115c83f30580a8c0fc330f47fad9222dccd4f739fe2d48e62ee93d28ac19",
        "processor/preprocessor_config.json": "9ff8a240516e4ef986717597bb2c5fff3e4d4c0951d02b7dee949ceb369b5b03",
        "processor/video_preprocessor_config.json": "d4397fb8765d3fb56db022e5a14ce58dbcc144093c49ea1ab96787fb7951facb",
    },
)
FREEFIELD_USES["qwen2509-configs"] = FREEFIELD_USES["freefield-qwen_image_edit_2509_fp8_e4m3fn"]
FREEFIELD_USES["moss-configs"] = ("freefield.create-image", "freefield.moss-image")
ENTRIES["z-image-configs"] = Entry(
    "Tongyi-MAI/Z-Image-Turbo", "f332072aa78be7aecdf3ee76d5c247082da564a6",
    ("transformer/config.json", "text_encoder/config.json", "vae/config.json",
     "tokenizer/tokenizer.json", "tokenizer/tokenizer_config.json"), "tokenizers/z-image",
    file_hashes={
        "transformer/config.json": "06d49d1ae533f825c4704cc616fc8bc7826e9d449dde292cc7a95163c69af24a",
        "text_encoder/config.json": "8ba006f74fecfaaeb392872a60f4a480e7ec9860153d2e1b769ec81f9a147f8a",
        "vae/config.json": "e80af1e64a71883a9d10c3159d2e493e5934508da57852f6a180ae6ae63b14bd",
        "tokenizer/tokenizer.json": "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4",
        "tokenizer/tokenizer_config.json": "d5d09f07b48c3086c508b30d1c9114bd1189145b74e982a265350c923acd8101",
    },
)
FREEFIELD_USES["z-image-configs"] = ("freefield.z-image",)
ENTRIES["krea2-vae-config"] = replace(ENTRIES["qwen2509-configs"], files=("vae/config.json",))
for name in ("flux3-config", "flux3-tokenizer", "krea2-vae-config"):
    FREEFIELD_USES[name] = (*FREEFIELD_USES.get(name, ()), "freefield.styles", "freefield.style-reference")


@dataclass(frozen=True)
class Civitai:
    url: str  # a pinned model version's file
    file: str
    sha256: str  # the download is kept only when it matches
    dir: str  # under <data_dir>/models


CIVITAI = {
    "ltx23-360vr": Civitai(
        "https://civitai.com/api/download/models/2816797", "LTX2.3_360vr.safetensors",
        "2bb6650077b0cae497ecf87b86c2f095629f2782ea1b86bf4256142db3162a83", "diffusion_models/ltx-2.3",
    ),
    # Phase 8. DaSiWa Wan2.2 I2V 14B Lightspeed (SnatchKiss v1.1), the pruned fp8 experts,
    # 13.5 GiB each (Civitai model 1981116; Apache-2.0 base).
    "wan22-high": Civitai(
        "https://civitai.com/api/download/models/2953474?fileId=2837908",
        "DasiwaWAN22I2V14BLightspeed_snatchkissHighV11.safetensors",
        "fa4202ea621725c57b0cbb84543bd6a5548de1d85c0c5a9f18db0bcf91202a54",
        "diffusion_models",
    ),
    "wan22-low": Civitai(
        "https://civitai.com/api/download/models/2953485?fileId=2837910",
        "DasiwaWAN22I2V14BLightspeed_snatchkissLowV11.safetensors",
        "6e746571355bb589b966a72ed7a8717a09af0aeaf699391138e9788bace224d1",
        "diffusion_models",
    ),
}


@dataclass(frozen=True)
class Code:
    repo: str  # on GitHub
    commit: str
    dir: str  # under <data_dir>/vendor; settings.py reads it from there

    def installed(self, folder: Path) -> bool:
        try:
            return (folder / STAMP).read_bytes().strip() == self.commit.encode("ascii")
        except OSError:
            return False


CODE = {
    "moge3-code": Code("microsoft/MoGe", "74fbce054ebed49800de42d0ad0e83495065719a", "moge3"),
    # Apache-2.0. SeedVR2's standalone CLI, run as a subprocess (phase 7). v2.5.24 has no tag
    # upstream; this is the commit that set version = "2.5.24" (2025-12-24).
    "seedvr2-code": Code(
        "numz/ComfyUI-SeedVR2_VideoUpscaler",
        "baec4b634f9b81d74e881f8172e7b25399741e12",
        "seedvr2",
    ),
}
STAMP = ".commit"  # written last: a folder without it is an unfinished unpack
FREEFIELD_DOWNLOADS = (*FREEFIELD_USES, "moge3-code", "seedvr2-code")

ANIMA_PIPES = ("t2i.anima", "i2i.anima", "inpaint.anima", "detail.face", "t2v.anima_wan", "t2v.anima_h3", "comic.render")
WAN_PIPES = ("i2v.wan22", "t2v.anima_wan")
H3_PIPES = ("i2va.h3", "fl2va.h3", "t2va.h3", "ref2va.h3", "t2v.anima_h3", "panorama.crossview")
MOSS_PIPES = ("t2i.moss",)
COMIC_MOSS = ("moss-base-int8", "moss-encoder-int8", "moss-vae", "moss-configs", "moss-charref")
FAMILIES = ("image", "control", "video", "upscale", "llm")
TAGGER = "pixai-tagger"  # the registry's name for the tagger, a small model


@dataclass(frozen=True)
class Spec:
    name: str
    title: str
    family: str  # one of FAMILIES
    # A folder counts as present when it holds any file; its size is what it holds.
    files: tuple[Path, ...]
    pipelines: tuple[str, ...]  # the pipelines that cannot run without it
    fetch: str | None = None  # the command that gets it; None: put there by hand
    resident: str | None = None  # the model registry's name for it (residency, unload)


def specs(s: Settings) -> list[Spec]:
    from studio.comic import scoring
    from studio.engine import h3, moss, preprocess, wan
    from studio.engine.registry import ANIMA, ANIMA_BASE_FOLDER, ANIMA_FOLDER, ANIMA_INT8, BLOCK_MAP

    m = s.models_dir

    def fetched(name: str, title: str, family: str, pipelines=(), resident=None) -> Spec:
        e = ENTRIES[name]
        files = tuple(m / e.dir / e.saved(f) for f in e.files)
        return Spec(name, title, family, files, (*pipelines, *FREEFIELD_USES.get(name, ())),
                    f"python tools/fetch_models.py {name}", resident)

    anima = m / ANIMA_FOLDER
    convert = "python tools/convert_anima29b.py"
    wan_parts = ("wan22-high", "wan22-low", "wan22-umt5", "wan21-vae")
    return [
        *(fetched(name, {
            "flux3-config": "Qwen3-VL 4B 설정", "flux3-tokenizer": "Qwen3-VL 4B 토크나이저",
            "qwen2509-configs": "Qwen Image Edit 2509 설정과 토크나이저",
            "krea2-vae-config": "Krea 2 VAE 설정", "z-image-configs": "Z-Image Turbo 설정과 토크나이저",
        }.get(name, Path(ENTRIES[name].files[0]).name), "image")
          for name in FREEFIELD_USES if name not in FREEFIELD_SHARED.values() and name != "moss-configs"),
        *(fetched(name, title, "image", ("panorama.edit",), "qwen-image-2.1" if name == "qwen21-transformer" else None)
          for name, title in (("qwen21-transformer", "Qwen-Image 2.1 (INT8 ConvRot)"),
                              ("qwen21-encoder", "Qwen3-VL 8B (INT8 ConvRot)"),
                              ("qwen21-vae", "Qwen-Image 2.1 VAE"), ("qwen21-configs", "Qwen-Image 2.1 설정"))),
        fetched("qwen21-panorama-lora", "Qwen 파노라마 확장 LoRA", "image"),
        fetched("qwen21-anyangle", "Qwen AnyAngle LoRA", "image"),
        *(fetched(name, title, "video") for name, title in (
            ("ltx23-checkpoint", "LTX 2.3 22B FP8"), ("ltx23-upscaler", "LTX 2.3 공간 업스케일러 ×2"),
            ("ltx23-distilled", "LTX 2.3 증류 LoRA"), ("ltx23-gemma", "LTX Gemma 3 12B FP8"),
            ("h3-crossview-transformer", "MiniMax H3 Ref2VA INT8"), ("h3-crossview-flex", "Pika H3 Flex LoRA"),
            ("h3-crossview-encoder", "H3 Qwen3-VL 32B NVFP4 AWQ"), ("h3-crossview-vae", "H3 영상 VAE INT8"),
            ("h3-crossview-audio", "H3 소리 VAE FP32"))),
        fetched("h3-crossview-warp", "H3 CrossView Warp LoRA", "video", ("panorama.crossview",)),
        Spec("ltx23-360vr", "LTX 2.3 360VR LoRA", "video",
             (m / CIVITAI["ltx23-360vr"].dir / CIVITAI["ltx23-360vr"].file,), (),
             "python tools/fetch_models.py ltx23-360vr"),
        fetched("moge2-vitl", "MoGe 2 ViT-L", "image", resident="moge2-vitl"),
        fetched("moge3-vitg", "MoGe 3 ViT-G", "image", ("panorama.reconstruct",), "moge3-vitg"),
        Spec("moge3-code", "MoGe 3 추론 코드", "image", (s.data_dir / "vendor/moge3" / STAMP,),
             ("panorama.reconstruct", "freefield.depth-map"), "python tools/fetch_models.py moge3-code"),
        Spec("anima-2.9b", "Anima 2.9B (변환본)", "image",
             (anima / "modular_model_index.json", anima / BLOCK_MAP,
              *(anima / d for d in ("transformer", "text_conditioner", "text_encoder", "vae", "tokenizer",
                                    "t5_tokenizer", "scheduler"))),
             ANIMA_PIPES, convert, ANIMA),
        # Made from the converted transformer; the Anima pipelines need it while STUDIO_ANIMA_INT8 is on.
        Spec("anima-2.9b-int8", "Anima 2.9B 트랜스포머 (INT8 ConvRot)", "image", (anima / ANIMA_INT8,),
             ANIMA_PIPES if s.anima_int8 else (), "python tools/quantize_anima.py"),
        # Read only by the converter, for the block map.
        Spec("anima-base", "Anima 기본 모델 (블록 대응표용)", "image", (m / ANIMA_BASE_FOLDER,), (), convert),
        # Both variants: t2i.moss picks one per request, and the bar offers both.
        fetched("moss-base-int8", "MOSS-Image Base (INT8 ConvRot)", "image", MOSS_PIPES, moss.MOSS_BASE),
        fetched("moss-sft-int8", "MOSS-Image SFT (INT8 ConvRot)", "image", MOSS_PIPES, moss.MOSS_SFT),
        fetched("moss-encoder-int8", "MOSS 텍스트 인코더 (Qwen3.5-9B, INT8)", "image", MOSS_PIPES),
        fetched("moss-vae", "MOSS VAE (FLUX.2, 작은 디코더)", "image", MOSS_PIPES),
        fetched("moss-configs", "MOSS 설정과 토크나이저", "image", MOSS_PIPES),
        # Needed only with a reference picture, so t2i.moss runs without it.
        fetched("moss-charref", "MOSS CharRef v2 LoRA (참고 그림용)", "image"),
        # Needed only in the image window's Turbo mode.
        fetched("anima-turbo-lora", "Anima 터보 LoRA (10단계, CFG 1)", "image"),
        fetched("face-yolo", "얼굴 검출기 (YOLOv9c)", "image", ("detail.face",)),
        fetched("pixai-tagger-v1.0", "PixAI Tagger v1.0", "image", ("tags.backfill", "panorama.edit"), TAGGER),
        fetched("lllite-inpainting", "LLLite 부분 다시 그리기", "control", ("inpaint.anima", "detail.face")),
        fetched("lllite-pose", "LLLite 포즈 제어", "control"),
        fetched("lllite-depth", "LLLite 깊이 제어", "control"),
        fetched("lllite-any", "LLLite 선·스케치 제어", "control"),
        # Needed only for a render with a reference picture (a lead's in a comic panel).
        fetched("snapref-v1a", "SnapRef v1a (참고 그림으로 같은 인물)", "control"),
        fetched("snapref-v2a-pre2", "SnapRef v2a-pre2 (비교용 미리보기)", "control"),
        fetched("dwpose", "DWPose 포즈 추출", "control"),
        # Apache-2.0. The pose extractor comic phase 15 selected; openmmlab zips, not a Hub repo.
        Spec("rtmw", "RTMW 애니메 포즈 추출", "control", tuple(s.rtmw_dir / f for f in preprocess.Rtmw.FILES),
             (), "python tools/fetch_pose_candidates.py rtmw"),
        fetched("depth-anything-v2", "Depth Anything V2 깊이 추출", "control"),
        fetched("sam2.1-hiera-large", "SAM 2.1 클릭 마스크", "control", ("sam.mask",)),
        Spec("wan22-i2v", "Wan2.2 I2V 전문가 모델, umT5, VAE", "video",
             (s.wan_high_path, s.wan_low_path, s.umt5_path, s.wan_vae_path), WAN_PIPES,
             f"python tools/fetch_models.py {' '.join(wan_parts)}", wan.WAN),
        Spec("minimax-h3", "MiniMax H3 트랜스포머와 터보 LoRA", "video",
             (s.h3_dir / h3.CHECKPOINT, s.h3_dir / h3.TURBO), H3_PIPES, None, h3.H3),
        fetched("h3-encoder-int8", "H3 텍스트 인코더 (Qwen3-VL, INT8)", "video", H3_PIPES),
        fetched("h3-vae", "H3 영상 VAE", "video", H3_PIPES),
        fetched("h3-audio-vae", "H3 소리 VAE", "video", H3_PIPES),
        fetched("h3-configs", "H3 설정, 토크나이저, 프로세서", "video", H3_PIPES),
        fetched("seedvr2", "SeedVR2 3B 가중치", "upscale", ("upscale.seedvr2",)),
        Spec("seedvr2-code", "SeedVR2 코드", "upscale", (s.seedvr2_code_dir / STAMP,), ("upscale.seedvr2", "freefield.upscale"),
             "python tools/fetch_models.py seedvr2-code"),
        Spec("gelbooru-tags", "Gelbooru 태그 사전", "llm", (s.tags_path,), (), "python tools/fetch_gelbooru_tags.py"),
        # AGPL-3.0. Comic phase 13: scores more than one candidate per panel; one needs nothing.
        Spec("cafe-aesthetic", "만화 후보 채점기 (cafe_aesthetic, 임시)", "image",
             tuple(scoring.model_dir(s) / f for f in (scoring.WEIGHTS, scoring.MANIFEST)), (), scoring.FETCH),
    ]


def _size(p: Path) -> int | None:
    """Bytes on disk; None when missing (an empty folder is missing)."""
    if p.is_file():
        return p.stat().st_size
    if p.is_dir():
        sizes = [f.stat().st_size for f in p.rglob("*") if f.is_file()]
        return sum(sizes) if sizes else None
    return None


def report(s: Settings, residency: dict[str, str], installed: list[str] | None) -> list[dict]:
    """GET /models. `residency`: ModelRegistry.status(). `installed`: the local LLMs Ollama has,
    None when it is not reachable."""
    out = []
    for spec in specs(s):
        files = []
        entry = ENTRIES.get(spec.name)
        for index, p in enumerate(spec.files):
            size = _size(p)
            present = size is not None
            if spec.name in FREEFIELD_USES:
                present = p.is_file() and bool(size)
            if spec.name in CODE:
                present = CODE[spec.name].installed(p.parent)
            if present and entry and (expected := entry.expected_hash(entry.files[index])):
                from studio.engine.comic_dependencies import valid

                present = valid(p, expected)
            files.append({"path": str(p), "present": present, "size": size or 0})
        present = all(f["present"] for f in files)
        out.append({
            "name": spec.name, "title": spec.title, "family": spec.family, "pipelines": list(spec.pipelines),
            "files": files, "present": present, "size": sum(f["size"] for f in files),
            "location": "data",
            "residency": residency.get(spec.resident) if spec.resident else None,
            "resident": spec.resident,
            "fetch": None if present else spec.fetch,
            "downloadable": spec.name in FREEFIELD_DOWNLOADS,
        })
    for tag in LOCAL_MODELS:  # in Ollama's own store; it loads and unloads them per call
        present = installed is not None and tag in installed
        out.append({
            "name": tag, "title": tag.split("/")[-1], "family": "llm", "pipelines": [], "files": [],
            "present": present, "size": 0, "location": "ollama", "residency": None, "resident": None,
            "fetch": None if present else f"ollama pull {tag}",
        })
    return out
