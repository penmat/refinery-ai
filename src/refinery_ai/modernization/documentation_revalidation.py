"""Derive exact documentation snapshots from an owned prerequisite publication chain."""

import difflib
import re
import subprocess
from pathlib import Path
from typing import Any

from refinery_ai.documentation_java import code_only, tokens
from refinery_ai.documentation_support import DocumentationPlan, SourceEdit, convert_source
from refinery_ai.migrations.execution_state import StepReceipt
from refinery_ai.migrations.run_store import MigrationRunStore
from refinery_ai.modernization.models import ModernizationIntentPlan
from refinery_ai.modernization.store import IntentPlanStore, intent_digest

POLICY = "verified-prerequisites-v1"
PROOF = "prerequisite_sources"


def _annotations(source: str) -> list[list[str]]:
    """Freeze annotation metadata; Java's marker-only Serial addition is harmless."""
    java = tokens(source)
    result = []
    masked = code_only(source)
    java_serial = bool(re.search(r"\bimport\s+java\.io\.Serial\s*;", masked)) and not re.search(
        r"\b(?:class|interface|enum|record)\s+Serial\b", masked
    )
    index = 0
    while index < len(java):
        if java[index] != "@":
            index += 1
            continue
        start = index
        index += 2
        while index + 1 < len(java) and java[index] == ".":
            index += 2
        name = "".join(java[start + 1 : index])
        marker = index == len(java) or java[index] != "("
        if index < len(java) and java[index] == "(":
            depth = 1
            index += 1
            while index < len(java) and depth:
                depth += (java[index] == "(") - (java[index] == ")")
                index += 1
        if not (marker and (name == "java.io.Serial" or (name == "Serial" and java_serial))):
            result.append(java[start:index])
    return result


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=root, text=True, capture_output=True, check=False)
    if result.returncode:
        raise ValueError("Documentation prerequisite Git evidence is unavailable")
    return result.stdout


def _commutes(before: str, after: str, current: str, converted: str) -> bool:
    """Require prerequisite edits to be disjoint from the frozen documentation edits."""
    if before == current:
        return after == converted
    # Configuration methods contain filters and metadata as ordinary Java, so
    # they remain exact. Annotation-bearing DTOs/controllers may receive disjoint
    # Java modernization, but their annotations (including routes) stay frozen.
    if any(marker in code_only(before) for marker in ("springfox.", "org.springdoc.")):
        return False
    if _annotations(before) != _annotations(current):
        return False

    def edits(target: str) -> list[tuple[int, int, str]]:
        return [
            (i, j, target[a:b])
            for op, i, j, a, b in difflib.SequenceMatcher(
                None, before, target, autojunk=False
            ).get_opcodes()
            if op != "equal"
        ]

    documentation, prerequisite = edits(after), edits(current)
    for start, end, _ in documentation:
        for other_start, other_end, _ in prerequisite:
            if (
                max(start, other_start) < min(end, other_end)
                or (start == end and other_start <= start <= other_end)
                or (other_start == other_end and start <= other_start <= end)
            ):
                return False
    combined = before
    for start, end, text in sorted(documentation + prerequisite, reverse=True):
        combined = combined[:start] + text + combined[end:]
    return combined == converted


