"""JaCoCo test coverage, independent of assessment scores and comparisons."""

from __future__ import annotations

import json
import os
import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import BaseModel, Field

from refinery_ai.build_tools import build_directory
from refinery_ai.models import BuildSystem, DiscoverySnapshot, VerificationResult

JACOCO_VERSION = "0.8.15"
JACOCO_COORDINATE = "org.jacoco:jacoco-maven-plugin"
JACOCO_PLUGIN = f"{JACOCO_COORDINATE}:{JACOCO_VERSION}"

GRADLE_COVERAGE_SCRIPT = """
import org.gradle.testing.jacoco.tasks.JacocoReport
def measuredProjects = []
gradle.projectsEvaluated {
  gradle.rootProject.allprojects.each { p ->
    if (p.plugins.hasPlugin('java')) {
      p.apply plugin: 'jacoco'
      p.jacoco.toolVersion = '__VERSION__'
      def test = p.tasks.getByName('test')
      test.jacoco.enabled = true
      test.jacoco.destinationFile = new File(p.buildDir, 'refinery-initial-coverage.exec')
      def report = p.tasks.create('refineryInitialCoverageReport', JacocoReport)
      report.executionData.setFrom(test.jacoco.destinationFile)
      report.classDirectories.setFrom(p.sourceSets.main.output.classesDirs)
      report.sourceDirectories.setFrom(p.sourceSets.main.allSource.srcDirs)
      def output = new File(p.buildDir, 'reports/refinery-initial-coverage.xml')
      if (report.reports.xml.hasProperty('required')) {
        report.reports.xml.required.set(true)
        report.reports.xml.outputLocation.set(output)
        report.reports.html.required.set(false)
        report.reports.csv.required.set(false)
      } else {
        report.reports.xml.enabled = true
        report.reports.xml.destination = output
        report.reports.html.enabled = false
        report.reports.csv.enabled = false
      }
      test.finalizedBy(report)
      measuredProjects.add([project: p, output: output])
    }
  }
}
gradle.buildFinished {
  def paths = measuredProjects.findAll { entry ->
    def main = entry.project.sourceSets.main
    !main.allJava.files.empty || main.output.classesDirs.files.any { directory ->
      !entry.project.fileTree(directory).matching { include '**/*.class' }.files.empty
    }
  }.collect { it.output.absolutePath }
  new File(__MANIFEST__).text = groovy.json.JsonOutput.toJson(paths)
}
"""


class CoverageUnavailable(ValueError):
    """The existing test command cannot safely be instrumented."""


@dataclass
class CoverageInvocation:
    command: list[str]
    report_command: list[str] | None = None
    report_manifest: Path | None = None


def _maven_has_bound_agent(snapshot: DiscoverySnapshot) -> bool:
    descriptor = build_directory(snapshot.build_files) / "pom.xml"
    try:
        data = _confined(snapshot.repository, descriptor).read_bytes()
        if b"<!ENTITY" in data:
            return False
        root = ET.fromstring(data)
    except (OSError, ValueError, ET.ParseError):
        return False
    return any(
        plugin.findtext("{*}groupId") == "org.jacoco"
        and plugin.findtext("{*}artifactId") == "jacoco-maven-plugin"
        and any(
            goal.text == "prepare-agent"
            for goal in plugin.findall("{*}executions/{*}execution/{*}goals/{*}goal")
        )
        for plugin in root.findall("{*}build/{*}plugins/{*}plugin")
    )


