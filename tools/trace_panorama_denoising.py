"""Replay the frozen station outpaint once, then decode its saved Euler predictions separately."""

import argparse
import hashlib
import json
import math
import sys
import time
from contextlib import ExitStack
from unittest.mock import patch

import lab


MANIFEST = lab.DOCS / "panorama-station-two-views-4mp.manifest.json"
PREVIOUS = lab.DOCS / "results/20261118-station-two-views-4mp-pixels.json"
FILES = lab.RUNS / "20261118-station-two-views-4mp/outputs"
OUT = lab.ROOT / "artifacts/panorama/station-denoising-trace"


def align_reference_positions(rope, original, shapes, mask, device):
    """Spread the small reference's pixel centers across the target's spatial RoPE extent."""
    import torch

    rotations = original(rope, shapes, mask, device)
    (_, rows, cols), (_, target_rows, target_cols) = shapes
    assert (rows, cols, target_rows, target_cols) == (64, 128, 90, 180)
    reference = mask.nonzero().flatten()[:rows * cols]
    assert torch.equal(reference, torch.arange(8, 8 + rows * cols, device=device))
    frame, vertical, horizontal = (dim // 2 for dim in rope.axes_dim)
    assert rotations.shape == (int(mask.numel()), frame + vertical + horizontal)
    for axis, size, target, offset, dim in ((0, rows, target_rows, frame, vertical),
                                            (1, cols, target_cols, frame + vertical, horizontal)):
        centers = (torch.arange(size, device=device) + .5) * (target / size) - .5 - target // 2
        phases = rope.rope_params(centers.cpu(), dim * 2, rope.theta).to(device)
        rotations[reference, offset:offset + dim] = (
            phases.repeat_interleave(cols, 0) if axis == 0 else phases.repeat(rows, 1)
        )
    return rotations


def reference_hooks(hooks, crossed, observed):
    """Vary the frozen reference's spatial positions or its token multiplicity."""
    import torch
    from studio.engine import qwen21

    if crossed == "aligned-vae":
        from diffusers.models.transformers.transformer_qwenimage21 import QwenImage21Rope
        original_rope = QwenImage21Rope.forward

        def align(rope, img_shapes, image_pad_mask, device):
            observed["reference_position_grid"] = [90, 180]
            return align_reference_positions(rope, original_rope, img_shapes, image_pad_mask, device)

        hooks.enter_context(patch.object(QwenImage21Rope, "forward", align))

    if crossed in ("double-vae", "whole-vae"):
        from accelerate import cpu_offload
        load_encoder = qwen21.encoder

        def single_copy_encoder(folder):
            def offload(model):
                return cpu_offload(model.eval().requires_grad_(False), torch.device("cuda"))
            with patch.object(qwen21, "configure_offload", offload):
                return load_encoder(folder)

        hooks.enter_context(patch.object(qwen21, "encoder", single_copy_encoder))

    if crossed == "double-vae":
        from diffusers.models.transformers.transformer_qwenimage21 import (
            QwenImage21Rope, QwenImage21Transformer2DModel,
        )
        original_rope, denoise = QwenImage21Rope.forward, QwenImage21Transformer2DModel.forward

        def duplicate_tokens(transformer, **kwargs):
            assert kwargs["img_shapes"] == [[(1, 64, 128), (1, 90, 180)]]
            ref, target = kwargs["hidden_states"].split([8192, 16200], dim=1)
            kwargs["hidden_states"] = torch.cat([ref.repeat_interleave(2, dim=1), target], dim=1)
            kwargs["img_shapes"] = [[(1, 64, 256), (1, 90, 180)]]
            return denoise(transformer, **kwargs)

        def duplicate_positions(rope, img_shapes, image_pad_mask, device):
            first, count = observed["first_slot"], 8192
            assert image_pad_mask[first:first + 2 * count].all()
            tail = image_pad_mask[first + 2 * count:]
            compact = torch.cat([image_pad_mask[:first + count], tail])
            rotations = original_rope(rope, [(1, 64, 128), img_shapes[-1]], compact, device)
            before, ref, after = rotations.split([first, count, len(tail)])
            observed["reference_tokens_after_duplication"] = count * 2
            return torch.cat([before, ref.repeat_interleave(2, dim=0), after])

        hooks.enter_context(patch.object(QwenImage21Transformer2DModel, "forward", duplicate_tokens))
        hooks.enter_context(patch.object(QwenImage21Rope, "forward", duplicate_positions))


def encode_whole_reference(vae, encode, tensor, generator, observed):
    """Bound GPU allocations during the whole-frame lab replay."""
    import torch
    from diffusers import AutoencoderKLQwenImage21

    tile = tensor[..., 576:832, 1248:1504].contiguous()
    assert torch.equal(vae._encode(tile), AutoencoderKLQwenImage21._encode(vae, tile))
    torch.cuda.empty_cache()
    free, total = torch.cuda.mem_get_info()
    limit = min(6 * lab.GIB, free + torch.cuda.memory_reserved() - lab.GIB)
    assert limit > 0
    torch.cuda.set_per_process_memory_fraction(limit / total)
    observed.update(checked_tile_moments=True, cuda_allocator_limit_gib=limit / lab.GIB)
    return encode(tensor, generator)


def generate(out, reference_steps, crossed=None):
    from PIL import Image
    import numpy as np
    import torch
    from safetensors.torch import save_file
    from studio.engine import qwen21, timing

    prior = json.loads(PREVIOUS.read_text(encoding="utf-8"))
    source = FILES / prior["source_file"]
    original = FILES / f"{prior['artifact']}.png"
    assert hashlib.sha256(source.read_bytes()).hexdigest() == prior["reference_sha256"]
    assert hashlib.sha256(original.read_bytes()).hexdigest() == prior["output_sha256"]
    programme = lab.load_manifest(MANIFEST)
    lock = lab.check_frozen(programme, MANIFEST.with_suffix(".lock.json"))
    differences = lab.check_identity(programme, lock, lab.DATA / "models")
    if differences:
        raise ValueError(differences)
    req = programme["workloads"]["station-outpaint"]["request"]
    assert req["mode"] == "outpaint" and req["steps"] == 25
    with Image.open(source) as im:
        image = im.convert("RGBA")
    model = qwen21.load(lab.DATA / "models" / qwen21.FOLDER)
    scheduler = model.pipe.scheduler
    step = scheduler.step
    sigmas = []
    observed = {}

    class TraceComplete(Exception):
        """The shortened diagnostic reached its last requested prediction."""

    def stop_at_checkpoint(_):
        if reference_steps in (1, 5) and len(sigmas) == reference_steps:
            raise TraceComplete

    def capture(velocity, timestep, sample, **kwargs):
        result = step(velocity, timestep, sample, **kwargs)
        index = scheduler.step_index
        sigma = scheduler.sigmas[index - 1]
        # Extrapolate this flow prediction to sigma zero, with the scheduler's arithmetic.
        clean = (sample.float() - sigma * velocity).to(velocity.dtype)
        if index == req["steps"]:
            assert scheduler.sigmas[index] == 0 and torch.equal(clean, result[0])
        if reference_steps:
            assert clean.shape == (1, 90 * 180, 64)
        save_file({"prediction": clean.detach().cpu().contiguous()}, out / f"step-{index:02}.safetensors")
        sigmas.append(float(sigma))
        print(f"Saved prediction {index}/{req['steps']}", flush=True)
        return result

    rec = timing.Recorder()
    scheduler.step = capture
    result = None
    try:
        with ExitStack() as hooks:
            if crossed != "whole-vae":
                # These frozen controls used Diffusers' tiled reference encoder.
                from diffusers import AutoencoderKLQwenImage21
                vae = model.pipe.vae
                hooks.enter_context(patch.object(vae, "_encode", AutoencoderKLQwenImage21._encode.__get__(vae)))
            if reference_steps:
                pipeline = type(model.pipe)
                call, prompt, encode = pipeline.__call__, model.pipe.encode_prompt, model.pipe._encode_vae_image
                small = image.resize((2048, 1024), Image.Resampling.LANCZOS)
                vae_image = image if crossed in ("small-vision", "whole-vae") else small
                if crossed == "blurred-vae":
                    # Same 90 x 180 latent grid and positions; only 2 MP detail survives.
                    vae_image = small.resize(image.size, Image.Resampling.LANCZOS)
                vision_image = small if crossed in (None, "small-vision") else image

                reference_hooks(hooks, crossed, observed)

                def with_reference(pipe, **kwargs):
                    assert (kwargs["width"], kwargs["height"]) == (2880, 1440)
                    kwargs["image"] = vae_image
                    kwargs["output_resolution"] = math.sqrt(vae_image.width * vae_image.height)
                    return call(pipe, **kwargs)

                def observe_prompt(*args, **kwargs):
                    assert kwargs["image"][0].size == vae_image.size
                    if crossed:
                        kwargs["image"] = [vision_image]
                    observed["vision_reference_size"] = list(kwargs["image"][0].size)
                    embeddings, mask, slots = prompt(*args, **kwargs)
                    if crossed:
                        # The DiT overwrites every image slot with VAE latents. Keep the
                        # contextualized text on both sides and resize only that placeholder.
                        positions = slots[0].nonzero().flatten()
                        first, last = int(positions[0]), int(positions[-1]) + 1
                        assert mask is None and slots.shape[0] == 1 and slots[0, first:last].all()
                        assert len(positions) == vision_image.width * vision_image.height // 1024
                        count = vae_image.width * vae_image.height // 1024
                        if crossed == "double-vae":
                            count *= 2
                        retained = embeddings[~slots].contiguous()
                        observed.update(vision_slots=len(positions), latent_slots=count, first_slot=first,
                                        retained_text_tokens=len(retained),
                                        text_embedding_sha256=hashlib.sha256(retained.view(torch.uint8).cpu().numpy().tobytes()).hexdigest())
                        if crossed in ("double-vae", "whole-vae"):
                            control = json.loads((OUT / "small-vae/replay.json").read_text(encoding="utf-8"))
                            assert observed["text_embedding_sha256"] == control["text_embedding_sha256"]
                        blank = embeddings.new_zeros((1, count, embeddings.shape[-1]))
                        embeddings = torch.cat([embeddings[:, :first], blank, embeddings[:, last:]], dim=1)
                        slots = torch.cat([slots[:, :first], slots.new_ones((1, count)), slots[:, last:]], dim=1)
                        assert torch.equal(embeddings[~slots], retained)
                    return embeddings, mask, slots

                def observe_reference(tensor, generator):
                    observed["vae_reference_shape"] = list(tensor.shape)
                    assert observed["vae_reference_shape"] == [1, 4, 1, vae_image.height, vae_image.width]
                    if crossed == "whole-vae":
                        latents = encode_whole_reference(model.pipe.vae, encode, tensor, generator, observed)
                    else:
                        latents = encode(tensor, generator)
                    observed["vae_latents_sha256"] = hashlib.sha256(
                        latents.detach().contiguous().view(torch.uint8).cpu().numpy().tobytes()
                    ).hexdigest()
                    return latents

                hooks.enter_context(patch.object(pipeline, "__call__", with_reference))
                hooks.enter_context(patch.object(model.pipe, "encode_prompt", observe_prompt))
                hooks.enter_context(patch.object(model.pipe, "_encode_vae_image", observe_reference))
            result = timing.run(rec, model.run, image, req["prompt"], req["seed"], req["steps"],
                                req["cache"], True, stop_at_checkpoint, lambda: None)
    except TraceComplete:
        assert len(sigmas) == reference_steps
    finally:
        scheduler.step = step
        model.release()
    receipt = {"source_sha256": prior["reference_sha256"], "manifest_sha256": lock["manifest_sha256"],
               "request": req, "sigmas": sigmas, "pixels": image.width * image.height,
               "phases_s": rec.phases, "peak_allocated_gib": torch.cuda.max_memory_allocated() / lab.GIB,
               "peak_reserved_gib": torch.cuda.max_memory_reserved() / lab.GIB}
    if reference_steps:
        baseline = json.loads((OUT / "replay.json").read_text(encoding="utf-8"))
        assert sigmas == baseline["sigmas"][:reference_steps] and req == baseline["request"]
        receipt.update(observed, output_size=list(image.size))
    if reference_steps in (1, 5):
        assert result is None
        receipt["stopped_after_step"] = reference_steps
    else:
        result.save(out / "final.png")
        assert result.mode == "RGBA" and result.size == image.size and len(sigmas) == req["steps"]
    if not reference_steps:
        with Image.open(original) as im:
            reference = np.array(im.convert("RGBA"))
        actual = np.asarray(result)
        assert actual.shape == reference.shape and len(sigmas) == req["steps"]
        diff = np.abs(actual.astype(np.int16) - reference)
        receipt.update(matching_pixels=int((diff == 0).all(axis=2).sum()), max_channel_difference=int(diff.max()))
    (out / "replay.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


def supervised_run(out, reference_steps, crossed=None):
    # An interrupted run keeps its checkpoints. A second invocation cannot silently reroll it.
    out.mkdir(parents=True, exist_ok=False)
    command = [sys.executable, __file__, "worker"]
    if crossed:
        if crossed == "whole-vae" and reference_steps == 25:
            command.append("--whole-vae-full")
        else:
            command.extend(["--crossed-reference", crossed])
    elif reference_steps:
        command.append("--small-reference" if reference_steps == 5 else "--small-reference-full")
    with lab.CHILDREN.popen(command) as proc:
        sampler = lab.Sampler(proc.pid)
        dog = lab.Watchdog(300, 2400, time.monotonic())
        reason = None
        try:
            while proc.poll() is None:
                sample = sampler.sample()
                reason = dog.see(time.monotonic(), len(list(out.glob("step-*.safetensors"))),
                                 sample.get("cpu_s"), sample.get("io_read"), sample["available_ram_gib"])
                if reason:
                    break
                time.sleep(1)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            host = sampler.close()
            (out / "host.json").write_text(json.dumps({**host, "reason": reason, "exit_code": proc.returncode},
                                                      indent=2) + "\n", encoding="utf-8")
        if reason or proc.returncode:
            raise SystemExit(reason or proc.returncode)


def decode(out):
    import numpy as np
    from PIL import Image
    from safetensors.torch import load_file
    from studio.engine import qwen21
    from trace_panorama_vae import decode_latents

    replay = json.loads((out / "replay.json").read_text(encoding="utf-8"))
    with Image.open(FILES / "reference-217.png") as im:
        key = (np.asarray(im.convert("RGBA")) == [0, 255, 0, 255]).all(axis=2)
        width, height = im.size
    models = qwen21.load(lab.DATA / "models" / qwen21.FOLDER)
    try:
        vae = models.pipe.vae
        assert (vae.tile_sample_min_width, vae.tile_sample_min_height) == (256, 256)
        assert (vae.tile_sample_stride_width, vae.tile_sample_stride_height) == (192, 192)
        assert vae.spatial_compression_ratio == 16
        # At yaw 76 degrees the platform lies entirely in the requested fill region.
        # Keep the unblended 128-square interior of the tile starting at (1920, 768).
        box = (1984, 832, 2112, 960)
        assert key[832:960, 1984:2112].all()
        for index, sigma in enumerate(replay["sigmas"], 1):
            packed = load_file(out / f"step-{index:02}.safetensors")["prediction"].to("cuda")
            latents = models.pipe._unpack_latents(packed, height, width, models.pipe.vae_scale_factor)
            tile = decode_latents(models.pipe, latents[..., 48:64, 120:136])
            patch = tile.crop((64, 64, 192, 192))
            patch.save(out / f"platform-{index:02}.png")
            row = {"step": index, "sigma": sigma, "platform_box": list(box),
                   "platform_alpha_median": float(np.median(np.asarray(patch)[:, :, 3]))}
            if index in (1, 5, 10, 15, 20, 25):
                image = decode_latents(models.pipe, latents)
                assert image.mode == "RGBA" and image.size == (width, height)
                assert np.array_equal(image.crop(box), patch)
                if index == replay["request"]["steps"]:
                    with Image.open(out / "final.png") as final:
                        assert np.array_equal(image, final)
                image.save(out / f"step-{index:02}.png")
                region = np.asarray(image)[key]
                alpha = region[:, 3]
                changed = (region[:, 0] > 5) | (region[:, 1] < 250) | (region[:, 2] > 5)
                row.update(key_pixels=len(region), alpha_q10_median_q90=np.percentile(alpha, [10, 50, 90]).tolist(),
                           nearly_opaque_non_key_fraction=float(((alpha >= 245) & changed).mean()),
                           rgb_median=np.median(region[:, :3], axis=0).tolist())
            (out / f"step-{index:02}.json").write_text(json.dumps(row) + "\n", encoding="utf-8")
            print(json.dumps(row), flush=True)
    finally:
        models.release()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "worker", "decode"))
    reference = parser.add_mutually_exclusive_group()
    reference.add_argument("--small-reference", dest="reference_steps", action="store_const", const=5,
                           help="condition at 2048 × 1024 and stop after step 5")
    reference.add_argument("--small-reference-full", dest="reference_steps", action="store_const", const=25,
                           help="condition at 2048 × 1024 for all 25 steps")
    reference.add_argument("--crossed-reference", choices=("small-vision", "small-vae", "blurred-vae", "aligned-vae", "double-vae", "whole-vae"),
                           help="trace one prediction with an isolated vision, VAE or reference-position change")
    reference.add_argument("--whole-vae-full", action="store_true", help="encode the original reference whole and run all 25 steps")
    args = parser.parse_args()
    steps = 1 if args.crossed_reference else args.reference_steps
    out = OUT / (args.crossed_reference or {None: "", 5: "small-reference", 25: "small-reference-full"}[steps])
    if args.crossed_reference == "double-vae":
        out = OUT / "double-vae-single-copy"
    if args.crossed_reference == "whole-vae":
        out = OUT / "whole-vae-rowwise-hooks"
    if args.whole_vae_full:
        args.crossed_reference, steps, out = "whole-vae", 25, OUT / "whole-vae-full"
    if args.action == "decode":
        decode(out)
    elif args.action == "run":
        supervised_run(out, steps, args.crossed_reference)
    else:
        generate(out, steps, args.crossed_reference)
