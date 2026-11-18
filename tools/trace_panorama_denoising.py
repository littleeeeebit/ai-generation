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
            if reference_steps:
                pipeline = type(model.pipe)
                call, prompt, encode = pipeline.__call__, model.pipe.encode_prompt, model.pipe._encode_vae_image
                small = image.resize((2048, 1024), Image.Resampling.LANCZOS)
                vae_image = image if crossed == "small-vision" else small
                if crossed == "blurred-vae":
                    # Same 90 x 180 latent grid and positions; only 2 MP detail survives.
                    vae_image = small.resize(image.size, Image.Resampling.LANCZOS)
                vision_image = image if crossed in ("small-vae", "blurred-vae") else small

                def smaller_condition(pipe, **kwargs):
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
                        retained = embeddings[~slots].contiguous()
                        observed.update(vision_slots=len(positions), latent_slots=count, first_slot=first,
                                        retained_text_tokens=len(retained),
                                        text_embedding_sha256=hashlib.sha256(retained.view(torch.uint8).cpu().numpy().tobytes()).hexdigest())
                        blank = embeddings.new_zeros((1, count, embeddings.shape[-1]))
                        embeddings = torch.cat([embeddings[:, :first], blank, embeddings[:, last:]], dim=1)
                        slots = torch.cat([slots[:, :first], slots.new_ones((1, count)), slots[:, last:]], dim=1)
                        assert torch.equal(embeddings[~slots], retained)
                    return embeddings, mask, slots

                def observe_reference(tensor, generator):
                    observed["vae_reference_shape"] = list(tensor.shape)
                    assert observed["vae_reference_shape"] == [1, 4, 1, vae_image.height, vae_image.width]
                    return encode(tensor, generator)

                hooks.enter_context(patch.object(pipeline, "__call__", smaller_condition))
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
    reference.add_argument("--crossed-reference", choices=("small-vision", "small-vae", "blurred-vae"),
                           help="shrink only the named conditioning branch (blurred-vae keeps the 4 MP grid) "
                                "and trace one Euler prediction")
    args = parser.parse_args()
    steps = 1 if args.crossed_reference else args.reference_steps
    out = OUT / (args.crossed_reference or {None: "", 5: "small-reference", 25: "small-reference-full"}[steps])
    if args.action == "decode":
        decode(out)
    elif args.action == "run":
        supervised_run(out, steps, args.crossed_reference)
    else:
        generate(out, steps, args.crossed_reference)
