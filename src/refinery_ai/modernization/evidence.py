"""Collect mode-scoped evidence without mutating application sources."""

import hashlib
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from pydantic import Field

from refinery_ai.assessment.engine import AssessmentEngine
from refinery_ai.assessment.models import AnalyzerResult, Assessment
from refinery_ai.config import Settings
from refinery_ai.context_graph.builder import ContextGraphBuilder
from refinery_ai.context_graph.contracts import ContextProvider
from refinery_ai.context_graph.models import ContextGraphInfo
from refinery_ai.context_graph.providers import (
    CodeGraphProvider,
    DatabaseProvider,
    KafkaProvider,
    RedisProvider,
    SpringProvider,
)
from refinery_ai.context_graph.store import ContextGraphStore
from refinery_ai.discovery import discover
from refinery_ai.discovery_versions import observed_module_versions
from refinery_ai.logging import get_logger
from refinery_ai.migrations.run_store import safe_owned_path, safe_state_root
from refinery_ai.models import DiscoverySnapshot
from refinery_ai.modernization.models import AnalysisAvailability, Contract, EvidenceReference
from refinery_ai.modernization.policy import ModePolicy
from refinery_ai.monitor.models import AssessmentScore
from refinery_ai.profile_run import dependency_inputs_fingerprint
from refinery_ai.progress import report_progress
from refinery_ai.summary import ProjectSummaryService
from refinery_ai.summary.reporting import summary_markdown

logger = get_logger(__name__)


class ProjectEvidence(Contract):
    snapshot: DiscoverySnapshot
    revision: str
    build_fingerprint: str
    source_fingerprint: str
    references: list[EvidenceReference] = Field(default_factory=list)
    analysis: list[AnalysisAvailability] = Field(default_factory=list)
    module_versions: dict[str, dict[str, str | None]] = Field(default_factory=dict)
    owners: dict[str, dict[str, Any]] = Field(default_factory=dict)
    inventory: list[dict[str, Any]] = Field(default_factory=list)
    vulnerabilities: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    findings: dict[str, list[str]] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)
    assessment_score: AssessmentScore | None = None


