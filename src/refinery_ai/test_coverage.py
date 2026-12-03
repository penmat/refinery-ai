"""One-time test coverage, independent of assessment scores and comparisons."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import BaseModel, Field

from refinery_ai.models import BuildSystem, DiscoverySnapshot

JACOCO_VERSION = "0.8.15"
JACOCO_PLUGIN = f"org.jacoco:jacoco-maven-plugin:{JACOCO_VERSION}"


class CoverageUnavailable(ValueError):
    """The existing test command cannot safely be instrumented."""


@dataclass
class CoverageInvocation:
    command: list[str]
    report_command: list[str] | None = None


@contextmanager
def prepare_coverage(
    snapshot: DiscoverySnapshot, command: list[str]
) -> Iterator[CoverageInvocation]:
    executable = Path(command[1] if command and command[0] == "sh" else command[0]).name
    if "test" not in command or any("skip" in arg.lower() for arg in command):
        raise CoverageUnavailable("Coverage requires an enabled test command.")
    if snapshot.build_system == BuildSystem.MAVEN and executable in {"mvn", "mvnw"}:
        index = command.index("test")
        # prepare-agent sets argLine within this Maven invocation. It preserves
        # existing JVM arguments; builds that override it yield an unavailable report.
        instrumented = [
            *command[:index],
            f"{JACOCO_PLUGIN}:prepare-agent",
            *command[index:],
            "-Djacoco.append=false",
        ]
        reporting = [arg for arg in command if arg not in {"clean", "test"}]
        yield CoverageInvocation(instrumented, [*reporting, f"{JACOCO_PLUGIN}:report"])
        return
    if snapshot.build_system == BuildSystem.GRADLE and executable in {"gradle", "gradlew"}:
        with TemporaryDirectory(prefix="refinery-coverage-") as directory:
            script = Path(directory) / "coverage.gradle"
            script.write_text(
                "import org.gradle.api.tasks.testing.Test\n"
                "import org.gradle.testing.jacoco.tasks.JacocoReport\n"
                "allprojects { p ->\n"
                "  p.plugins.withId('java') {\n"
                "    p.apply plugin: 'jacoco'\n"
                f"    p.jacoco.toolVersion = '{JACOCO_VERSION}'\n"
                "    p.tasks.withType(Test).all { t -> t.jacoco.enabled = true }\n"
                "    p.tasks.withType(JacocoReport).all { r ->\n"
                "      if (r.reports.xml.hasProperty('required')) {\n"
                "        r.reports.xml.required.set(true)\n"
                "      } else { r.reports.xml.enabled = true }\n"
                "    }\n"
                "    p.tasks.getByName('test').finalizedBy(p.tasks.getByName('jacocoTestReport'))\n"
                "  }\n"
                "}\n"
            )
            yield CoverageInvocation([*command, "--init-script", str(script), "--rerun-tasks"])
        return
    raise CoverageUnavailable("Coverage is unavailable for this build command.")


class InitialTestCoverage(BaseModel):
    status: Literal["pending", "available", "unavailable"]
    line_percent: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    branch_percent: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    reason: str = ""


def unavailable(reason: str) -> InitialTestCoverage:
    return InitialTestCoverage(status="unavailable", reason=reason)


def _confined(root: Path, relative: Path) -> Path:
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Unsafe coverage report path")
    path = root
    for part in relative.parts:
        path /= part
        if path.is_symlink():
            raise ValueError("Coverage paths must not be symlinks")
    return path


def collect_coverage(snapshot: DiscoverySnapshot, started_ns: int) -> InitialTestCoverage:
    """Use module-local report totals, never aggregate plus constituent reports."""
    suffix = (
        Path("target/site/jacoco/jacoco.xml")
        if snapshot.build_system == BuildSystem.MAVEN
        else Path("build/reports/jacoco/test/jacocoTestReport.xml")
    )
    modules = {module.path for module in snapshot.modules if module.java_files}
    if not modules:
        return unavailable("No Java source modules were found for coverage.")
    totals = {"LINE": [0, 0], "BRANCH": [0, 0]}
    absent: set[str] = set()
    try:
        for module in sorted(modules):
            path = _confined(snapshot.repository, module / suffix)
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
            for kind in totals:
                counters = root.findall(f"counter[@type='{kind}']")
                if not counters:
                    absent.add(kind)
                    continue
                if len(counters) != 1:
                    raise ValueError("Duplicate coverage counters")
                counts = [int(counters[0].attrib[key]) for key in ("missed", "covered")]
                if any(value < 0 for value in counts):
                    raise ValueError("Negative coverage counters")
                totals[kind] = [a + b for a, b in zip(totals[kind], counts, strict=True)]
    except (OSError, ValueError, KeyError, ET.ParseError):
        return unavailable("Coverage report is malformed, unsafe, or unreadable.")
    values: dict[str, float | None] = {}
    reasons = []
    for kind, (missed, covered) in totals.items():
        values[kind] = (
            100 * covered / (missed + covered) if kind not in absent and missed + covered else None
        )
        if values[kind] is None:
            reasons.append(f"No measurable {kind.lower()} coverage was reported.")
    return InitialTestCoverage(
        status="available" if any(v is not None for v in values.values()) else "unavailable",
        line_percent=values["LINE"],
        branch_percent=values["BRANCH"],
        reason=" ".join(reasons),
    )