@contextmanager
def prepare_coverage(
    snapshot: DiscoverySnapshot, command: list[str]
) -> Iterator[CoverageInvocation]:
    if not command or (command[0] == "sh" and len(command) < 2):
        raise CoverageUnavailable("No supported test command was supplied.")
    executable = Path(command[1] if command[0] == "sh" else command[0]).name
    if "test" not in command or any("skip" in arg.lower() for arg in command):
        raise CoverageUnavailable("Coverage requires an enabled test command.")
    if snapshot.build_system == BuildSystem.MAVEN and executable in {"mvn", "mvnw"}:
        if "clean" not in command:
            raise CoverageUnavailable("Maven coverage requires a clean baseline test command.")
        reporting = [arg for arg in command if arg not in {"clean", "test"}]
        if _maven_has_bound_agent(snapshot):
            # Two different JaCoCo agent versions can abort the test JVM.
            yield CoverageInvocation(command, [*reporting, f"{JACOCO_COORDINATE}:report"])
            return
        index = command.index("test")
        instrumented = [
            *command[:index],
            f"{JACOCO_PLUGIN}:prepare-agent",
            *command[index:],
            "-Djacoco.append=true",
        ]
        yield CoverageInvocation(instrumented, [*reporting, f"{JACOCO_PLUGIN}:report"])
        return
    if snapshot.build_system == BuildSystem.GRADLE and executable in {"gradle", "gradlew"}:
        with TemporaryDirectory(prefix="refinery-coverage-") as directory:
            script = Path(directory) / "coverage.gradle"
            manifest = Path(directory) / "reports.json"
            script.write_text(
                GRADLE_COVERAGE_SCRIPT.replace("__VERSION__", JACOCO_VERSION).replace(
                    "__MANIFEST__", json.dumps(str(manifest)).replace("$", "\\$")
                )
            )
            yield CoverageInvocation(
                [*command, "--init-script", str(script), "--rerun-tasks"],
                report_manifest=manifest,
            )
        return
    raise CoverageUnavailable("Coverage is unavailable for this build command.")


class InitialTestCoverage(BaseModel):
    status: Literal["pending", "available", "unavailable"]
    line_percent: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    branch_percent: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    reason: str = ""


def unavailable(reason: str) -> InitialTestCoverage:
    return InitialTestCoverage(status="unavailable", reason=reason)


class InitialCoverageStore:
    """A durable claim shared by all child migrations of a top-level run."""

    def __init__(self, state_root: Path, run_id: str) -> None:
        if re.fullmatch(r"[a-f0-9]{32}", run_id) is None:
            raise ValueError("Invalid coverage run ID")
        self.state_root = state_root
        self.relative = f"initial-test-coverage/{run_id}.json"

    def path(self) -> Path:
        from refinery_ai.migrations.run_store import safe_owned_path

        return safe_owned_path(self.state_root, self.relative)

    def claim(self) -> bool:
        path = self.path()
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x") as output:
                output.write(
                    unavailable("Initial coverage collection did not finish.").model_dump_json()
                )
                output.flush()
                os.fsync(output.fileno())
        except FileExistsError:
            return False
        if os.name == "posix":
            descriptor = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        return True

    def load(self) -> InitialTestCoverage:
        try:
            return InitialTestCoverage.model_validate_json(self.path().read_text())
        except (OSError, ValueError):
            # A torn claim still consumes the attempt; never rerun instrumentation.
            return unavailable("The initial coverage record is unavailable or incomplete.")

    def save(self, result: InitialTestCoverage) -> None:
        from refinery_ai.migrations.run_store import atomic_json, safe_owned_path

        safe_owned_path(self.state_root, self.relative + ".tmp")
        atomic_json(self.path(), result)


def run_test_coverage(
    snapshot: DiscoverySnapshot,
    command: list[str],
    run: Callable[[list[str]], VerificationResult],
) -> tuple[VerificationResult, InitialTestCoverage]:
    if snapshot.build_system != BuildSystem.GRADLE and not any(
        module.java_files for module in snapshot.modules
    ):
        return run(command), unavailable("No Java source modules were found for coverage.")
    try:
        with prepare_coverage(snapshot, command) as invocation:
            started = time.time_ns()
            result = run(invocation.command)
            if not result.green and invocation.command != command:
                # Preserve verification and allow a project-owned agent, including
                # one inherited from a parent, to supply coverage on the retry.
                started = time.time_ns()
                result = run(command)
            if not result.green:
                return result, unavailable("The test run with coverage failed.")
            if invocation.report_command is not None:
                try:
                    reported = run(invocation.report_command)
                except (OSError, RuntimeError):
                    return result, unavailable("The coverage report could not be generated.")
                if not reported.green:
                    return result, unavailable("The coverage report could not be generated.")
            paths = None
            if invocation.report_manifest is not None:
                try:
                    data = json.loads(invocation.report_manifest.read_text())
                    if not isinstance(data, list) or not all(isinstance(p, str) for p in data):
                        raise ValueError("Invalid coverage report manifest")
                    paths = [Path(p).relative_to(snapshot.repository) for p in data]
                except (OSError, ValueError, TypeError):
                    return result, unavailable("The Gradle coverage report list is unavailable.")
            return result, collect_coverage(snapshot, started, report_paths=paths)
    except (CoverageUnavailable, OSError) as error:
        return run(command), unavailable(str(error))


