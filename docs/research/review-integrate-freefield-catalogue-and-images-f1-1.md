# Review research — F1, cycle 1

Draft research before the fix of review round 4 of PR #90, written 2026-11-23. It is not a verified fact or a shared rule: the review reads it with the fix.

## Problem

F1 remains open at dc5381b. R9 requires the round gate to establish sampled memory peaks and headroom across the full baseline and candidate job sequences, including engine changes. The candidate collector recorded a 7.500693-second gap against a five-second limit. The gate accepts the run using a second CSV whose execution the measurement driver does not record. Candidate continuity and the performance conclusions derived from that CSV remain unverified. [C4, C5, C6]

Trigger: recurrence, rounds 1, 2, 3, 4.

- [P1] [P1] tools/verify_freefield_packet.py:294 — an unbound observer trace replaces the measured collector when the collector misses the continuity requirement

## Failed fixes

- Round 1 → 2, 55f413e to b97b7c8. The original round command skipped Freefield on this mixed backend/frontend PR. The fix wired Freefield tests and packet verification into the gate and made the catalogue, download and cancellation evidence available through a configured archive. The legacy performance receipts identified jobs and outputs but lacked the Git build that produced them. Three current-build Z-Image jobs supplied a browser check, leaving the historical before/after and sustained-memory claims without a measured build. [C1]
- Round 2 → 3, b97b7c8 to 5906120. The new owner measured a clean checkout, live backend process and instance. That resolved build attribution. All 11 candidate workflows nevertheless used FLUX.3 Klein, and the baseline ran only three Chameleon jobs against 33 candidate jobs. Counting workflow names could establish repeated FLUX use while missing the model changes handled by the persistent queue worker. [C2]
- Round 3 → 4, 5906120 to dc5381b. Both builds ran the same 33 jobs across eight native stacks and two prompt writers. Registry transitions, requests and decoded pixels now support the workload comparison. The remaining failure arose when the packer appended an optional observer after measurement and the verifier selected it for every job window, peak and headroom summary. A complete-looking CSV could therefore satisfy continuity even when the driver-owned collector exceeded the limit. Round 4 has no subsequent fix in this cycle. [C3, C4, C5, C6]

## Sources

### S1 — Round gate selection

- URL: tools/verify_round.py
- Retrieved: 2026-11-23
- Locator: main(), lines 19–41
- Fragment: if freefield_selected(paths):
        check_freefield(head)
        tests.extend(FREEFIELD_TESTS)
- Applicability: Shows where the repaired gate selects evidence and tests for the reviewed head.
- Counterevidence: The current file shows the repaired selector. The original omission is described in the supplied round 1 review.
- Validation: A Freefield backend change should reach check_freefield(head) and propagate a failed performance check.

### S2 — Freefield execution and comparison report

- URL: docs/verification/freefield-images.md
- Retrieved: 2026-11-23
- Locator: Lines 7–35, 39–43 and 61–67
- Fragment: Their records lack a measured Git revision. The round checks their archive integrity and requires a separate build-bound performance comparison for R9. […] The candidate completed 33 generation jobs across 11 workflows that shared the FLUX.3 Klein engine. […] The candidate's original collector trace had a 7.501-second gap. Both raw traces and the observer source are in the packet.
- Applicability: Distinguishes the legacy receipts, repeated-FLUX comparison and later multi-engine run. Line 63 gives the owner's account of the observer.
- Counterevidence: The report describes an independent observer covering the run, and also records an earlier candidate attempt discarded after a 25.358-second gap.
- Validation: Compare each reported result with the corresponding role, driver-owned trace, inputs and job windows.

### S3 — Paired Freefield measurement driver