def revision(repository: Path) -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repository, capture_output=True, text=True, check=False
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def source_fingerprint(repository: Path, state_directory: Path = Path(".refinery")) -> str:
    ignored = {
        ".git",
        ".gradle",
        ".refinery",
        ".codegraph",
        "target",
        "build",
        ".venv",
        "node_modules",
        ".idea",
        ".vscode",
        "graphify-out",
    }
    state = (repository / state_directory).resolve()
    digest = hashlib.sha256()
    for path in sorted(repository.rglob("*")):
        if (
            not path.is_file()
            or path.is_symlink()
            or ignored.intersection(path.relative_to(repository).parts)
            or path.resolve().is_relative_to(state)
        ):
            continue
        digest.update(path.relative_to(repository).as_posix().encode() + b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _build_context_graph(
    snapshot: DiscoverySnapshot,
    settings: Settings,
    *,
    codegraph: bool,
    summary_run_id: str | None,
) -> ContextGraphInfo:
    providers: list[ContextProvider] = []
    if codegraph:
        providers.append(
            CodeGraphProvider(
                timeout=settings.codegraph_timeout_seconds,
                output_limit=settings.max_output_characters,
            )
        )
    graph_name = "context-graph.json"
    if summary_run_id is not None:
        providers.extend([SpringProvider(), DatabaseProvider(), KafkaProvider(), RedisProvider()])
        graph_name = f"architecture-{summary_run_id}.json"
    state_root = safe_state_root(snapshot.repository, settings.state_directory)
    path = safe_owned_path(state_root, f"context/{graph_name}")
    return ContextGraphBuilder(
        providers,
        store=ContextGraphStore(path),
        optional_providers={provider.name for provider in providers} if summary_run_id else None,
    ).build(snapshot.repository, snapshot)


def _save_architecture_summary(
    snapshot: DiscoverySnapshot,
    assessment: Assessment,
    graph: ContextGraphInfo,
    settings: Settings,
) -> None:
    root = snapshot.repository
    summary = ProjectSummaryService().summarize(
        root, graph_path=graph.graph_path, snapshot=snapshot, assessment=assessment
    )
    state_root = safe_state_root(root, settings.state_directory)
    path = safe_owned_path(state_root, "summary.md")
    with tempfile.TemporaryDirectory(dir=state_root) as temporary:
        draft = Path(temporary) / path.name
        draft.write_text(summary_markdown(summary), encoding="utf-8")
        draft.replace(path)


def collect_evidence(
    repository: Path,
    policy: ModePolicy,
    settings: Settings,
    *,
    summary_run_id: str | None = None,
) -> ProjectEvidence:
    root = repository.expanduser().resolve()
    report_progress("Discovering project")
    snapshot = discover(root)
    result = ProjectEvidence(
        snapshot=snapshot,
        revision=revision(root),
        build_fingerprint=dependency_inputs_fingerprint(root),
        source_fingerprint=source_fingerprint(root, settings.state_directory),
        references=[
            EvidenceReference(
                id="discovery",
                source="repository build declarations",
                detail=snapshot.model_dump_json(),
            )
        ],
    )
    from refinery_ai.modernization.owners import maven_owners

    if snapshot.build_system.value == "maven":
        result.owners = {":".join(key): value for key, value in maven_owners(root).items()}
    result.module_versions = observed_module_versions(snapshot)
    if snapshot.build_system.value == "maven":
        snapshot.spring_boot_version = next(
            (v["spring_boot"] for v in result.module_versions.values() if v["spring_boot"]), None
        )
        result.references[0].detail = snapshot.model_dump_json()
    retained: dict[str, AnalyzerResult] = {}
    graph: ContextGraphInfo | None = None
    for analyzer, enabled in [
        ("dependencies", policy.dependencies),
        ("sonarqube", policy.sonarqube),
        ("codegraph", policy.codegraph),
    ]:
        if not enabled:
            result.analysis.append(AnalysisAvailability(analyzer=analyzer, status="off"))
            continue
        try:
            if analyzer == "codegraph":
                graph = _build_context_graph(
                    snapshot, settings, codegraph=True, summary_run_id=summary_run_id
                )
                provider = next(
                    (p for p in graph.provider_runs if "codegraph" in p.provider.lower()), None
                )
                if provider and provider.status == "completed":
                    result.references.append(
                        EvidenceReference(
                            id="codegraph", source=str(graph.graph_path), detail=graph.summary()
                        )
                    )
                result.analysis.append(
                    AnalysisAvailability(
                        analyzer=analyzer,
                        status="completed"
                        if provider and provider.status == "completed"
                        else "unavailable",
                        reason="; ".join(provider.diagnostics)
                        if provider
                        else "CodeGraph provider unavailable",
                    )
                )
                continue
            if analyzer == "sonarqube":
                # Do not pull/install services implicitly. Existing local image is required.
                image = subprocess.run(
                    ["docker", "image", "inspect", settings.sonarqube_image],
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
                if image.returncode:
                    raise RuntimeError(
                        "Configured SonarQube image is unavailable; no image installed"
                    )
            assessment = AssessmentEngine(
                settings=settings,
                dependency_analysis_enabled=analyzer == "dependencies",
                sonarqube_enabled=analyzer == "sonarqube",
            ).assess(root)
            retained.update(assessment.analyzers)
            analyzed = assessment.analyzers[analyzer]
            status = analyzed.status.value
            result.analysis.append(
                AnalysisAvailability(
                    analyzer=analyzer,
                    status="completed"
                    if status == "completed"
                    else "partial"
                    if status == "partial"
                    else "unavailable",
                    reason="; ".join(d.message for d in analyzed.diagnostics),
                    fingerprint=result.build_fingerprint
                    if analyzer == "dependencies"
                    else result.source_fingerprint,
                )
            )
            result.references.append(
                EvidenceReference(id=analyzer, source=analyzer, detail=analyzed.model_dump_json())
            )
            result.findings[analyzer] = [f.rule for f in analyzed.findings]
            if analyzer == "dependencies":
                result.inventory = analyzed.tool.metadata.get("resolvedDependencies", [])
                result.vulnerabilities = analyzed.tool.metadata.get("vulnerabilityEvidence", {})
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
            result.analysis.append(
                AnalysisAvailability(analyzer=analyzer, status="unavailable", reason=str(error))
            )
    result.limitations.extend(
        f"{a.analyzer}: {a.reason or a.status}"
        for a in result.analysis
        if a.status in {"partial", "unavailable"}
    )
    try:
        # Reuse this pass's external results; only inexpensive built-in inspectors run.
        assessment = AssessmentEngine(settings=settings, retained_results=retained).assess(root)
        result.assessment_score = AssessmentScore.from_assessment(assessment)
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
        # A missing measurement must not prevent modernization or look like a zero score.
        result.assessment_score = None
    else:
        if summary_run_id is not None:
            report_progress("Generating project architecture summary")
            try:
                if graph is None:
                    graph = _build_context_graph(
                        snapshot, settings, codegraph=False, summary_run_id=summary_run_id
                    )
                _save_architecture_summary(snapshot, assessment, graph, settings)
            except (OSError, RuntimeError, ValueError) as error:
                logger.warning("Could not save project architecture summary: %s", error)
    return result
