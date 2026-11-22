"""Package previously inspected, agent-owned Freefield results for offline review."""
import argparse
import hashlib
import json
import os
import tempfile
import zipfile
from pathlib import Path

from verify_freefield_packet import ARCHIVE, REPO, historical_memory, verify_browser, verify_sample, verify_series


def pack_memory(run, destination):
    from image_benchmark import run_folder
    from measure_freefield_memory import pack

    destination = Path(destination)
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        staged = Path(scratch) / "packet.zip"
        pack(run, staged)
        with zipfile.ZipFile(staged, "a", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            for role in ("before", "after"):
                folder = run_folder(run) / role
                if (folder / "observer.csv").is_file():
                    for name in ("observer.csv", "observer.py"):
                        archive.write(folder / name, role + "/" + name)
        # Publish only a complete packet, keeping any existing evidence at this path.
        os.link(staged, destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("owner_head", nargs="?", help="Commit of the isolated browser run validating reuse")
    parser.add_argument("--memory", nargs=2, metavar=("RUN", "ZIP"), help="Package the paired process measurements")
    args = parser.parse_args()
    if args.memory and not args.owner_head:
        pack_memory(*args.memory)
        return
    if args.memory or not args.owner_head:
        parser.error("Choose an owner commit or --memory RUN ZIP")
    results = REPO / "artifacts/freefield/results"
    runs = REPO / "artifacts/panorama/character-scenes/results"
    index = json.loads((results / "browser-image-checks.json").read_bytes())
    lock = json.loads((REPO / "docs/lab/freefield.manifest.lock.json").read_bytes())
    locked_hashes = {v.removeprefix("sha256:") for v in lock["identity"]["models"].values()}
    mount = Path(os.environ.get("WIKI_VERIFICATION_ARTIFACTS", REPO / "artifacts/review"))
    owner = mount / "results/freefield" / args.owner_head
    observed = json.loads((owner / "browser.json").read_bytes())
    inventory = json.loads((REPO / "docs/lab/inventory.json").read_bytes())
    verify_browser(observed, args.owner_head, inventory, (owner / "output.png").read_bytes())
    verify_series(observed, lambda filename: (owner / filename).read_bytes())
    dest = mount / ARCHIVE
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "x", zipfile.ZIP_STORED) as archive:
        for name in ("browser.json", "output.png", "output-2.png", "output-3.png"):
            archive.write(owner / name, "validation/" + name)
        archive.write(results / "browser-image-checks.json", "index.json")
        archive.write(results / "catalogue-navigation.json", "forms.json")
        archive.write(results / "active-cancel-sampling/receipt.json", "controls/cancel.json")
        repair = results.parent / "download-repair"
        archive.write(repair / "receipt.json", "controls/download.json")
        archive.write(repair / "models/tokenizers/flux3/config.json", "controls/config.json")
        for entry, workflow in index["workflows"].items():
            for sample in workflow["samples"]:
                prefix = entry + "/" + sample["scene"]
                src = (runs / workflow["run"] / workflow["directory"] / sample["scene"]).resolve()
                assert src.is_relative_to(runs)
                archive.write(src / "receipt.json", prefix + "/receipt.json")
                for n in range(1, len(sample["outputs"]) + 1):
                    name = "output.png" if n == 1 else f"output-{n}.png"
                    archive.write(src / name, prefix + "/" + name)
        for name in ("encoder-allocations.csv", "worker-allocations.csv", "sign-allocations.csv", "clothing-memory.csv"):
            archive.write(results / name, "performance/" + name)
        for label, case in (("before", "streamed"), ("after", "worker")):
            src = runs / "freefield-stills-20261120" / ("chameleon-still-browser-" + case)
            for scene in ("greenhouse", "observatory", "ferry"):
                for name in ("receipt.json", "output.png"):
                    archive.write(src / scene / name, f"performance/{label}/{scene}/{name}")
    with zipfile.ZipFile(dest) as archive:
        for entry, workflow in index["workflows"].items():
            for sample in workflow["samples"]:
                verify_sample(archive, entry + "/" + sample["scene"], entry, sample, index["upstream"].split("@")[1],
                              4 if entry == "photodump" else 1, locked_hashes)
        print(historical_memory(archive))
    with dest.open("rb") as f:
        print(ARCHIVE, hashlib.file_digest(f, "sha256").hexdigest())

if __name__ == "__main__":
    main()