def _confined(root: Path, relative: Path) -> Path:
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Unsafe coverage report path")
    path = root
    for part in relative.parts:
        path /= part
        if path.is_symlink():
            raise ValueError("Coverage paths must not be symlinks")
    return path


def collect_coverage(
    snapshot: DiscoverySnapshot, started_ns: int, *, report_paths: list[Path] | None = None
) -> InitialTestCoverage:
    """Use module-local report totals, never aggregate plus constituent reports."""
    suffix = (
        Path("target/site/jacoco/jacoco.xml")
        if snapshot.build_system == BuildSystem.MAVEN
        else Path("build/reports/jacoco/test/jacocoTestReport.xml")
    )
    modules = {module.path for module in snapshot.modules if module.java_files}
    paths = (
        report_paths
        if report_paths is not None
        else [module / suffix for module in sorted(modules)]
    )
    if not paths:
        return unavailable("No Java source modules were found for coverage.")
    if len(paths) != len(set(paths)):
        return unavailable("Coverage reports overlap.")
    totals = {"LINE": [0, 0], "BRANCH": [0, 0]}
    seen_classes: set[str] = set()
    try:
        for relative in paths:
            path = _confined(snapshot.repository, relative)
            if not path.is_file() or path.stat().st_mtime_ns < started_ns:
                return unavailable("A fresh coverage report is missing for one or more modules.")
            if path.stat().st_size > 10 * 1024 * 1024:
                return unavailable("Coverage report exceeds the supported size.")
            data = path.read_bytes()
            if b"<!ENTITY" in data:
                raise ValueError("Unsupported XML entities")
            root = ET.fromstring(data)
            if root.tag != "report" or root.find("group") is not None:
                raise ValueError("Expected a module-local coverage report")
            sessions = root.findall("sessioninfo")
            if not sessions or any(
                int(s.attrib["start"]) < started_ns // 1_000_000 for s in sessions
            ):
                return unavailable("Coverage execution data is missing or predates the test run.")
            classes = {c.attrib["name"] for c in root.findall("package/class")}
            if seen_classes.intersection(classes):
                return unavailable("Coverage reports contain overlapping classes.")
            seen_classes.update(classes)
            for kind in totals:
                counters = root.findall(f"counter[@type='{kind}']")
                if not counters:
                    continue
                if len(counters) != 1:
                    raise ValueError("Duplicate coverage counters")
                counts = [int(counters[0].attrib[key]) for key in ("missed", "covered")]
                if any(value < 0 for value in counts):
                    raise ValueError("Negative coverage counters")
                totals[kind] = [a + b for a, b in zip(totals[kind], counts, strict=True)]
    except (OSError, ValueError, KeyError, LookupError, ET.ParseError):
        return unavailable("Coverage report is malformed, unsafe, or unreadable.")
    values: dict[str, float | None] = {}
    reasons = []
    for kind, (missed, covered) in totals.items():
        values[kind] = 100 * covered / (missed + covered) if missed + covered else None
        if values[kind] is None:
            reasons.append(f"No measurable {kind.lower()} coverage was reported.")
    return InitialTestCoverage(
        status="available" if any(v is not None for v in values.values()) else "unavailable",
        line_percent=values["LINE"],
        branch_percent=values["BRANCH"],
        reason=" ".join(reasons),
    )
