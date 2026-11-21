"""Local Qwen3.5 caption generation and MOSS conditioning from the workflow's W4A8 files."""

import json

import torch
from safetensors import safe_open
from torch import nn

from studio.engine import moss, quant, timing, wan
from studio.engine.h3 import offload_all
from studio.engine.qwen21 import configure_offload
from studio.engine.qwen2509 import paths

FLUX_WRITER = "freefield-qwen3.5_9b_flux3_prompt_upsampler_w4a8"
MOSS_WRITER = "freefield-qwen3.5_9b_w4a8_gptq"
MOSS = "freefield-moss-sft"


class W4Linear(nn.Module):
    def __init__(self, original, source, prefix, config):
        super().__init__()
        self.group_size = config["group_size"]
        self.rotation = config["convrot_groupsize"] if config["convrot"] else 0
        for name in ("weight", "weight_s_rel", "weight_s_channel", "weight_codebook"):
            self.register_buffer(name, source.get_tensor(prefix + name))
        if (self.weight.shape != (original.out_features, original.in_features // 2)
                or self.weight_s_rel.shape != (original.out_features, original.in_features // self.group_size)
                or self.weight_s_channel.numel() != original.out_features or self.weight_codebook.numel() != 16):
            raise ValueError(f"Invalid packed W4A8 projection {prefix}")

    def forward(self, x):
        from comfy_kitchen.tensor.w4a8_int8 import w4a8_int8_linear

        y = w4a8_int8_linear(x.reshape(-1, x.shape[-1]).contiguous(), self.weight, self.weight_s_rel,
                            self.weight_s_channel, self.weight_codebook, group_size=self.group_size,
                            convrot_groupsize=self.rotation, out_dtype=x.dtype)
        return y.reshape(*x.shape[:-1], self.weight.shape[0])


class Vocabulary(nn.Module):
    def __init__(self, rows, scales, group):
        super().__init__()
        # The block offloader moves registered tensors. Keep the table on CPU and transfer selected rows.
        self.rows, self.scales, self.group = rows, scales, group

    def forward(self, ids):
        indices = ids.cpu()
        values = (self.rows[indices].float() * self.scales[indices]).to(ids.device)
        return quant.rotate(values, self.group).to(torch.bfloat16) if self.group else values.to(torch.bfloat16)


class Writer:
    def __init__(self, model, tokenizer):
        self.model = model
        self.tokenizer = tokenizer

    def to(self, device):
        return self

    @torch.inference_mode()
    @timing.phase("text encode")
    def encode(self, text):
        if not text.startswith("<|im_start|>"):
            text = f"<|im_start|>user\n{text.strip()}<|im_end|>\n<|im_start|>assistant\n<think>\n"
        ids = self.tokenizer(text, add_special_tokens=False, return_tensors="pt").input_ids.to("cuda")
        try:
            return self.model.model(input_ids=ids, use_cache=False).last_hidden_state
        finally:
            offload_all(self.model)

    @torch.inference_mode()
    @timing.phase("prompt expansion")
    def caption(self, text, writing, cancel):
        from transformers import LogitsProcessor, StoppingCriteria

        class Presence(LogitsProcessor):
            def __call__(self, input_ids, scores):
                return scores.scatter(1, input_ids, scores.gather(1, input_ids) - writing["presence_penalty"])

        class CheckCancel(StoppingCriteria):
            def __call__(self, input_ids, scores, **kwargs):
                cancel()
                return False

        prompt = (f"<|im_start|>system\n{writing['system']}<|im_end|>\n<|im_start|>user\n{text}"
                  "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n")
        ids = self.tokenizer(prompt, return_tensors="pt", add_special_tokens=False).input_ids.to("cuda")
        try:
            with torch.random.fork_rng(devices=[ids.device]):
                torch.manual_seed(writing["seed"])
                tokens = self.model.generate(
                    input_ids=ids, attention_mask=torch.ones_like(ids), max_new_tokens=writing["max_length"],
                    do_sample=True, temperature=writing["temperature"], top_p=writing["top_p"], top_k=writing["top_k"],
                    min_p=writing["min_p"], repetition_penalty=writing["repetition_penalty"],
                    logits_processor=[Presence()] if writing["presence_penalty"] else [], stopping_criteria=[CheckCancel()],
                    pad_token_id=self.tokenizer.pad_token_id, eos_token_id=self.tokenizer.eos_token_id,
                )
            caption = self.tokenizer.decode(tokens[0, ids.shape[1]:], skip_special_tokens=True).strip()
            if not caption:
                raise ValueError("The pinned caption model returned empty text")
            return caption
        finally:
            offload_all(self.model)


def load(folder, name):
    from accelerate import init_empty_weights
    from transformers import AutoTokenizer, Qwen3_5Config, Qwen3_5ForCausalLM

    files = paths(folder, [name, "moss-configs"], verify=True)
    configs = files["moss-configs"]
    config = Qwen3_5Config.from_pretrained(configs / "text_encoder", local_files_only=True).text_config
    config._attn_implementation = "sdpa"
    with init_empty_weights():
        model = Qwen3_5ForCausalLM(config)
    path = files[name]
    with safe_open(str(path), framework="pt", device="cpu", backend="pread") as source:
        keys = set(source.keys())
        unused = {k for k in keys if k.startswith(("mtp.", "model.visual."))}
        used = set()
        embed = moss.TEXT + "embed_tokens."
        meta = {k: source.get_tensor(k) for k in keys if k.startswith(embed) and k.endswith(quant.QUANT_SUFFIXES)}
        if quant.layer_format(meta, embed) != quant.INT8:
            raise ValueError("Unexpected caption vocabulary format")
        model.model.embed_tokens = Vocabulary(source.get_tensor(embed + "weight"), quant.layer_scale(meta, embed),
                                              quant.convrot_group(meta, embed))
        used.update([*meta, embed + "weight"])
        for dest, module in list(model.named_modules()):
            if not isinstance(module, nn.Linear):
                continue
            prefix = (moss.TEXT + dest.removeprefix("model.") if dest.startswith("model.") else dest) + "."
            if prefix + "comfy_quant" not in keys:
                continue
            config = json.loads(bytes(source.get_tensor(prefix + "comfy_quant").tolist()))
            if config["format"] == "asym_w4a8_int8":
                layer = W4Linear(module, source, prefix, config)
            elif config["format"] == "int8_tensorwise":
                meta = {k: source.get_tensor(k) for k in keys if k.startswith(prefix) and k.endswith(quant.QUANT_SUFFIXES)}
                with torch.device("meta"):
                    layer = quant.QuantLinear(module.in_features, module.out_features, False, quant.INT8,
                                              quant.convrot_group(meta, prefix))
                layer.weight = nn.Parameter(source.get_tensor(prefix + "weight"), requires_grad=False)
                layer.scale = quant.layer_scale(meta, prefix)
            else:
                raise ValueError(f"Unsupported caption projection {prefix}: {config['format']}")
            model.set_submodule(dest, layer)
            used.update(k for k in keys if k.startswith(prefix))
        for dest, param in model.named_parameters():
            if not param.is_meta:
                continue
            key = moss.TEXT + dest.removeprefix("model.")
            tensor = source.get_tensor(key)
            if tensor.shape != param.shape:
                raise ValueError(f"Unexpected caption tensor shape: {key}")
            parent, _, attr = dest.rpartition(".")
            setattr(model.get_submodule(parent), attr, nn.Parameter(tensor, requires_grad=False))
            used.add(key)
        if extra := keys - used - unused:
            raise ValueError(f"Unused caption checkpoint keys: {sorted(extra)[:5]}")
    configure_offload(model.model, offload_type="block_level", num_blocks_per_group=1, use_stream=True, low_cpu_mem_usage=True)
    configure_offload(model.lm_head)
    return Writer(model.eval(), AutoTokenizer.from_pretrained(configs / "tokenizer", local_files_only=True))


class MossImage:
    def __init__(self, folder):
        files = paths(folder, ["moss-sft-int8", "moss-vae", "moss-configs"], verify=True)
        configs = files["moss-configs"]
        transformer = moss.load_transformer(files["moss-sft-int8"], json.loads((configs / "transformer/config.json").read_bytes()))
        transformer._group_offload_block_modules = ["layers"]
        self.dit = configure_offload(transformer, offload_type="block_level", num_blocks_per_group=1,
                                     use_stream=True, low_cpu_mem_usage=True)
        self.vae = moss.load_vae(configs, tiling=True)

    def to(self, device):
        return self

    @torch.inference_mode()
    def draw(self, positive, negative, req, ctx):
        from studio.engine.sampling import KSampler

        solver = KSampler("er_sde", "simple", 5., torch.Generator(device="cuda").manual_seed(req.seed))
        solver.set_timesteps(req.steps)
        latent = torch.randn((1, 128, req.height // 16, req.width // 16), generator=torch.Generator().manual_seed(req.seed)).cuda()
        try:
            for i, sigma in enumerate(solver.sigmas[:-1]):
                ctx.check_cancel()
                time = latent.new_tensor([float(sigma) * 1000])
                with timing.sampling_step():
                    pos = self.dit(latent, time, positive, return_dict=False)[0].float()
                    neg = self.dit(latent, time, negative, return_dict=False)[0].float()
                latent = solver.step(neg + 2.5 * (pos - neg), time, latent)[0]
                ctx.progress((i + 1) / (req.steps + 1))
        finally:
            offload_all(self.dit)
        ctx.check_cancel()
        with timing.phase("vae decode"), wan.on_gpu(self.vae):
            return moss.decode(self.vae, latent)