- URL: tools/measure_freefield_memory.py
- Retrieved: 2026-11-23
- Locator: DRIVER, run_job(), sample(), measure() and pack(), lines 24–33 and 83–183
- Fragment: identity = dict(head=head, implementation=tree, pid=process.pid, created=process.create_time(), instance=instance) […] sampler = pool.submit(sample, process, identity, stream, stop) […] names.extend(f"{role}/{name}" for name in ("host.json", "samples.csv"))
- Applicability: The driver obtains the live backend identity, starts the sampler, waits for it and names its raw output. Its before/after invocation does not launch an observer.
- Counterevidence: An external process could have observed the backend concurrently, as the owner reports.
- Validation: Trace every authoritative reading back to the sampler selected and completed by this invocation.

### S4 — Performance packet packer

- URL: tools/pack_freefield_results.py
- Retrieved: 2026-11-23
- Locator: pack_memory(), lines 13–28
- Fragment: pack(run, staged) […] if (folder / "observer.csv").is_file():
                    for name in ("observer.csv", "observer.py"):
                        archive.write(folder / name, role + "/" + name)
- Applicability: A local file's presence determines whether the packer appends the observer and its source after the driver's packet is complete.
- Counterevidence: The packer stages the archive and requires the observer source to be present when it copies the CSV. This protects packet completeness.
- Validation: Adding an observer file after measurement must have no power to change the R9 verdict.

### S5 — Freefield packet verifier

- URL: tools/verify_freefield_packet.py
- Retrieved: 2026-11-23
- Locator: verify_memory_build(), registry_transition(), process_samples(), memory_results() and check(), lines 171–355 and 405–425
- Fragment: samples = collector if observer is None else process_samples(observer, identity)
        gap = max(b[0]-a[0] for a, b in zip(samples, samples[1:]))
        assert gap <= 5_000_000_000, "Interrupted sampler"
- Applicability: The same selected samples feed job windows, transition headroom, peak private bytes, end RSS and the sustained summary. The collector's maximum gap is separately recorded.
- Counterevidence: The verifier parses the collector regardless of observer presence. It also checks build equivalence, registry transitions, paired outputs, the ZIP digest and equality with the tracked summary.
- Validation: Recompute each acceptance metric from the designated run-owned trace and require the round check to propagate any failure.

### S6 — Freefield evidence regression fixtures

- URL: backend/tests/test_freefield_evidence.py
- Retrieved: 2026-11-23
- Locator: Lines 267–321, 325–350 and 378–393
- Fragment: other = lines.copy() […] if change != "absent":
        files["after/observer.csv"] = b"\n".join(other)
    if change == "complete":
        result = verify()["after"]
- Applicability: The positive branch removes 60 collector rows, supplies a copy of the complete fixture rows as the observer, and expects verifier acceptance.
- Counterevidence: The fixture also expects rejection for an absent, late, interrupted or wrong-PID observer with the gapped collector, and for a low reserve in the collector.
- Validation: Reverse the copied-observer expectation for a gapped authoritative collector and retain a complete collector-only positive control.

### S7 — Tracked Freefield execution catalogue

- URL: docs/verification/freefield-executions.json
- Retrieved: 2026-11-23
- Locator: Legacy receipt qualification at lines 4–9, baseline at 951–956 and candidate at 1420–1425
- Fragment: "trace": "observer.csv",
        "maximum_gap_ns": 185754800,
        "collector_samples": 38769,
        "collector_maximum_gap_ns": 7500693000,
        "jobs": 33,
        "samples": 37692
- Applicability: Quantifies the verdict difference on the submitted candidate. The baseline lists samples.csv and a 4,596,273,100 ns maximum gap.
- Counterevidence: Both candidate streams contain more than 12,391 readings. Total count does not locate the gap or explain it.
- Validation: On the submitted summary, the collector continuity rule predicts failure only on the candidate side.

### S8 — W3C PROV-DM — Generation

