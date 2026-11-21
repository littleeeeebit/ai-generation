"""Package previously inspected, agent-owned Freefield results for offline review."""
import hashlib
import json
import os
import zipfile
from pathlib import Path

from verify_freefield_packet import ARCHIVE, REPO, memory_results, verify_sample

def main():
    results = REPO / "artifacts/freefield/results"
    runs = REPO / "artifacts/panorama/character-scenes/results"
    index = json.loads((results / "browser-image-checks.json").read_bytes())
    lock = json.loads((REPO / "docs/lab/freefield.manifest.lock.json").read_bytes())
    locked_hashes = {v.removeprefix("sha256:") for v in lock["identity"]["models"].values()}
    mount = Path(os.environ.get("WIKI_VERIFICATION_ARTIFACTS", REPO / "artifacts/review"))
    dest = mount / ARCHIVE
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "x", zipfile.ZIP_STORED) as archive:
        archive.write(results / "browser-image-checks.json", "index.json")
        archive.write(results / "catalogue-navigation.json", "forms.json")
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
        print(memory_results(archive))
    with dest.open("rb") as f:
        print(ARCHIVE, hashlib.file_digest(f, "sha256").hexdigest())

if __name__ == "__main__":
    main()
