"""A stand-in for SeedVR2's CLI (tests only): its arguments, its batch lines, a known result.

FAKE_SEEDVR2 = ok (default) | fail | hang. `hang` starts a child, writes "<own pid> <child pid>"
to FAKE_SEEDVR2_PIDS and waits to be killed.
"""

import argparse
import os
import subprocess
import sys
import time

import imageio_ffmpeg
from PIL import Image

ap = argparse.ArgumentParser()
ap.add_argument("input")
ap.add_argument("--output")
ap.add_argument("--output_format")
ap.add_argument("--resolution", type=int)
ap.add_argument("--max_resolution", type=int, default=0)  # any side, as the CLI caps it (0: none)
ap.add_argument("--chunk_size", type=int, default=0)
args, _ = ap.parse_known_args()
mode = os.environ.get("FAKE_SEEDVR2", "ok")

if mode == "fail":
    for i in range(30):
        print(f"line {i}", file=sys.stderr)
    sys.exit(3)
if mode == "hang":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    with open(os.environ["FAKE_SEEDVR2_PIDS"], "w") as f:
        f.write(f"{os.getpid()} {child.pid}")
    print("Encoding batch 1/2", flush=True)
    time.sleep(120)

chunks = 2 if args.chunk_size else 1  # streaming logs each chunk, then its phases
for c in range(1, chunks + 1):
    if args.chunk_size:
        print(f"🎬 [INFO] Chunk {c}/{chunks}: {args.chunk_size} new + 0 context frames", flush=True)
    for phase in ("Encoding", "Upscaling", "Decoding", "Post-processing"):
        for i in (1, 2):
            print(f"🔄 [INFO] {phase} batch {i}/2", flush=True)
if args.output_format == "png":
    with Image.open(args.input) as im:
        k = args.resolution / min(im.size)
        if args.max_resolution:
            k = min(k, args.max_resolution / max(im.size))
        im.resize((round(im.width * k), round(im.height * k))).save(args.output)
else:  # frames only, MPEG-4 part 2, as the CLI's OpenCV writer leaves them
    subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-y", "-i", args.input,
         "-vf", f"scale=-2:{args.resolution}", "-an", "-c:v", "mpeg4", args.output],
        check=True,
    )  # fmt: skip
