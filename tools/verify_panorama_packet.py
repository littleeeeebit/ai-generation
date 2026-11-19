"""Check the tracked Panorama owner executions against the requested Git tree."""

import argparse
import hashlib
import json
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

from verify_panorama_local import SAMPLES, verify_edit, verify_sample

REPO = Path(__file__).resolve().parents[1]
PACKET = "docs/verification/evidence/panorama"
STATION = "docs/lab/results/panorama-reviewed-station.json"
FILES = {STATION, f"{PACKET}/offline.xml"} | {
    f"{PACKET}/{host}/{name}" for host in ("browser", "desktop")
    for name in ("receipt.json", "native-edit.json", "native-roundtrip.png")
}


def require_equivalent(changes):
    extra = set(changes) - FILES
    if extra:
        raise ValueError(f"Execution inputs changed after measurement: {sorted(extra)}")


def check(candidate):
    def git(*args):
        return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=REPO)

    def blob(path):
        return git("show", f"{candidate}:{path}")

    def report(path):
        return json.loads(blob(path))

    candidate = git("rev-parse", "--verify", candidate + "^{commit}").decode().strip()
    station = report(STATION)
    head = station["source"]["head"]
    assert re.fullmatch(r"[0-9a-f]{40}", head)
    git("merge-base", "--is-ancestor", head, candidate)
    require_equivalent(git("diff", "--no-renames", "--name-only", "-z", head, candidate).decode().split("\0")[:-1])
    pair, = station["comparisons"]
    prior = report("docs/lab/results/20261118-station-whole-reference-repeat.json")
    baseline = report("docs/lab/results/20261118-station-2mp.json")
    assert station["reported_by"] == station["source"] and not station["source"]["dirty"]
    assert pair["after_head"] == head and pair["before_head"] == baseline["source"]["head"]
    assert pair["prior_repeat_head"] == prior["source"]["head"]
    assert station["manifest_sha256"] == prior["manifest_sha256"] and station["lock"] == prior["lock"]
    assert station["counts"]["passed"] == station["denominator"] == 2
    cold, warm = pair["after"]
    assert cold["warmth"] != warm["warmth"] and cold["rgba_sha256"] == warm["rgba_sha256"]
    for run in (cold, warm):
        assert run["timings"]["steps"] == 25 and run["host"]["backend_rss_peak_gib"] > 0
        assert run["stored_tags"] > 0 and run["host"]["system_ram_available_min_gib"] >= 8
    catalog = {f["id"]: f for f in report("verification.json")["flows"]}
    for host in ("browser", "desktop"):
        path = f"{PACKET}/{host}"
        receipt, edit = (report(f"{path}/{name}.json") for name in ("receipt", "native-edit"))
        assert receipt["head"] == receipt["build_head"] == head and receipt["flow"] == "panorama-still-" + host
        expected = catalog[receipt["flow"]]["assertions"]
        assert [o["id"] for o in receipt["observations"]] == [a["id"] for a in expected]
        assert all(o["pass"] is True and o["actual"] for o in receipt["observations"])
        identity = next(o["actual"] for o in receipt["observations"] if o["id"] == "identity")
        assert edit["bundle"] in identity and head in identity
        verify_sample(blob(f"{SAMPLES}/coastal-station.png"), report(f"{SAMPLES}/generation.json"), edit["sample"])
        verify_edit(edit, dict(head=head, bundle=edit["bundle"], scene=edit["scene"], host=edit["host"],
                               desktop=host == "desktop", environment=receipt["environment_id"]))
        assert hashlib.sha256(blob(f"{path}/native-roundtrip.png")).hexdigest() == edit["export_sha256"]
        assert edit["requests"] and all(r in receipt["requests"] for r in edit["requests"])
        print(f"{receipt['flow']}: {identity}; {len(receipt['requests'])} HTTP observations; "
              f"native job {edit['job']['id']} returned asset {edit['sticker']['asset']}")
    suite = ET.fromstring(blob(f"{PACKET}/offline.xml")).find("testsuite")
    assert suite.attrib["name"] == "panorama-" + head and all(suite.attrib[k] == "0" for k in ("errors", "failures", "skipped"))
    cases = {t.attrib["name"].split("[")[0] for t in suite.findall("testcase")}
    assert {"test_receipt_requires_observed_build_host_and_actions", "test_native_edit_requires_one_generated_return",
            "test_station_comparison_requires_measured_head_and_matching_controls", "test_reviewed_tree_allows_only_retained_observations",
            "test_rejected_generation_preserves_storage", "test_capture_uses_original_text_to_image_pixels",
            "test_each_panorama_edit_releases_the_tagger_before_generation",
            "test_missing_panorama_tagger_refuses_submission_with_recovery",
            "test_panorama_edit_requires_stored_tags_for_completion",
            "test_partial_image_batch_leaves_nothing_and_retries_once"} <= cases
    print(f"Station ({station['host']['gpu']['name']}), baseline {pair['before_head']}: "
          f"{pair['before']['host']['backend_rss_peak_gib']:.2f} GiB RSS. "
          f"Measured {head}: " + ", ".join(
              f"job {r['job']} {r['warmth']} {r['host']['backend_rss_peak_gib']:.2f} GiB RSS "
              f"({r['host']['system_ram_available_min_gib']:.2f} GiB free)" for r in (cold, warm)))
    print(f"{candidate}: measured {head}, equivalent tracked inputs; 2 host/API edits, {suite.attrib['tests']} offline cases, 2 station trials")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", default="HEAD", nargs="?")
    check(parser.parse_args().candidate)
