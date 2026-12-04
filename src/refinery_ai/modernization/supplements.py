"""Immutable follow-up repairs with an digest-bound, ordered destination history."""

import hashlib
import json
import os
import tempfile
from pathlib import Path

from refinery_ai.migrations.run_store import safe_owned_path, safe_state_root
from refinery_ai.modernization.models import Contract, ModernizationIntentPlan
from refinery_ai.modernization.store import intent_digest
from refinery_ai.modernization.verification import validate_followup_verification


class PlanSupplement(Contract):
    root_plan_id: str
    root_digest: str
    parent_digest: str
    plan: ModernizationIntentPlan


def _digest(supplement: PlanSupplement) -> str:
    return hashlib.sha256(
        json.dumps(supplement.model_dump(mode="json"), sort_keys=True).encode()
    ).hexdigest()


class SupplementStore:
    def __init__(self, repository: Path, state_directory: Path = Path(".refinery")):
        self.repository = repository.resolve()
        self.root = safe_owned_path(
            safe_state_root(repository, state_directory), "modernization-supplements"
        )

    def _path(self, identifier: str) -> Path:
        if not identifier.isascii() or not identifier.isalnum() or len(identifier) > 128:
            raise ValueError("Invalid supplement ID")
        return safe_owned_path(self.root, f"{identifier}.json")

    def _validate(self, root: ModernizationIntentPlan, plan: ModernizationIntentPlan) -> None:
        if (
            root.mode != "full"
            or plan.mode != "full"
            or root.repository.resolve() != self.repository
            or plan.repository.resolve() != self.repository
            or plan.requested_jdk != root.requested_jdk
            or plan.blocked_reasons
            or any(t.component != "dependency" for t in plan.targets)
            or any(o.category not in {"security", "source"} for o in plan.objectives)
        ):
            raise ValueError("Supplement changes the saved destination or remediation scope")
        ModernizationIntentPlan.model_validate(plan.model_dump())
        validate_followup_verification(plan, root)

    def append(
        self, root: ModernizationIntentPlan, previous: list[str], plan: ModernizationIntentPlan
    ) -> str:
        self._validate(root, plan)
        effective, _ = self.compose(root, previous)
        _supersede(effective, plan)  # Check required targets before persisting anything.
        effective, _ = self.compose(root, previous)
        supplement = PlanSupplement(
            root_plan_id=root.plan_id,
            root_digest=intent_digest(root),
            parent_digest=intent_digest(effective),
            plan=plan,
        )
        path = self._path(plan.plan_id)
        if path.exists():
            saved = self._load(plan.plan_id)
            if _digest(saved) != _digest(supplement):
                raise ValueError("Supplement is immutable")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "content_digest": _digest(supplement),
                "supplement": supplement.model_dump(mode="json"),
            }
            with tempfile.NamedTemporaryFile(mode="w", dir=self.root, delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(payload, stream, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                try:
                    os.link(temporary, path)
                except FileExistsError:
                    if _digest(self._load(plan.plan_id)) != _digest(supplement):
                        raise ValueError("Supplement is immutable") from None
            finally:
                temporary.unlink(missing_ok=True)
        return plan.plan_id

    def _load(self, identifier: str) -> PlanSupplement:
        payload = json.loads(self._path(identifier).read_text())
        supplement = PlanSupplement.model_validate(payload["supplement"])
        if (
            payload.get("content_digest") != _digest(supplement)
            or supplement.plan.plan_id != identifier
        ):
            raise ValueError("Supplement digest mismatch")
        return supplement

    def resolve(
        self, root: ModernizationIntentPlan, identifiers: list[str], digest: str | None
    ) -> ModernizationIntentPlan:
        """Resolve a pinned batch against the validated, persisted destination history."""
        effective, accepted = self.compose(root, identifiers)
        if digest not in accepted:
            raise ValueError("Migration batch does not match the saved modernization history")
        if intent_digest(effective) == digest:
            return effective
        for length in range(len(identifiers)):
            historical, _ = self.compose(root, identifiers[:length])
            if intent_digest(historical) == digest:
                return historical
        raise ValueError("Migration destination could not be resolved")

    def compose(
        self, root: ModernizationIntentPlan, identifiers: list[str]
    ) -> tuple[ModernizationIntentPlan, set[str]]:
        effective = root.model_copy(deep=True)
        root_digest = intent_digest(root)
        digests = {root_digest}
        if len(identifiers) > 3 or len(set(identifiers)) != len(identifiers):
            raise ValueError("Invalid supplement chain: duplicate or excessive plans")
        for identifier in identifiers:
            saved = self._load(identifier)
            if saved.root_plan_id != root.plan_id or saved.root_digest != root_digest:
                raise ValueError("Supplement belongs to another root destination")
            if saved.parent_digest != intent_digest(effective):
                raise ValueError("Supplement parent does not match the ordered chain")
            self._validate(root, saved.plan)
            plan = saved.plan.model_copy(deep=True)
            prefix = f"supp:{identifier}:"
            for ref in plan.evidence:
                ref.id = prefix + ref.id
            for target in plan.targets:
                target.evidence_ids = [prefix + item for item in target.evidence_ids]
            for objective in plan.objectives:
                objective.id = prefix + objective.id
                objective.evidence_ids = [prefix + item for item in objective.evidence_ids]
                objective.depends_on = [prefix + item for item in objective.depends_on]
                if objective.target is not None:
                    objective.target.evidence_ids = [
                        prefix + item for item in objective.target.evidence_ids
                    ]
            _supersede(effective, plan)
            effective.evidence.extend(plan.evidence)
            effective.targets.extend(plan.targets)
            effective.objectives.extend(plan.objectives)
            effective.limitations.extend(plan.limitations)
            effective = ModernizationIntentPlan.model_validate(effective.model_dump())
            digests.add(intent_digest(effective))
        return effective, digests


def _supersede(effective: ModernizationIntentPlan, additions: ModernizationIntentPlan) -> None:
    for old in effective.objectives:
        if (
            old.disposition != "executable"
            or old.target is None
            or old.target.component != "dependency"
        ):
            continue
        for new in additions.objectives:
            target = new.target
            same_coordinate = (
                target is not None
                and (target.group, target.artifact) == (old.target.group, old.target.artifact)
                and target.version != old.target.version
            )
            same_family = any(
                a.recipe == b.recipe == "refinery.UpgradeBootFamily"
                and a.options.get("property") == b.options.get("property")
                and a.options.get("newVersion") != b.options.get("newVersion")
                for a in old.transformations
                for b in new.transformations
            )
            if same_coordinate or same_family:
                if old.required:
                    raise ValueError("Follow-up conflicts with a required dependency target")
                old.disposition = "advisory"
                old.rationale = (
                    f"Superseded by follow-up {new.id}; original objective: {old.rationale}"
                )
                break