- URL: https://www.w3.org/TR/prov-dm/#term-Generation
- Retrieved: 2026-11-23
- Locator: Section 5.1.3, Generation
- Fragment: Generation is the completion of production of a new entity by an activity.
- Applicability: The measurement creates the raw trace. Packaging consumes that trace and creates the ZIP. They are distinct activities.
- Counterevidence: PROV is a descriptive model. Its optional activity and time fields do not prescribe a benchmark evidence format.
- Validation: Identify the actual producing invocation for every stream used to decide R9.

### S9 — SLSA v1.2 — Verifying artifacts

- URL: https://slsa.dev/spec/v1.2/verifying-artifacts
- Retrieved: 2026-11-23
- Locator: How to verify, Step 1, lines 67–72 and 103–112
- Fragment: First, check the SLSA Build level by comparing the artifact to its provenance and the provenance to a preconfigured root of trust.
- Applicability: Supports checking who produced the trace in addition to checking its digest. Here the existing measurement driver is the proposed trusted producer.
- Counterevidence: SLSA addresses build artifacts and assumes trust in the build platform. It supplies neither a sampler nor the five-second criterion.
- Validation: Check the raw trace against a receipt from the run owner before using its contents for acceptance.

## Claims

- C1 (interpretation; S1, S2, S5, S7): The first repair established Freefield gate selection and archive access. The historical performance receipts and three current Z-Image repetitions had different evidentiary scope.
- C2 (interpretation; S2, S3): The second repair tied measurements to a live build and process. The three-job baseline and FLUX-only 33-job candidate left cross-engine resource lifetimes unmeasured.
- C3 (source; S2, S3, S5): The multi-engine comparison records 33 paired jobs per role, observed registry changes, matching requests and decoded outputs under matched run conditions.
- C4 (source; S3, S4, S5): The driver starts the collector. The packer separately appends optional observer files. The verifier checks both streams' row invariants and uses the observer when present for continuity and derived performance measurements.
- C5 (source; S6): The existing test expects copied rows to satisfy the observer path without a second sampler invocation.
- C6 (source; S2, S5, S7): The owner reports a concurrent observer. The tracked candidate gaps are 7.500693 seconds for the collector and 0.1857548 seconds for the observer, against a five-second acceptance limit. The baseline collector gap is 4.5962731 seconds.
- C7 (interpretation; S3, S4, S5, S8, S9): The missing evidence is the link from the selected trace's bytes to its producing measurement invocation. Archive integrity, plausible rows and archived source cannot supply that link after collection.
- C8 (interpretation; S1, S2, S3, S4, S5, S6, S7, S9): Making the driver-owned trace authoritative closes the observed acceptance path. A gapped collector with a complete sidecar is the decisive negative control, and a fresh paired run is the positive runtime check.

## Core theory

A file has a producing activity. A later activity can consume that file and produce an archive. Verifying the archive digest establishes which bytes were packaged. Attributing those bytes to a measurement also requires evidence from the activity that produced them. W3C PROV supplies the distinction between generation and use. SLSA describes the related verification principle of checking an artifact against provenance and checking the provenance against a trusted producer. The application to this benchmark is an interpretation. [C7]

## Applicability

The smallest repair is to make the driver's samples.csv authoritative for both roles. Apply the five-second maximum gap, first-to-last job coverage, inter-job headroom, per-job peaks and final comparison to that same trace. An optional observer can remain diagnostic. Keep the build, registry, input and decoded-output checks already in place. If a separate sampling process is needed, make it the designated collector before the jobs start. Have the driver launch it against the verified backend PID and creation time, wait for readiness, join it after the last gallery visit, and record its successful exit and raw trace digest with the run. The packer can then verify and copy those bytes. [C3, C4, C7, C8]

## Hypothesis

The recurring mistake was accepting evidence for a narrower claim than the gate reported. The latest instance has a precise cause: measure() owns the backend and samples.csv, but archive membership decides which trace memory_results() uses. No measurement-time record connects the optional observer's invocation and output bytes to that run. The existing positive test exposes the distinction by constructing the accepted second trace without starting an observer. [C4, C5, C7]

## Counterevidence

