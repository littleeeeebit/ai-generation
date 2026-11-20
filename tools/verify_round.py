"""Run bounded checks on the proposed changes; the server records the candidate's verdict."""

import json
import subprocess
import sys
import tomllib
from fnmatch import fnmatchcase

from verify_panorama_packet import FILES, REPO, check
from verify_timeline_packet import TESTS as TIMELINE_TESTS, check as check_timeline, selected as timeline_selected
from verify_world_packet import FOCUSED, check as check_world, selected_paths


def main():
    def git(*args):
        return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=REPO)

    head = git("rev-parse", "HEAD").decode().strip()
    base = git("merge-base", "origin/main", head).decode().strip()
    scope = ("--", ".", ":(exclude).wiki/decisions/**", ":(exclude).wiki/memory/**")
    git("-c", "core.whitespace=cr-at-eol", "diff", "--check", base, head, *scope)
    paths = set(git("diff", "--no-renames", "--name-only", "-z", base, head, *scope).decode().split("\0")[:-1])
    if paths & FILES:
        check(head)
    tests = []
    if selected_paths(paths):
        check_world(head)
        tests.extend(FOCUSED)
    if timeline_selected(paths, json.loads((REPO / "verification.json").read_bytes())["flows"]):
        check_timeline(head)
        tests.extend(TIMELINE_TESTS)
    if tests:
        subprocess.run([sys.executable, "-m", "pytest", "-q", *tests], cwd=REPO, check=True)
    # Retain the adapter's fast path for frontend-only changes.
    frontend = tomllib.loads((REPO / ".wiki/adapter.toml").read_text(encoding="utf-8"))["checks"]["frontend"]
    if paths and all(any(fnmatchcase(p, pattern) for pattern in frontend["paths"]) for p in paths):
        subprocess.run(frontend["cmd"], cwd=REPO, shell=True, check=True)
    print(f"Round checks passed for {head} against {base}")


if __name__ == "__main__":
    main()
