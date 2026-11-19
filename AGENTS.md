# Repository instructions

Write text files in UTF-8 without a byte order mark.

## Benchmarks that use images

Run every image-input benchmark through `tools/image_benchmark.py` or the autonomous lab's `run` command. The benchmark starts by generating three new, distinct character scenes. Use the same three inputs for every candidate, setting and comparison in that run. Keep the prompts relevant to what the benchmark should reveal. Select a new run ID for a new benchmark. Resume an interrupted run with its existing ID.

Studio generates three MOSS Base originals at 1024 × 1024 and 50 steps, then redraws each through Anima at 30 steps and strength 0.6 with the artist tag `@wagashi \(dagashiya\)`. Save the originals, redraws, parent IDs, seeds and per-image outcomes in the run's ignored `results/` directory. Inspect a comparison of all three and report failures per image.

A command-line benchmark receives its input and output directory through `{image}` and `{output}` arguments or the `STUDIO_BENCHMARK_IMAGE` and `STUDIO_BENCHMARK_OUTPUT` environment variables. An image-based lab workload specifies its primary image in `image_input` when the request or scene does not identify it unambiguously.

```text
python tools/image_benchmark.py --case <case> -- <benchmark command> {image} {output}
```

For a new subject set, supply three objects with `name`, a MOSS scene `prompt` and Anima `tags` through `--scenes`. Numerical projection fixtures and byte-for-byte historical replays have separate acceptance checks.
