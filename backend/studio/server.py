"""Entry point: `python -m studio.server [--port N] [--exit-on-stdin-eof]`.

Binds one socket, hands that same socket to uvicorn, and prints `STUDIO_READY port=<n>` to stdout
only once uvicorn is listening (after lifespan startup). stdout carries nothing else; logs go to stderr.
Exits 0, or 75 after POST /restart (the Tauri shell starts it again).
"""

import argparse
import asyncio
import logging
import os
import socket
import sys
import threading

import uvicorn

from studio import settings as settings_mod
from studio.api.app import create_app
from studio.engine.catalogue import TAGGER
from studio.engine.detect import FaceDetector
from studio.engine.llm import Expander
from studio.engine.preprocess import Depth, DWPose, Rtmw
from studio.engine.registry import default_registry
from studio.engine.sam import Sam
from studio.engine.tagger import Tagger
from studio.pipelines.base import registry
from studio.pipelines.control_extract import ControlExtract
from studio.pipelines.detail_face import DetailFace, FaceDetailer
from studio.pipelines.freefield import DepthMap, Invert, RemoveBackground, SolidColor, reference_edits
from studio.pipelines.h3 import FL2VAH3, I2VAH3, T2VAH3, Ref2VAH3
from studio.pipelines.i2i_anima import I2IAnima
from studio.pipelines.i2v_wan22 import I2VWan22
from studio.pipelines.inpaint_anima import InpaintAnima
from studio.pipelines.sam_mask import SamMask
from studio.pipelines.panorama_edit import PanoramaEdit
from studio.pipelines.panorama_video import PanoramaVideo
from studio.pipelines.panorama_crossview import PanoramaCrossView
from studio.pipelines.panorama_reconstruct import PanoramaReconstruct
from studio.pipelines.hybrid import HybridCrop, HybridMask, HybridComposite
from studio.recipes.hybrid import ComicHybrid
from studio.pipelines.t2i_anima import T2IAnima
from studio.pipelines.t2i_moss import T2IMoss
from studio.pipelines.tag_backfill import TagBackfill
from studio.pipelines.upscale_seedvr2 import UpscaleSeedVR2, cli_command
from studio.pipelines.video_retime import VideoRetime
from studio.recipes.character import CharacterReference
from studio.recipes.comic import (
    ComicBalloonArt,
    ComicBalloonComposite,
    ComicBalloonCrop,
    ComicBeats,
    ComicBubbles,
    ComicColour,
    ComicColourMatch,
    ComicCompare,
    ComicCrop,
    ComicLayout,
    ComicPageCut,
    ComicPageScaffold,
    ComicPages,
    ComicPanels,
    ComicPoseBench,
    ComicPoseCapture,
    ComicPoseSamples,
    ComicUpscale,
)
from studio.recipes.t2v_anima_h3 import T2VAnimaH3
from studio.recipes.t2v_anima_wan import T2VAnimaWan


def watch_stdin_shutdown(on_eof) -> None:
    if sys.platform == "win32":
        # OpenBLAS DLL initialization can deadlock behind an active stdin read on Windows.
        import scipy.linalg  # noqa: F401

    def watch():
        sys.stdin.read()
        on_eof()

    threading.Thread(target=watch, daemon=True).start()


async def serve(app, port: int, exit_on_stdin_eof: bool) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", port))
    server = uvicorn.Server(uvicorn.Config(app, log_config=None))
    app.state.shutdown = lambda: setattr(server, "should_exit", True)  # POST /restart
    task = asyncio.create_task(server.serve(sockets=[sock]))
    while not server.started:
        if task.done():
            return await task  # startup failed; surface its exception
        await asyncio.sleep(0.05)
    print(f"STUDIO_READY port={sock.getsockname()[1]}", flush=True)
    if exit_on_stdin_eof:
        # The launcher holds our stdin; if it dies without killing us, EOF arrives and we exit.
        watch_stdin_shutdown(lambda: setattr(server, "should_exit", True))
    await task


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--exit-on-stdin-eof", action="store_true")
    args = ap.parse_args()
    # Before the first CUDA allocation, which is when torch reads it: one growing segment instead
    # of fixed cached blocks, so fragments a long clip leaves reserved but free don't push the next
    # phase past the 10 GB card (phase 9, .wiki/h3-low-vram.md). Works on Windows since torch 2.14.
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    settings = settings_mod.load()
    expander = Expander(settings)
    tagger = Tagger(settings.tagger_dir)  # a small model of the registry: beside Anima on the GPU
    # One detector for every pipeline that details faces; it lives as long as the process.
    detailer = FaceDetailer(FaceDetector(settings.face_detector_path), settings.lllite_inpaint_path)
    anima = {"expander": expander, "tags_path": settings.tags_path, "control_weights": settings.control_weights}
    rtmw = Rtmw(settings.rtmw_dir)  # the pose extractor's, and comic.bubbles' body boxes
    sam = Sam(settings.sam_dir)
    app = create_app(
        settings,
        registry(
            DepthMap(), Invert(), RemoveBackground(), SolidColor(), *reference_edits(),
            PanoramaEdit(),
            PanoramaReconstruct(),
            PanoramaVideo(),
            PanoramaCrossView(),
            T2IAnima(**anima, detailer=detailer),
            T2IMoss(),
            I2IAnima(**anima, detailer=detailer),
            InpaintAnima(**anima, lllite_path=settings.lllite_inpaint_path),
            DetailFace(**anima, detailer=detailer, tagger=tagger),
            SamMask(sam),
            HybridCrop(), HybridMask(), HybridComposite(),
            ComicHybrid(settings, detailer.detector, rtmw, sam, tagger),
            ControlExtract(DWPose(settings.dwpose_dir), Depth(settings.depth_dir), rtmw),
            UpscaleSeedVR2(cli_command(settings.seedvr2_code_dir), settings.seedvr2_weights_dir, settings.sage),
            I2VWan22(expander, tagger),
            VideoRetime(),
            T2VAnimaWan(),
            I2VAH3(expander, tagger),
            FL2VAH3(expander, tagger),
            T2VAH3(expander),
            Ref2VAH3(expander),
            T2VAnimaH3(),
            CharacterReference(),
            ComicCrop(detailer.detector),
            ComicPageCut(),
            ComicPageScaffold(),
            ComicColour(),
            ComicColourMatch(),
            ComicUpscale(),
            ComicBalloonArt(settings.data_dir, detailer.detector, rtmw),
            ComicBalloonCrop(),
            ComicBalloonComposite(),
            ComicBubbles(detailer.detector, rtmw, tagger),
            ComicBeats(expander),
            ComicPages(expander),
            ComicPanels(expander),
            ComicLayout(settings=settings),
            ComicCompare(settings=settings),
            ComicPoseSamples(),
            ComicPoseBench(settings),
            ComicPoseCapture(),
            TagBackfill(tagger, settings.data_dir),
        ),
        default_registry(settings, before_gpu=expander.free_gpu, smalls={TAGGER: tagger}),
        expander,
        tagger,
    )
    asyncio.run(serve(app, args.port, args.exit_on_stdin_eof))
    sys.exit(app.state.exit_code)  # RESTART_EXIT after POST /restart: the shell starts us again


if __name__ == "__main__":
    main()