def _derive(
    intent: ModernizationIntentPlan,
    objective_id: str,
    payload: dict[str, Any],
    proof: dict[str, Any],
    state_directory: Path,
) -> dict[str, Any]:
    from refinery_ai.models import RecipePlan, RunStatus
    from refinery_ai.modernization.progress import prerequisites
    from refinery_ai.modernization.validation import validate_batch

    root = intent.repository
    original = IntentPlanStore(root, state_directory).load(intent.plan_id)
    saved = DocumentationPlan.model_validate(payload)
    if (
        original.mode != "full"
        or re.fullmatch(r"[a-f0-9]{40,64}", original.source_revision) is None
        or saved.schema_version != 2
        or saved.provenance.get("source_revalidation") != POLICY
        or PROOF in saved.provenance
        or not any(
            o.id == objective_id and t.documentation == payload
            for o in original.objectives
            for t in o.transformations
        )
        or set(proof) != {"revision", "run_ids"}
        or not isinstance(proof["revision"], str)
        or re.fullmatch(r"[a-f0-9]{40,64}", proof["revision"]) is None
        or not isinstance(proof["run_ids"], list)
        or not proof["run_ids"]
        or any(not isinstance(run_id, str) for run_id in proof["run_ids"])
        or len(set(proof["run_ids"])) != len(proof["run_ids"])
    ):
        raise ValueError("Documentation source revalidation lacks saved authorization")
    cursor = original.source_revision
    verified_prerequisite = False
    ancestors = prerequisites(original)[objective_id]
    for run_id in proof["run_ids"]:
        store = MigrationRunStore(root, state_directory, run_id)
        manifest, publication = store.load_manifest(), store.load_publication()
        baseline = store.load_baseline()
        if (
            manifest.plan.modernization_plan_id != original.plan_id
            or manifest.plan.modernization_plan_digest != intent_digest(original)
            or manifest.starting_revision != cursor
            or not manifest.publish
            or baseline is None
            or baseline.revision != cursor
            or not baseline.verification.green
            or publication is None
            or not publication.completed
            or publication.starting_revision != cursor
            or any(s.documentation is not None for s in manifest.plan.steps)
        ):
            raise ValueError("Documentation prerequisite publication is not owned by this plan")
        validate_batch(RecipePlan(recommendations=manifest.plan.steps), original)
        receipts = store.load_steps()
        if len(receipts) != len(manifest.plan.steps) or not receipts:
            raise ValueError("Documentation prerequisite receipts are incomplete")
        for index, receipt in enumerate(receipts, 1):
            if (
                receipt.run_id != run_id
                or receipt.plan_digest != manifest.plan_digest
                or receipt.step != index
                or receipt.recipe != manifest.plan.steps[index - 1]
                or receipt.base_revision != cursor
                or re.fullmatch(r"[a-f0-9]{40,64}", receipt.checkpoint) is None
                or not receipt.execution.green
                or not receipt.verification.green
                or receipt.result.status is not RunStatus.COMPLETED
                or receipt.result.checkpoint != receipt.checkpoint
            ):
                raise ValueError("Documentation prerequisite receipt is not verified")
            owned_ref = _git(root, "rev-parse", f"refs/refinery/{run_id}/step-{index:03d}").strip()
            if owned_ref != receipt.checkpoint:
                raise ValueError("Documentation prerequisite ref differs from verified receipt")
            if (
                receipt.checkpoint != cursor
                and _git(root, "rev-parse", f"{receipt.checkpoint}^").strip() != cursor
            ):
                raise ValueError("Documentation prerequisite checkpoint has a foreign predecessor")
            cursor = receipt.checkpoint
            verified_prerequisite |= receipt.recipe.objective_id in ancestors
        if publication.target_revision != cursor:
            raise ValueError("Documentation publication differs from verified checkpoint")
    if cursor != proof["revision"] or not verified_prerequisite:
        raise ValueError("Documentation source revision lacks verified prerequisite ownership")
    edits = []
    for source in saved.sources:
        if _git(root, "show", f"{original.source_revision}:{source.path}") != source.before:
            raise ValueError("Documentation original snapshot differs from saved revision")
        current = _git(root, "show", f"{cursor}:{source.path}")
        converted = convert_source(current, version=2)
        if not _commutes(source.before, source.after, current, converted):
            raise ValueError("Prerequisite changed frozen documentation semantics")
        edits.append(
            SourceEdit(converter_version=2, path=source.path, before=current, after=converted)
        )
    return saved.model_copy(
        update={"sources": edits, "provenance": {**saved.provenance, PROOF: proof}}
    ).model_dump(mode="json")


def revalidate_documentation(
    intent: ModernizationIntentPlan,
    objective_id: str,
    payload: dict[str, Any] | None,
    revision: str,
    receipts: list[StepReceipt],
    state_directory: Path,
) -> dict[str, Any] | None:
    if payload is None or payload.get("provenance", {}).get("source_revalidation") != POLICY:
        return payload
    saved = DocumentationPlan.model_validate(payload)
    root = intent.repository
    if all((root / s.path).read_text() in {s.before, s.after} for s in saved.sources):
        return payload
    if _git(root, "rev-parse", "HEAD").strip() != revision:
        raise ValueError("Documentation checkout differs from analyzed revision")
    ignored = (str(state_directory).rstrip("/") + "/", ".codegraph/", "graphify-out/")
    if any(
        not (line[:2] == "??" and line[3:].startswith(ignored))
        for line in _git(root, "status", "--porcelain", "--untracked-files=all").splitlines()
    ):
        raise ValueError("Documentation source revalidation requires a clean checkout")
    proof = {"revision": revision, "run_ids": list(dict.fromkeys(r.run_id for r in receipts))}
    derived = _derive(intent, objective_id, payload, proof, state_directory)
    from refinery_ai.documentation_support import prepare_documentation_edits

    prepare_documentation_edits(root, derived)  # Preserve dependency/source ownership checks.
    return derived


def documentation_matches(
    intent: ModernizationIntentPlan,
    objective_id: str,
    saved: dict[str, Any] | None,
    candidate: dict[str, Any] | None,
    state_directory: Path = Path(".refinery"),
) -> bool:
    if saved == candidate:
        return True
    if saved is None or candidate is None:
        return False
    try:
        proof = DocumentationPlan.model_validate(candidate).provenance.get(PROOF)
        if not isinstance(proof, dict):
            return False
        return _derive(intent, objective_id, saved, proof, state_directory) == candidate
    except (ValueError, OSError):
        return False