- The owner report says the observer read the candidate's Windows process table and buffered readings in RAM. It gives a concrete PID, backend instance, duration and sample count. A real observer is consistent with the evidence. The finding concerns what the gate can establish about its execution. [C6]
- The verifier already checks head, instance, PID, timestamp order, sample count and the 10 GiB physical/commit floor on both CSVs. A low reserve recorded by the collector still fails. The five-second gap and job-window calculations are the checks transferred to the selected trace. [C4, C5]
- The baseline collector's largest interval was 4.5962731 seconds. The matched outputs and observed engine transitions also have evidence independent of the candidate observer. The gap leaves the candidate's sustained-memory claim unresolved. [C3, C6]

## Alternatives

- A second sampler is a viable design when its lifecycle and output are owned by the measurement driver. It adds coordination and evidence requirements, so first test whether the existing collector can complete the sequence within its sampling limit. [C8]
- Hashing observer.py and observer.csv during packaging, or comparing more identity columns inside the CSV, would improve checks on the packaged files. Those checks still cannot establish when the sampler ran or which process it observed. [C4, C5, C7]
- Increasing the gap limit, interpolating missing readings or combining the two traces after inspection would change the claim being tested. High sample counts on either side of a gap cannot recover the memory readings inside it. [C4, C6, C8]

## Experiment

First isolate memory_results() from the outer ZIP checksum using the existing in-memory fixture. With a six-second gap in the collector, both the collector-only case and the case with a complete copied observer must fail for the interrupted collector. A complete driver-owned trace must pass without an observer. Keep the negative cases for low headroom between jobs, wrong process identity and incomplete engine coverage. Then evaluate the submitted packet under the revised rule: the predicted result is a candidate continuity failure at 7.500693 seconds, while the baseline clears that particular check. For positive runtime evidence, run one fresh three-scene image benchmark through the existing driver, using the same inputs, 11-workflow order and working-set limit for both builds. Require 33 matched jobs per role, the observed registry transitions, matching requests and decoded pixels, at least 12,391 samples per role, at most five seconds between readings, and at least 10 GiB of both physical and commit headroom throughout the sampled sequence. Recompute the peak-private and warm-RSS comparisons from those traces and verify the packaged result through the round gate. A passing result with a gapped authoritative collector would refute the repair. [C3, C4, C5, C6, C8]

## Result

At research revision `d05d22a`, `test_only_the_driver_collector_can_establish_continuity` returned two passes and two failures. A copied sidecar allowed an interrupted collector on either role. I then evaluated the raw `dc5381b` packet under the collector-only continuity rule before adding the run receipt requirement. Its 66,193 baseline readings had a maximum gap of 4.5962731 seconds. Its 38,769 candidate readings failed at 7.500693 seconds.

With the fix at `ee4024fd8c63696dea7b339b738c38bc252637d8`, `test_only_the_driver_collector_can_establish_continuity` passed all four cases. `test_packing_and_verification_require_the_recorded_collector_bytes` passed for both roles. The fresh run produced 33 matching requests and decoded outputs per build. The baseline driver recorded 37,271 readings across 4,409.510 seconds, largest interval 0.444507 seconds. The candidate recorded 45,313 readings across 6,022.298 seconds, largest interval 0.848757 seconds. Minimum physical / commit headroom was 17.178 / 17.615 GiB before and 14.039 / 22.415 GiB after. Both traces matched their measurement-time digests during packing and replay. The selected packet is `f86434e98ff88a968f3cd90c76ab61d0c65f50d46ec78a62261c4f03980beac8`. The server owns the round command.

## Unresolved limits

The original research draft preceded the experiment recorded above. The cause of the sampling stall, the observer's actual launch history and the memory values inside the collector gap remain unknown. Even a passing rerun establishes sampled extrema at the specified cadence. The comparison measures the worker and encoder changes together under the recorded 18 GiB working-set limit. [C3, C6, C8]
