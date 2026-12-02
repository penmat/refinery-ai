import json

import pytest

from refinery_ai.modernization.owners import pom_owners
from refinery_ai.modernization.security import boot_family_remediation
from refinery_ai.modernization.versions import VersionCandidate, VersionCandidateProvider


def test_managed_override_survives_versionless_direct_declaration(tmp_path, monkeypatch):
    parsed = pom_owners("""<project><parent><groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-parent</artifactId><version>3.5.16</version></parent>
    <dependencyManagement><dependencies><dependency><groupId>org.postgresql</groupId>
    <artifactId>postgresql</artifactId><version>42.7.1</version></dependency></dependencies>
    </dependencyManagement><dependencies><dependency><groupId>org.postgresql</groupId>
    <artifactId>postgresql</artifactId></dependency></dependencies></project>""")
    owners = {":".join(key): value for key, value in parsed.items()}
    provider = VersionCandidateProvider(tmp_path)
    monkeypatch.setattr(
        provider,
        "candidates",
        lambda *a: [VersionCandidate(version="42.7.2", source="metadata", retrieved_at="today")],
    )
    monkeypatch.setattr(
        provider,
        "managed_versions",
        lambda *a, property_overrides=None, **kw: {
            ("org.postgresql", "postgresql"): "42.7.2" if property_overrides else "42.7.1"
        },
    )

    class Scanner:
        def query(self, purls):
            return {p: [] for p in purls}

    member = dict(group="org.postgresql", artifact="postgresql", version="42.7.1")
    assert boot_family_remediation(member, [member], owners, "3.5.16", provider, Scanner()) is None


def test_unknown_imported_bom_prevents_claiming_boot_ownership(tmp_path, monkeypatch):
    provider = VersionCandidateProvider(tmp_path)
    monkeypatch.setattr(
        provider,
        "candidates",
        lambda *a: [VersionCandidate(version="42.7.2", source="metadata", retrieved_at="today")],
    )
    monkeypatch.setattr(
        provider,
        "managed_versions",
        lambda *a, property_overrides=None, **kw: {
            ("org.postgresql", "postgresql"): "42.7.2" if property_overrides else "42.7.1"
        },
    )

    class Scanner:
        def query(self, purls):
            return {p: [] for p in purls}

    member = dict(group="org.postgresql", artifact="postgresql", version="42.7.1")
    owners = {
        "org.springframework.boot:spring-boot-starter-parent": {
            "kind": "parent",
            "version": "3.5.16",
        },
        "com.example:platform": {"kind": "bom", "version": "1.0.0"},
    }
    assert boot_family_remediation(member, [member], owners, "3.5.16", provider, Scanner()) is None


def family_plan(tmp_path, group, artifact, target_version, prop, property_version, proof=None):
    from refinery_ai.modernization.models import ModernizationIntentPlan
    from refinery_ai.recipes.catalog import RecipeCatalogSession
    from refinery_ai.recipes.sources import RecipeSource

    recipe = "refinery.UpgradeBootFamily"
    catalog = RecipeCatalogSession(
        [
            RecipeSource(
                recipe=recipe,
                display_name="family",
                description="family",
                repository="refinery",
                file_path="wrapper",
                artifact="org.openrewrite:rewrite-maven:8.90.2",
            )
        ]
    )
    catalog.get(recipe)
    target = dict(
        component="dependency",
        group=group,
        artifact=artifact,
        version=target_version,
        evidence_ids=["family"],
        rationale="repair",
    )
    plan = ModernizationIntentPlan.model_validate(
        dict(
            plan_id="test",
            repository=tmp_path,
            source_revision="a",
            build_fingerprint="b",
            source_fingerprint="s",
            requested_jdk=17,
            mode="full",
            targets=[target],
            evidence=[dict(id="family", source="metadata", detail=json.dumps(proof or {}))],
            objectives=[
                dict(
                    id="fix",
                    category="security",
                    rationale="repair",
                    evidence_ids=["family"],
                    target=target,
                    transformations=[
                        dict(
                            recipe=recipe,
                            artifact="org.openrewrite:rewrite-maven:8.90.2",
                            effects=["security"],
                            options=dict(property=prop, newVersion=property_version),
                        )
                    ],
                    completion=dict(kind="finding", analyzer="dependencies", finding_ids=["CVE"]),
                )
            ],
        )
    )
    return plan, catalog


def test_uniform_family_cannot_change_target_to_same_major_different_version(tmp_path):
    from refinery_ai.modernization.validation import validate_intent

    plan, catalog = family_plan(
        tmp_path, "org.postgresql", "postgresql", "42.7.4", "postgresql.version", "42.2.0"
    )
    with pytest.raises(ValueError, match="target"):
        validate_intent(plan, catalog)


def test_bom_family_requires_exact_saved_member_resolution(tmp_path):
    from refinery_ai.modernization.validation import validate_intent

    proof = dict(
        kind="boot-family-resolution",
        property="jackson-bom.version",
        property_version="2.18.1",
        members={"com.fasterxml.jackson.core:jackson-annotations": "2.18.0"},
    )
    plan, catalog = family_plan(
        tmp_path,
        "com.fasterxml.jackson.core",
        "jackson-annotations",
        "2.18.0",
        "jackson-bom.version",
        "2.18.1",
        proof,
    )
    validate_intent(plan, catalog)
    plan.objectives[0].transformations[0].options["newVersion"] = "2.17.0"
    with pytest.raises(ValueError, match="target"):
        validate_intent(plan, catalog)


@pytest.mark.parametrize(
    "group,artifact,prop",
    [
        ("org.apache.logging.log4j", "log4j-core", "log4j2.version"),
        ("org.springframework", "spring-core", "spring-framework.version"),
    ],
)
def test_uniform_bom_family_requires_property_equal_to_member(tmp_path, group, artifact, prop):
    from refinery_ai.modernization.validation import validate_intent

    proof = dict(
        kind="boot-family-resolution",
        property=prop,
        property_version="2.1.0",
        members={f"{group}:{artifact}": "2.2.0"},
    )
    plan, catalog = family_plan(tmp_path, group, artifact, "2.2.0", prop, "2.1.0", proof)
    with pytest.raises(ValueError, match="target"):
        validate_intent(plan, catalog)
