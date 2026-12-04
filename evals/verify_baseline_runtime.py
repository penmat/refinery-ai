#!/usr/bin/env python3
"""Run evaluator-owned checks against exact candidate filesystem bytes.

Definitions and all referenced probes/expectations must be frozen outside the
agent workspace and listed as manifest inputs. The harness never checks out or
commits the candidate. A disposable Git snapshot supports older clone-based probes.
Build output and Git metadata are excluded; all remaining regular files, including
untracked and ignored source, are copied and hashed. Symlinks are refused.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import time
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any

EXCLUDED = {".git", ".refinery", "target", ".idea", ".venv", "__pycache__"}
OWNED_GROUP = False


def source_files(repository: Path) -> dict[str, str]:
    result = {}
    for directory, dirs, files in os.walk(repository, followlinks=False):
        dirs[:] = sorted(name for name in dirs if name not in EXCLUDED)
        root = Path(directory)
        for name in dirs + sorted(files):
            path = root / name
            if path.is_symlink():
                raise ValueError(f"Source symlink is not supported: {path}")
            if path.is_file():
                result[str(path.relative_to(repository))] = hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
    return result


def git(repository: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repository), *args], text=True).strip()


def snapshot_repository(
    repository: Path, destination: Path, *, git_snapshot: bool = False
) -> dict[str, str]:
    repository, destination = repository.resolve(), destination.resolve()
    if destination.is_relative_to(repository) or repository.is_relative_to(destination):
        raise ValueError("Snapshot output must be outside source checkout")
    original = source_files(repository)
    shutil.copytree(repository, destination, ignore=shutil.ignore_patterns(*sorted(EXCLUDED)))
    if source_files(destination) != original or source_files(repository) != original:
        raise ValueError("Source changed while creating snapshot")
    if git_snapshot:
        git(destination, "init", "-q")
        git(destination, "add", "--force", "--all")
        git(
            destination,
            "-c",
            "user.name=Refinery evaluator",
            "-c",
            "user.email=evaluator@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "--allow-empty",
            "-qm",
            "Exact current candidate filesystem snapshot",
        )
    return original


def validate_surefire(repository: Path, expected: list[list[str]]) -> dict[str, Any]:
    if not expected:
        raise ValueError("No expected tests: absent suites are unverified, not passing")
    observed: Counter[tuple[str, str]] = Counter()
    totals = dict.fromkeys(("tests", "failures", "errors", "skipped"), 0)
    reports = sorted(repository.glob("**/target/surefire-reports/TEST-*.xml"))
    for path in reports:
        suite = ET.parse(path).getroot()
        cases = suite.findall("testcase")
        counts = {key: int(suite.get(key, "-1")) for key in totals}
        if (
            suite.tag != "testsuite"
            or counts["tests"] != len(cases)
            or any(counts[key] != 0 for key in ("failures", "errors", "skipped"))
            or any(
                case.find(tag) is not None
                for case in cases
                for tag in ("failure", "error", "skipped")
            )
        ):
            raise ValueError(f"Failed, skipped or invalid test suite: {path}: {counts}")
        for case in cases:
            name, classname = case.get("name"), case.get("classname")
            if not name or not classname:
                raise ValueError(f"Testcase missing identity: {path}")
            observed[classname, name] += 1
        for key in totals:
            totals[key] += counts[key]
    wanted = Counter(tuple(case) for case in expected)
    if observed != wanted:
        raise ValueError(
            f"Expected tests did not execute exactly: missing={dict(wanted - observed)}, "
            f"unexpected={dict(observed - wanted)}"
        )
    return {**totals, "reports": [str(p) for p in reports]}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text())


def require_json(path: Path, expected: dict[str, Any]) -> None:
    data = read_json(path)
    for key, value in expected.items():
        current = data
        for component in key.split("."):
            current = current[component]
        if current != value:
            raise ValueError(f"Runtime evidence mismatch: {path}: {key}")


def terminate_group(group: int) -> None:
    """Terminate only a group created by this harness or its owned CLI session."""
    if group == os.getpid():
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        os.killpg(group, signal.SIGTERM)
        time.sleep(0.1)
        os.killpg(group, signal.SIGKILL)
    except ProcessLookupError:
        pass


def run_command(argv: list[str], cwd: Path, log: Path, timeout: int) -> int:
    with log.open("w") as stream:
        process = subprocess.Popen(
            argv,
            cwd=cwd,
            stdout=stream,
            stderr=subprocess.STDOUT,
            start_new_session=not OWNED_GROUP,
        )
        try:
            return process.wait(timeout=timeout)
        finally:
            if process.poll() is None:
                terminate_group(os.getpid() if OWNED_GROUP else process.pid)
                process.wait()


def execute(definition_path: Path, repository: Path, output: Path) -> dict[str, Any]:
    repository, output, definition_path = (
        repository.resolve(),
        output.resolve(),
        definition_path.resolve(),
    )
    if output.is_relative_to(repository) or definition_path.is_relative_to(repository):
        raise ValueError("Definitions and output must be outside candidate checkout")
    definition = read_json(definition_path)
    output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    result: dict[str, Any] = {
        "passed": False,
        "scope": definition["scope"],
        "commands": [],
        "limits": definition.get("limits", []),
        "checks": [],
    }
    snapshot = output / "repository"
    original: dict[str, str] | None = None
    try:
        if not __debug__ or os.environ.get("PYTHONOPTIMIZE", "0") not in {"", "0"}:
            raise ValueError("Runtime probes require enabled Python assertions")
        original = snapshot_repository(
            repository, snapshot, git_snapshot=definition.get("git_snapshot", False)
        )
        (output / "provenance.json").write_text(
            json.dumps(
                {
                    "repository": str(repository),
                    "source_files": original,
                    "definition_sha256": hashlib.sha256(definition_path.read_bytes()).hexdigest(),
                    "snapshot_revision": git(snapshot, "rev-parse", "HEAD")
                    if definition.get("git_snapshot")
                    else None,
                },
                indent=2,
            )
            + "\n"
        )
        for name, digest in definition.get("protected_sources", {}).items():
            if original.get(name) != digest:
                raise ValueError(f"Independent original test/source changed: {name}")
        for source, relative in definition.get("test_overlays", {}).items():
            target = snapshot / relative
            if not target.resolve().is_relative_to(snapshot) or "/src/test/" not in "/" + relative:
                raise ValueError(f"Original test overlay is not a test input: {relative}")
            if not target.is_file():
                raise ValueError(f"Original test input is missing: {relative}")
            shutil.copyfile(source, target)
        for source, relative in definition.get("fixtures", {}).items():
            target = snapshot / relative
            if not target.resolve().is_relative_to(snapshot) or target.exists():
                raise ValueError(f"Cannot replace source with evaluator fixture: {relative}")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        protected = source_files(snapshot)
        substitutions = {
            "snapshot": str(snapshot),
            "output": str(output),
            "revision": git(snapshot, "rev-parse", "HEAD")
            if definition.get("git_snapshot")
            else "",
        }
        for index, template in enumerate(definition["commands"]):
            argv = [argument.format_map(substitutions) for argument in template]
            code = run_command(
                argv, snapshot, output / f"command-{index}.log", definition.get("timeout", 1200)
            )
            result["commands"].append({"argv": argv, "exit_code": code})
            if source_files(snapshot) != protected or source_files(repository) != original:
                raise ValueError("Verification command modified protected source bytes")
            if code:
                raise ValueError(f"Verification command {index} exited {code}")
        validators = definition.get("validators", [])
        if not validators:
            raise ValueError("No independent runtime/test oracle supplied")
        for validator in validators:
            path = Path(validator["path"].format_map(substitutions))
            if validator["kind"] == "surefire":
                expected = read_json(Path(validator["expected"]))
                result["checks"].append(validate_surefire(path, expected))
            elif validator["kind"] == "json":
                require_json(path, validator["equals"])
                result["checks"].append(
                    {"artifact": str(path), "verified": list(validator["equals"])}
                )
            elif validator["kind"] == "zfile-policy":
                current = read_json(path)
                baseline = read_json(Path(validator["expected"]))
                for name in ("folder", "file"):
                    if current[name] != baseline[name]:
                        raise ValueError(f"WebDAV method inventory changed: {name}")
                for name in ("outside", "near-prefix", "unknown-in-dav"):
                    if current.get(name, {}).get("rejectedByMethodPolicy") is not True:
                        raise ValueError(f"Missing WebDAV method policy rejection: {name}")
                result["checks"].append({"artifact": str(path), "policy_controls": 3})
            else:
                raise ValueError(f"Unknown independent validator: {validator['kind']}")
        result["passed"] = True
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        ET.ParseError,
        subprocess.SubprocessError,
    ) as error:
        result["error"] = str(error)
    finally:
        if original is not None and source_files(repository) != original:
            result["passed"] = False
            result["error"] = "Input candidate source changed during verification"
    result["seconds"] = round(time.monotonic() - started, 2)
    (output / "report.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main() -> int:
    global OWNED_GROUP
    if os.getpgrp() != os.getpid():
        os.setsid()
    OWNED_GROUP = True
    signal.signal(signal.SIGTERM, lambda *_: terminate_group(os.getpid()))
    signal.signal(signal.SIGINT, lambda *_: terminate_group(os.getpid()))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--definition", required=True, type=Path)
    parser.add_argument("--repository", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = execute(args.definition, args.repository, args.output)
    print(json.dumps(result, indent=2), flush=True)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
