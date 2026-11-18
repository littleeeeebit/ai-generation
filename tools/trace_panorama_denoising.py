"""Replay the frozen station outpaint once, then decode its saved Euler predictions separately."""

import argparse
import hashlib
import json
import sys
import time

import lab


MANIFEST = lab.DOCS / "panorama-station-two-views-4mp.manifest.json"
PREVIOUS = lab.DOCS / "results/20261118-station-two-views-4mp-pixels.json"
FILES = lab.RUNS / "20261118-station-two-views-4mp/outputs"
OUT = lab.ROOT / "artifacts/panorama/station-denoising-trace"


def generate():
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

    def capture(velocity, timestep, sample, **kwargs):
        result = step(velocity, timestep, sample, **kwargs)
        index = scheduler.step_index
        sigma = scheduler.sigmas[index - 1]
        # Extrapolate this flow prediction to sigma zero, with the scheduler's arithmetic.
        clean = (sample.float() - sigma * velocity).to(velocity.dtype)
        if index == req["steps"]:
            assert scheduler.sigmas[index] == 0 and torch.equal(clean, result[0])
        save_file({"prediction": clean.detach().cpu().contiguous()}, OUT / f"step-{index:02}.safetensors")
        sigmas.append(float(sigma))
        print(f"Saved prediction {index}/{req['steps']}", flush=True)
        return result

    rec = timing.Recorder()
    scheduler.step = capture
    try:
        result = timing.run(rec, model.run, image, req["prompt"], req["seed"], req["steps"],
                            req["cache"], True, lambda _: None, lambda: None)
    finally:
        scheduler.step = step
        model.release()
    result.save(OUT / "final.png")
    with Image.open(original) as im:
        reference = np.array(im.convert("RGBA"))
    actual = np.asarray(result)
    assert actual.shape == reference.shape and len(sigmas) == req["steps"]
    diff = np.abs(actual.astype(np.int16) - reference)
    receipt = {"source_sha256": prior["reference_sha256"], "manifest_sha256": lock["manifest_sha256"],
               "request": req, "sigmas": sigmas, "matching_pixels": int((diff == 0).all(axis=2).sum()),
               "pixels": image.width * image.height, "max_channel_difference": int(diff.max()),
               "phases_s": rec.phases, "peak_allocated_gib": torch.cuda.max_memory_allocated() / lab.GIB,
               "peak_reserved_gib": torch.cuda.max_memory_reserved() / lab.GIB}
    (OUT / "replay.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


def supervised_run():
    # An interrupted run keeps its checkpoints. A second invocation cannot silently reroll it.
    OUT.mkdir(parents=True, exist_ok=False)
    with lab.CHILDREN.popen([sys.executable, __file__, "worker"]) as proc:
        sampler = lab.Sampler(proc.pid)
        dog = lab.Watchdog(300, 2400, time.monotonic())
        reason = None
        try:
            while proc.poll() is None:
                sample = sampler.sample()
                reason = dog.see(time.monotonic(), len(list(OUT.glob("step-*.safetensors"))),
                                 sample.get("cpu_s"), sample.get("io_read"), sample["available_ram_gib"])
                if reason:
                    break
                time.sleep(1)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            host = sampler.close()
            (OUT / "host.json").write_text(json.dumps({**host, "reason": reason, "exit_code": proc.returncode},
                                                      indent=2) + "\n", encoding="utf-8")
        if reason or proc.returncode:
            raise SystemExit(reason or proc.returncode)


def decode():
    import numpy as np
    from PIL import Image
    from safetensors.torch import load_file
    from studio.engine import qwen21
    from trace_panorama_vae import decode_latents

    replay = json.loads((OUT / "replay.json").read_text(encoding="utf-8"))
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
            packed = load_file(OUT / f"step-{index:02}.safetensors")["prediction"].to("cuda")
            latents = models.pipe._unpack_latents(packed, height, width, models.pipe.vae_scale_factor)
            tile = decode_latents(models.pipe, latents[..., 48:64, 120:136])
            patch = tile.crop((64, 64, 192, 192))
            patch.save(OUT / f"platform-{index:02}.png")
            row = {"step": index, "sigma": sigma, "platform_box": list(box),
                   "platform_alpha_median": float(np.median(np.asarray(patch)[:, :, 3]))}
            if index in (1, 5, 10, 15, 20, 25):
                image = decode_latents(models.pipe, latents)
                assert image.mode == "RGBA" and image.size == (width, height)
                assert np.array_equal(image.crop(box), patch)
                if index == len(replay["sigmas"]):
                    with Image.open(OUT / "final.png") as final:
                        assert np.array_equal(image, final)
                image.save(OUT / f"step-{index:02}.png")
                region = np.asarray(image)[key]
                alpha = region[:, 3]
                changed = (region[:, 0] > 5) | (region[:, 1] < 250) | (region[:, 2] > 5)
                row.update(key_pixels=len(region), alpha_q10_median_q90=np.percentile(alpha, [10, 50, 90]).tolist(),
                           nearly_opaque_non_key_fraction=float(((alpha >= 245) & changed).mean()),
                           rgb_median=np.median(region[:, :3], axis=0).tolist())
            (OUT / f"step-{index:02}.json").write_text(json.dumps(row) + "\n", encoding="utf-8")
            print(json.dumps(row), flush=True)
    finally:
        models.release()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "worker", "decode"))
    args = parser.parse_args()
    if args.action == "decode":
        decode()
    elif args.action == "run":
        supervised_run()
    else:
        generate()
