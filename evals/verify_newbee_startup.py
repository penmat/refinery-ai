#!/usr/bin/env python3
"""Start actual migrated Newbee with real services/mappers and a never-connect datasource."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from verify_migrated_swagger import BASELINES, EXCLUDED, ROOT, git_output, source_files

from refinery_ai.jdks import JdkResolver

FIXTURE = ROOT / "tests/fixtures/documentation/runtime-real/NewbeeApplicationStartupTest.java"
TEST_PATH = Path("src/test/java/refinery/verification/NewbeeApplicationStartupTest.java")
SUITE = "refinery.verification.NewbeeApplicationStartupTest"
TESTS = {
    "bindsAllActualMappersWithoutDatabaseConnections",
    "servesAllOriginalDocumentationWithActualMvcAndServices",
}


def execute(repository: Path, output: Path, *, offline: bool) -> dict[str, Any]:
    if output.is_relative_to(repository):
        raise ValueError("Output must be outside the input repository")
    if (repository / TEST_PATH).exists():
        raise ValueError("Input already contains the startup probe")
    original = source_files(repository)
    output.mkdir(parents=True, exist_ok=False)
    destination = output / "repository"
    shutil.copytree(repository, destination, ignore=shutil.ignore_patterns(*sorted(EXCLUDED)))
    if source_files(destination) != original:
        raise RuntimeError("Source changed while copying")
    target = destination / TEST_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(FIXTURE, target)
    shutil.copyfile(BASELINES / "newbee.json", output / "baseline.json")
    provenance = {
        "source_repository": str(repository),
        "source_commit": git_output(repository, "rev-parse", "HEAD"),
        "source_files": original,
        "fixture_sha256": hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
        "scope": (
            "Actual application context with real services/mappers; "
            "no database credentials or SQL execution"
        ),
    }
    (output / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")
    result: dict[str, Any] = {"passed": False, "tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    started = time.monotonic()
    try:
        jdk = JdkResolver().find(21)
        command = ["mvn", "--batch-mode", "--no-transfer-progress"]
        if offline:
            command.append("--offline")
        command.extend(
            [
                "test",
                f"-Dtest={SUITE}",
                "-DfailIfNoTests=true",
                "-DskipTests=false",
                "-Dmaven.test.skip=false",
                f"-Drefinery.artifacts={output}",
            ]
        )
        result["command"] = command
        with (output / "maven.log").open("w") as log:
            process = subprocess.run(
                command,
                cwd=destination,
                env=jdk.environment(),
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=1200,
                check=False,
            )
        result["exit_code"] = process.returncode
        suite = ET.parse(destination / "target/surefire-reports" / f"TEST-{SUITE}.xml").getroot()
        for key in ("tests", "failures", "errors", "skipped"):
            result[key] = int(suite.get(key, "0"))
        result["test_errors"] = [
            entry.get("message", "")
            for case in suite.findall("testcase")
            for entry in list(case)
            if entry.tag in {"failure", "error"}
        ]
        if (output / "runtime.json").exists():
            result["runtime"] = json.loads((output / "runtime.json").read_text())
        cases = suite.findall("testcase")
        if (
            process.returncode != 0
            or suite.get("name") != SUITE
            or len(cases) != 2
            or {case.get("name") for case in cases} != TESTS
            or any(case.get("classname") != SUITE for case in cases)
            or any(
                case.find(tag) is not None
                for case in cases
                for tag in ("failure", "error", "skipped")
            )
            or any(
                result[key] != value
                for key, value in {"tests": 2, "failures": 0, "errors": 0, "skipped": 0}.items()
            )
        ):
            raise ValueError(
                "Actual application startup test suite did not pass both required tests"
            )
        evidence = {
            name: json.loads((output / name).read_text())
            for name in (
                "runtime.json",
                "database-isolation.json",
                "mappers.json",
                "api-docs.json",
                "documented-routes.json",
            )
        }
        if evidence["runtime.json"].get("javaVersion", "").split(".")[0] != "21":
            raise ValueError("Actual application did not run with Java 21")
        if evidence["database-isolation.json"] != {
            "connectionAttempts": 0,
            "realDatabaseConfigured": False,
            "serviceMocks": 0,
        }:
            raise ValueError("Application probe did not preserve database/service isolation")
        if len(evidence["mappers.json"]) != 13:
            raise ValueError("Application did not bind all 13 actual mapper interfaces")
        baseline = json.loads((BASELINES / "newbee.json").read_text())
        if evidence["documented-routes.json"] != sorted(baseline["routes"]):
            raise ValueError("Application documentation lost original routes")
        copied = source_files(destination)
        copied.pop(str(TEST_PATH), None)
        if copied != original or source_files(repository) != original:
            raise ValueError("Original source inputs changed during startup verification")
        result["passed"] = True
        result["mappers"] = 13
        result["operations"] = len(evidence["documented-routes.json"])
        result["database_connection_attempts"] = 0
        result["service_mocks"] = 0
    except (OSError, ValueError, RuntimeError, ET.ParseError, subprocess.SubprocessError) as error:
        result["error"] = str(error)
    result["seconds"] = round(time.monotonic() - started, 2)
    result["provenance"] = str(output / "provenance.json")
    result["maven_log"] = str(output / "maven.log")
    (output / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    result = execute(args.repository.resolve(), args.output.resolve(), offline=args.offline)
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
