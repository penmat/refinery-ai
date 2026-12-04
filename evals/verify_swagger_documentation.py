#!/usr/bin/env python3
"""Compile converted corpus documentation and request real MVC /v3/api-docs.

Run with the project Python environment, for example:
    python evals/verify_swagger_documentation.py --offline

This intentionally isolates documentation from databases and business services.
Original corpus configurations are used verbatim before conversion; controller
fixtures model their annotation and argument shapes, not the entire applications.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "documentation"
sys.path.insert(0, str(ROOT / "src"))

from refinery_ai.documentation_support import convert_source  # noqa: E402
from refinery_ai.jdks import JdkResolver, java_major  # noqa: E402

SCENARIOS = ("flight", "newbee", "flight-ant")


def prepare_project(destination: Path, scenario: str, *, baseline: bool) -> None:
    """Keep all generated files/build outputs out of the tracked fixtures."""
    shutil.copytree(FIXTURES / "runtime", destination, ignore=shutil.ignore_patterns("target"))
    if scenario == "newbee":
        original = FIXTURES / "NewbeeSwagger3Config.java"
        target = destination / "src/main/java/ltd/newbee/mall/config/Swagger3Config.java"
    else:
        original = FIXTURES / "FlightBookingSwaggerConfig.java"
        target = destination / "src/main/java/com/dxbair/services/flightbooking/SwaggerConfig.java"
    source = original.read_text(encoding="utf-8")
    if scenario == "flight-ant":
        # Extra bounded-selector case: preserve the original Flight fixture,
        # but narrow this disposable copy to exercise a real excluded path.
        source = source.replace('PathSelectors.ant("/**")', 'PathSelectors.ant("/api/**")')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source, encoding="utf-8")
    if not baseline:
        for path in sorted((destination / "src/main/java").rglob("*.java")):
            path.write_text(
                convert_source(path.read_text(encoding="utf-8"), version=2), encoding="utf-8"
            )


def run_project(
    destination: Path, scenario: str, *, offline: bool, environment: dict[str, str]
) -> dict[str, Any]:
    command = ["mvn", "--batch-mode", "--no-transfer-progress"]
    if offline:
        command.append("--offline")
    command.extend(["test", f"-Druntime.scenario={scenario}"])
    started = time.monotonic()
    with (destination / "maven.log").open("w", encoding="utf-8") as log:
        try:
            completed = subprocess.run(
                command,
                cwd=destination,
                env=environment,
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=1200,
            )
            exit_code = completed.returncode
        except subprocess.TimeoutExpired:
            log.write("\nRuntime verification exceeded 1200 seconds.\n")
            exit_code = 124
    counts = dict.fromkeys(("tests", "failures", "errors", "skipped"), 0)
    for report in (destination / "target/surefire-reports").glob("TEST-*.xml"):
        suite = ET.parse(report).getroot()
        for key in counts:
            counts[key] += int(suite.attrib.get(key, 0))
    return {
        "scenario": scenario,
        "command": command,
        "exit_code": exit_code,
        "seconds": round(time.monotonic() - started, 2),
        **counts,
        "passed": exit_code == 0
        and counts == {"tests": 5, "failures": 0, "errors": 0, "skipped": 0},
        "log": str(destination / "maven.log"),
        "api_docs": str(destination / "api-docs.json")
        if (destination / "api-docs.json").exists()
        else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Use only cached Maven dependencies")
    parser.add_argument(
        "--baseline",
        action="store_true",
        help="Use original legacy sources (expected compile failure)",
    )
    parser.add_argument("--scenario", choices=SCENARIOS, action="append")
    parser.add_argument(
        "--output", type=Path, help="New output directory; existing paths are refused"
    )
    args = parser.parse_args()
    output = args.output or ROOT / ".refinery/swagger-runtime" / datetime.now(UTC).strftime(
        "%Y%m%dT%H%M%S%fZ"
    )
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    jdk = JdkResolver().find(21)
    environment = jdk.environment()
    version_check = subprocess.run(
        [str(jdk.home / "bin" / "java"), "-version"],
        env=environment,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=True,
        timeout=30,
    )
    (output / "java-version.txt").write_text(version_check.stdout, encoding="utf-8")
    match = re.search(r'version "([^\"]+)"', version_check.stdout)
    if match is None or java_major(match[1]) != 21:
        raise RuntimeError(f"Selected Java executable is not Java 21: {version_check.stdout}")
    java_version = match[1]
    results = []
    for scenario in dict.fromkeys(args.scenario or SCENARIOS):
        destination = output / scenario
        prepare_project(destination, scenario, baseline=args.baseline)
        result = run_project(destination, scenario, offline=args.offline, environment=environment)
        results.append(result)
        print(json.dumps(result, ensure_ascii=False), flush=True)
    report = {
        "baseline": args.baseline,
        "java": java_major(java_version),
        "jdk": {**jdk.model_dump(mode="json"), "runtime_version": java_version},
        "spring_boot": "3.5.16",
        "springdoc": "2.8.9",
        "scope": (
            "Original corpus configs with representative controllers; no database/business proof"
        ),
        "results": results,
        "passed": all(result["passed"] for result in results),
    }
    (output / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Report: {output / 'report.json'}", flush=True)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
