#!/usr/bin/env python3
"""Verify actual migrated Flight/Newbee documentation in a disposable MVC context.

The input checkout is read only. Its POM, application sources, resources and
existing tests are copied unchanged. Only a new documentation test is added.
Databases, service implementations and authentication middleware are not started;
this reports documentation correctness, not business/authentication correctness.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from refinery_ai.jdks import JdkResolver, java_major  # noqa: E402

FIXTURE = ROOT / "tests/fixtures/documentation/runtime-real/RealDocumentationTest.java"
TEST_PATH = Path("src/test/java/refinery/verification/RealDocumentationTest.java")
EXCLUDED = {".git", ".refinery", "target", ".idea", ".venv", "__pycache__"}
BASELINES = FIXTURE.parent / "baselines"
SUITE = "refinery.verification.RealDocumentationTest"
EXPECTED_TESTS = {
    "preservesOriginalMetadata",
    "documentsEveryActualRouteAndExcludesOutsidePackage",
    "preservesRealAnnotationsAndResponseSchemas",
    "preservesGlobalTokenAndIgnoredAuthenticationArguments",
    "generatesDocumentationWithoutExecutingBusinessCollaborators",
}
HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE"}
ARTIFACTS = (
    "api-docs.json",
    "runtime.json",
    "controllers.json",
    "registered-routes.json",
    "documented-routes.json",
    "mocked-collaborators.json",
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def documentation_suite(output: Path) -> ET.Element:
    path = output / "repository/target/surefire-reports" / f"TEST-{SUITE}.xml"
    try:
        suite = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as error:
        raise ValueError(f"Missing or invalid documentation suite: {error}") from error
    require(
        suite.tag == "testsuite" and suite.get("name") == SUITE,
        "The expected documentation suite did not execute",
    )
    return suite


def validate_evidence(output: Path, project: str) -> dict[str, Any]:
    """Accept only the exact executed MVC suite and complete, consistent evidence."""
    suite = documentation_suite(output)
    cases = suite.findall("testcase")
    require(
        len(cases) == 5 and {case.get("name") for case in cases} == EXPECTED_TESTS,
        "The documentation suite must execute all five expected test names exactly once",
    )
    require(
        all(case.get("classname") == SUITE for case in cases),
        "Unexpected testcase class in documentation suite",
    )
    counts = {key: int(suite.get(key, "-1")) for key in ("tests", "failures", "errors", "skipped")}
    require(
        counts == {"tests": 5, "failures": 0, "errors": 0, "skipped": 0},
        f"Documentation suite did not pass all tests: {counts}",
    )
    require(
        not any(
            case.find(tag) is not None for case in cases for tag in ("failure", "error", "skipped")
        ),
        "Documentation testcase contains failure, error or skipped evidence",
    )
    data = {}
    for filename in ARTIFACTS:
        try:
            data[filename] = json.loads((output / filename).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise ValueError(f"Missing or invalid runtime artifact {filename}: {error}") from error
    runtime = data["runtime.json"]
    require(isinstance(runtime, dict), "Invalid runtime artifact")
    require(
        isinstance(runtime.get("javaVersion"), str) and java_major(runtime["javaVersion"]) == 21,
        "Actual MVC runtime must use Java 21",
    )
    require(
        isinstance(runtime.get("javaHome"), str) and bool(runtime["javaHome"]),
        "Missing actual JVM home in runtime artifact",
    )
    require(
        str(runtime.get("springBootVersion", "")).startswith("3.5.")
        and str(runtime.get("springdocVersion", "")).startswith("2.8."),
        "Actual MVC runtime must use Boot 3.5 and Springdoc 2.8",
    )
    baseline = json.loads((BASELINES / f"{project}.json").read_text(encoding="utf-8"))
    original_routes = set(baseline["routes"])
    controllers = data["controllers.json"]
    require(
        isinstance(controllers, list) and all(isinstance(item, str) for item in controllers),
        "Invalid controllers artifact",
    )
    require(
        len(controllers) == len(set(controllers))
        and set(controllers) == set(baseline["controllers"]),
        "Actual controllers differ from pinned original controllers",
    )
    documented = data["documented-routes.json"]
    require(
        isinstance(documented, list) and all(isinstance(item, str) for item in documented),
        "Invalid documented routes artifact",
    )
    require(
        len(documented) == len(set(documented)) and set(documented) == original_routes,
        "Pinned original route inventory differs from documented routes",
    )
    registered = data["registered-routes.json"]
    require(isinstance(registered, list) and bool(registered), "Invalid registered routes artifact")
    live_routes = []
    for entry in registered:
        require(
            isinstance(entry, dict) and entry.get("controller") in controllers,
            "Invalid registered controller artifact",
        )
        paths, methods = entry.get("paths"), entry.get("httpMethods")
        require(
            isinstance(paths, list)
            and bool(paths)
            and all(isinstance(path, str) and path.startswith("/") for path in paths),
            "Invalid registered path artifact",
        )
        require(
            isinstance(methods, list)
            and bool(methods)
            and all(isinstance(method, str) and method in HTTP_METHODS for method in methods),
            "Invalid registered HTTP method artifact",
        )
        live_routes.extend(f"{method} {path}" for path in paths for method in methods)
    require(
        len(live_routes) == len(set(live_routes)) and set(live_routes) == original_routes,
        "Pinned original route inventory differs from live registered routes",
    )
    docs = data["api-docs.json"]
    require(
        isinstance(docs, dict)
        and str(docs.get("openapi", "")).startswith("3.")
        and isinstance(docs.get("paths"), dict),
        "Invalid OpenAPI artifact",
    )
    api_routes = set()
    for path, item in docs["paths"].items():
        require(isinstance(item, dict) and path.startswith("/"), "Invalid OpenAPI paths artifact")
        for method, operation in item.items():
            if method.upper() not in HTTP_METHODS:
                continue
            require(
                isinstance(operation, dict) and isinstance(operation.get("responses"), dict),
                "Invalid OpenAPI operation artifact",
            )
            api_routes.add(f"{method.upper()} {path}")
    require(
        api_routes == original_routes, "Pinned original route inventory differs from OpenAPI paths"
    )
    mocked = data["mocked-collaborators.json"]
    require(
        isinstance(mocked, dict)
        and bool(mocked)
        and all(
            isinstance(name, str)
            and name
            and isinstance(aliases, list)
            and all(isinstance(alias, str) for alias in aliases)
            for name, aliases in mocked.items()
        ),
        "Invalid mocked collaborators artifact",
    )
    return {
        **counts,
        **{filename.removesuffix(".json"): str(output / filename) for filename in ARTIFACTS},
        "controller_count": len(controllers),
        "documented_operation_count": len(documented),
        "original_commit": baseline["original_commit"],
        "baseline_sha256": hashlib.sha256((BASELINES / f"{project}.json").read_bytes()).hexdigest(),
    }


def source_files(repository: Path) -> dict[str, str]:
    """Hash Maven inputs, application code/resources and the original test suite."""
    candidates = [repository / "pom.xml"]
    for directory in ("src", ".mvn"):
        if (repository / directory).is_dir():
            candidates.extend(
                path for path in (repository / directory).rglob("*") if path.is_file()
            )
    return {
        str(path.relative_to(repository)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(candidates)
        if not (set(path.relative_to(repository).parts) & EXCLUDED)
    }


def git_output(repository: Path, *arguments: str) -> str | None:
    completed = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(repository), *arguments],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return completed.stdout.strip() if completed.returncode == 0 else None


def prepare_project(repository: Path, output: Path) -> dict[str, Any]:
    repository = repository.resolve()
    output = output.resolve()
    if output.is_relative_to(repository):
        raise ValueError("Verification output must be outside the source checkout")
    if not (repository / "pom.xml").is_file():
        raise ValueError("The repository must contain its actual migrated pom.xml")
    if (repository / TEST_PATH).exists():
        raise ValueError(
            "The source already contains the verification test; refusing to replace it"
        )
    output.mkdir(parents=True, exist_ok=False)
    original = source_files(repository)
    metadata = {
        "repository": str(repository),
        "source_commit": git_output(repository, "rev-parse", "HEAD"),
        "source_status": git_output(repository, "status", "--porcelain"),
        "source_files": original,
        "verification_fixture_sha256": hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
    }
    destination = output / "repository"
    shutil.copytree(repository, destination, ignore=shutil.ignore_patterns(*sorted(EXCLUDED)))
    if source_files(destination) != original or source_files(repository) != original:
        raise RuntimeError("Source inputs changed during snapshot creation")
    target = destination / TEST_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(FIXTURE, target)
    (output / "provenance.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return metadata


def execute(project: str, repository: Path, output: Path, *, offline: bool) -> dict[str, Any]:
    provenance = prepare_project(repository, output)
    destination = output / "repository"
    baseline_path = BASELINES / f"{project}.json"
    baseline_bytes = baseline_path.read_bytes()
    shutil.copyfile(baseline_path, output / "baseline.json")
    provenance["original_baseline"] = {
        "commit": json.loads(baseline_bytes)["original_commit"],
        "sha256": hashlib.sha256(baseline_bytes).hexdigest(),
    }
    (output / "provenance.json").write_text(
        json.dumps(provenance, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    report: dict[str, Any] = {
        "project": project,
        "passed": False,
        "scope": (
            "Actual migrated POM/controllers/DTOs/documentation config in isolated MVC; "
            "no database, business-service or authentication correctness claim"
        ),
        "provenance": str(output / "provenance.json"),
        "tests": 0,
        "failures": 0,
        "errors": 0,
        "skipped": 0,
    }
    started = time.monotonic()
    try:
        jdk = JdkResolver().find(21)
        environment = jdk.environment()
        version = subprocess.run(
            [str(jdk.home / "bin/java"), "-version"],
            env=environment,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=True,
            timeout=30,
        ).stdout
        (output / "java-version.txt").write_text(version, encoding="utf-8")
        match = re.search(r'version "([^"]+)"', version)
        if match is None or java_major(match[1]) != 21:
            raise RuntimeError(f"Resolved Java executable is not Java 21: {version}")
        report["jdk"] = {**jdk.model_dump(mode="json"), "runtime_version": match[1]}
        command = ["mvn", "--batch-mode", "--no-transfer-progress"]
        if offline:
            command.append("--offline")
        command.extend(
            [
                "test",
                "-Dtest=refinery.verification.RealDocumentationTest",
                "-DfailIfNoTests=true",
                "-DskipTests=false",
                "-Dmaven.test.skip=false",
                f"-Drefinery.project={project}",
                f"-Drefinery.artifacts={output}",
            ]
        )
        report["command"] = command
        with (output / "maven.log").open("w", encoding="utf-8") as log:
            completed = subprocess.run(
                command,
                cwd=destination,
                env=environment,
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=1200,
                check=False,
            )
        report["exit_code"] = completed.returncode
        suite = documentation_suite(output)
        for key in ("tests", "failures", "errors", "skipped"):
            report[key] = int(suite.get(key, "0"))
        snapshot = source_files(destination)
        snapshot.pop(str(TEST_PATH), None)
        if snapshot != provenance["source_files"]:
            raise RuntimeError("The verification build modified the copied original source inputs")
        if source_files(repository) != provenance["source_files"]:
            raise RuntimeError(
                "The input repository changed during verification; evidence is stale"
            )
        require(
            (output / "baseline.json").read_bytes() == baseline_bytes,
            "Pinned original baseline changed during verification",
        )
        report.update(validate_evidence(output, project))
        report["passed"] = completed.returncode == 0
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        report["error"] = str(error)
    report["seconds"] = round(time.monotonic() - started, 2)
    report["maven_log"] = str(output / "maven.log")
    report["surefire_reports"] = str(destination / "target/surefire-reports")
    (output / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", choices=("flight", "newbee"), required=True)
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument(
        "--output", type=Path, required=True, help="New disposable evidence directory"
    )
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    report = execute(
        args.project, args.repository.resolve(), args.output.resolve(), offline=args.offline
    )
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
