from refinery_ai.inspectors.dependencies.collectors import ResolvedDependencyCollector
from refinery_ai.inspectors.dependencies.osv import OsvClient


def test_osv_preserves_remediation_evidence(monkeypatch):
    payload = {
        "id": "GHSA-test",
        "aliases": ["CVE-test"],
        "references": [{"type": "ADVISORY", "url": "https://example.com/advisory"}],
        "affected": [
            {
                "package": {"ecosystem": "Maven", "name": "g:a"},
                "ranges": [
                    {"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "2.0"}]}
                ],
            }
        ],
    }
    client = OsvClient("https://api.osv.dev", 10)
    monkeypatch.setattr(client, "_request_json", lambda *args: payload)
    result = client._vulnerability("GHSA-test")
    assert result.affected == payload["affected"]
    assert result.aliases == ["CVE-test"]
    assert result.references == payload["references"]
    assert result.retrieved_at


def test_security_inventory_tracks_transitive_owners():
    collector = ResolvedDependencyCollector("3.8.1", 10, 1000)
    tree = {
        "groupId": "app",
        "artifactId": "root",
        "version": "1",
        "children": [
            {
                "groupId": "g",
                "artifactId": "owner",
                "version": "1",
                "children": [{"groupId": "g", "artifactId": "child", "version": "1"}],
            }
        ],
    }
    deps = []
    collector._walk_maven(tree, deps, depth=0)
    assert deps[1].dependency_path == ("g:owner:1", "g:child:1")
    assert deps[1].module == "app:root"


def test_candidate_security_checks(tmp_path):
    from refinery_ai.inspectors.dependencies.models import Vulnerability
    from refinery_ai.modernization.security import remediation_candidates
    from refinery_ai.modernization.versions import VersionCandidateProvider

    versions = VersionCandidateProvider(
        tmp_path,
        fetch=lambda url: (
            "<metadata><versioning><versions><version>1.0.1</version><version>"
            "1.0.2</version></versions></versioning></metadata>"
        ),
    )

    class Scanner:
        def query(self, purls):
            return {
                p: ([Vulnerability("other", None, None, "high")] if p.endswith("1.0.1") else [])
                for p in purls
            }

    result = remediation_candidates("g", "a", "1.0.0", versions, Scanner())
    assert [r.version for r in result] == ["1.0.2"]


def test_bom_candidate_versions_resolve_properties_and_imports(tmp_path):
    from refinery_ai.modernization.versions import VersionCandidateProvider

    def fetch(url):
        if "/child/" in url:
            return (
                "<project><dependencyManagement><dependencies><dependency>"
                "<groupId>g</groupId><artifactId>lib</artifactId><version>"
                "2.0.1</version></dependency></dependencies>"
                "</dependencyManagement></project>"
            )
        return (
            "<project><properties><child.version>2.0</child.version>"
            "</properties><dependencyManagement><dependencies><dependency>"
            "<groupId>g</groupId><artifactId>child</artifactId><version>"
            "${child.version}</version><scope>import</scope><type>pom</type>"
            "</dependency></dependencies></dependencyManagement></project>"
        )

    provider = VersionCandidateProvider(tmp_path, fetch=fetch)
    assert provider.managed_versions("g", "root", "2.0")[("g", "lib")] == "2.0.1"


def test_malformed_osv_result_is_not_clean(monkeypatch):
    import pytest

    from refinery_ai.inspectors.dependencies.models import DependencyAnalysisError

    client = OsvClient("https://api.osv.dev", 10)
    for entry in (None, {"vulns": None}, {"vulns": [{}]}, {"error": "unavailable"}):
        monkeypatch.setattr(
            client, "_request_json", lambda *args, entry=entry: {"results": [entry]}
        )
        with pytest.raises(DependencyAnalysisError, match="unexpected"):
            client.query(["pkg:maven/g/a@1"])


def test_security_considers_newest_patch_and_major_fix(tmp_path):
    from refinery_ai.inspectors.dependencies.models import Vulnerability
    from refinery_ai.modernization.security import remediation_candidates
    from refinery_ai.modernization.versions import VersionCandidateProvider

    provider = VersionCandidateProvider(
        tmp_path,
        fetch=lambda url: (
            "<metadata><versioning><versions>"
            + "".join(f"<version>1.0.{i}</version>" for i in range(1, 22))
            + "<version>2.0.0</version></versions></versioning></metadata>"
        ),
    )

    class Scanner:
        def query(self, purls):
            return {
                p: []
                if p.endswith(("1.0.21", "2.0.0"))
                else [Vulnerability("CVE", None, None, "high")]
                for p in purls
            }

    result = remediation_candidates("g", "a", "1.0.0", provider, Scanner())
    assert [v.version for v in result] == ["1.0.21", "2.0.0"]


def test_transitive_fix_upgrades_declared_bom_owner(tmp_path, monkeypatch):
    from test_modernization_resolver import Planner, evidence

    from refinery_ai.config import Settings
    from refinery_ai.modernization.resolver import resolve_intent
    from refinery_ai.modernization.versions import VersionCandidate, VersionCandidateProvider
    from refinery_ai.recipes.catalog import RecipeCatalogSession
    from refinery_ai.recipes.sources import RecipeSource

    observed = evidence(tmp_path)
    observed.owners = {"g:platform": {"kind": "bom", "version": "1.0.0"}}
    observed.inventory = [{"group": "g", "artifact": "lib", "version": "1.0.0", "direct": False}]
    observed.vulnerabilities = {"pkg:maven/g/lib@1.0.0": [{"id": "CVE-test"}]}
    monkeypatch.setattr(
        VersionCandidateProvider,
        "candidates",
        lambda *args: [
            VersionCandidate(
                version="1.0.1", source="https://repo.test/metadata", retrieved_at="2026-11-17"
            )
        ],
    )
    monkeypatch.setattr(
        VersionCandidateProvider,
        "managed_versions",
        lambda self, g, a, v, **kwargs: {("g", "lib"): v},
    )
    monkeypatch.setattr(OsvClient, "query", lambda self, purls: {p: [] for p in purls})
    catalog = RecipeCatalogSession(
        [
            RecipeSource(
                recipe="org.openrewrite.maven.UpgradeDependencyVersion",
                display_name="Upgrade",
                description="Upgrade",
                repository="openrewrite/rewrite",
                file_path="descriptor",
                artifact="org.openrewrite:rewrite-maven:8.90.2",
            )
        ]
    )
    plan = resolve_intent(
        tmp_path,
        17,
        "recommended",
        Settings(),
        planner=Planner(),
        evidence=observed,
        catalog=catalog,
    )
    objective = next(o for o in plan.objectives if o.category == "security")
    assert objective.disposition == "executable"
    assert objective.target.artifact == "platform"
    assert objective.transformations[0].options == {
        "groupId": "g",
        "artifactId": "platform",
        "newVersion": "1.0.1",
    }


def test_boot_bom_resolves_named_r2dbc_release_train(tmp_path):
    from refinery_ai.modernization.versions import VersionCandidateProvider

    root_pom = """<project>
    <properties><r2dbc-bom.version>Arabba-SR11</r2dbc-bom.version></properties>
    <dependencyManagement><dependencies><dependency><groupId>io.r2dbc</groupId>
    <artifactId>r2dbc-bom</artifactId><version>${r2dbc-bom.version}</version>
    <type>pom</type><scope>import</scope></dependency></dependencies></dependencyManagement></project>"""
    child_pom = """<project><dependencyManagement><dependencies><dependency>
    <groupId>io.r2dbc</groupId><artifactId>r2dbc-spi</artifactId><version>0.8.6.RELEASE</version>
    </dependency></dependencies></dependencyManagement></project>"""
    urls = {
        (
            "https://repo.maven.apache.org/maven2/org/springframework/boot/"
            "spring-boot-dependencies/2.6.2/spring-boot-dependencies-2.6.2.pom"
        ): root_pom,
        (
            "https://repo.maven.apache.org/maven2/io/r2dbc/r2dbc-bom/"
            "Arabba-SR11/r2dbc-bom-Arabba-SR11.pom"
        ): child_pom,
    }
    provider = VersionCandidateProvider(tmp_path, fetch=urls.__getitem__)
    assert provider.managed_versions(
        "org.springframework.boot", "spring-boot-dependencies", "2.6.2"
    ) == {("io.r2dbc", "r2dbc-spi"): "0.8.6.RELEASE"}


def test_boot_family_fix_checks_every_present_member(tmp_path):
    from refinery_ai.inspectors.dependencies.models import Vulnerability
    from refinery_ai.modernization.security import boot_family_remediation
    from refinery_ai.modernization.versions import VersionCandidateProvider

    def fetch(url):
        if url.endswith("maven-metadata.xml"):
            return (
                "<metadata><versioning><versions><version>2.1.1</version><version>"
                "3.0.0</version></versions></versioning></metadata>"
            )
        version = "2.1.1" if "/2.1.1/" in url else "2.1.0"
        if "spring-boot-dependencies" in url:
            return (
                "<project><properties><jackson-bom.version>2.1.0</jackson-bom.vers"
                "ion></properties><dependencyManagement><dependencies><dependency>"
                "<groupId>com.fasterxml.jackson</groupId><artifactId>jackson-bom</"
                "artifactId><version>${jackson-bom.version}</version><scope>import"
                "</scope></dependency></dependencies></dependencyManagement></proj"
                "ect>"
            )
        return (
            "<project><dependencyManagement><dependencies>"
            + "".join(
                f"<dependency><groupId>com.fasterxml.jackson.core</groupId><artifactId>{a}</artifactId><version>{version}</version></dependency>"
                for a in ["jackson-core", "jackson-databind"]
            )
            + "</dependencies></dependencyManagement></project>"
        )

    provider = VersionCandidateProvider(tmp_path, fetch=fetch)
    inventory = [
        dict(group="com.fasterxml.jackson.core", artifact=a, version="2.1.0")
        for a in ["jackson-core", "jackson-databind"]
    ]
    owners = {
        "org.springframework.boot:spring-boot-starter-parent": {
            "kind": "parent",
            "version": "3.2.0",
            "module": ".",
        }
    }

    class Scanner:
        vulnerable = False

        def query(self, purls):
            return {
                p: [Vulnerability("CVE-other", None, None, "high")]
                if self.vulnerable and "jackson-core" in p
                else []
                for p in purls
            }

    scanner = Scanner()
    fix = boot_family_remediation(inventory[1], inventory, owners, "3.2.0", provider, scanner)
    assert fix is not None
    assert fix[0] == "jackson-bom.version"
    assert fix[1].version == "2.1.1"
    scanner.vulnerable = True
    assert (
        boot_family_remediation(inventory[1], inventory, owners, "3.2.0", provider, scanner) is None
    )
    scanner.vulnerable = False
    owners["com.fasterxml.jackson.core:jackson-core"] = {
        "kind": "direct",
        "version": None,
        "property": "custom.jackson.version",
    }
    assert (
        boot_family_remediation(inventory[1], inventory, owners, "3.2.0", provider, scanner) is None
    )
    owners["com.fasterxml.jackson.core:jackson-core"] = {"kind": "direct", "version": "2.1.0"}
    assert (
        boot_family_remediation(inventory[1], inventory, owners, "3.2.0", provider, scanner) is None
    )


def test_mysql_relocation_wrapper_updates_managed_coordinates():
    from refinery_ai.modernization.transformations import recipe_entries

    entries = recipe_entries("refinery.RelocateMySql", {"newVersion": "8.4.1"})
    assert entries[0]["org.openrewrite.maven.ChangeDependencyGroupIdAndArtifactId"] == {
        "oldGroupId": "mysql",
        "oldArtifactId": "mysql-connector-java",
        "newGroupId": "com.mysql",
        "newArtifactId": "mysql-connector-j",
        "newVersion": "8.4.1",
        "changeManagedDependency": True,
        "overrideManagedVersion": True,
    }
    assert (
        entries[1]["org.openrewrite.maven.ChangeManagedDependencyGroupIdAndArtifactId"][
            "newVersion"
        ]
        == "8.4.1"
    )


def test_boot_family_wrapper_is_bounded():
    import pytest

    from refinery_ai.modernization.transformations import recipe_entries

    assert recipe_entries(
        "refinery.UpgradeBootFamily", {"property": "jackson-bom.version", "newVersion": "2.18.1"}
    ) == [
        {"org.openrewrite.maven.AddProperty": {"key": "jackson-bom.version", "value": "2.18.1"}},
        {
            "org.openrewrite.maven.ChangePropertyValue": {
                "key": "jackson-bom.version",
                "newValue": "2.18.1",
            }
        },
    ]
    with pytest.raises(ValueError):
        recipe_entries(
            "refinery.UpgradeBootFamily", {"property": "java.version", "newVersion": "99"}
        )


def test_full_followup_relocates_mysql_and_retains_framework(tmp_path, monkeypatch):
    import json
    from pathlib import Path

    from test_modernization_resolver import evidence

    from refinery_ai.config import Settings
    from refinery_ai.modernization.resolver import DestinationChoices, resolve_intent
    from refinery_ai.modernization.versions import VersionCandidate, VersionCandidateProvider
    from refinery_ai.recipes.catalog import RecipeCatalogSession
    from refinery_ai.recipes.sources import RecipeSource

    observed = evidence(tmp_path)
    observed.snapshot.spring_boot_version = "3.5.16"
    observed.owners = {"mysql:mysql-connector-java": {"kind": "managed", "version": "8.0.28"}}
    observed.inventory = [
        dict(group="mysql", artifact="mysql-connector-java", version="8.0.28", direct=True)
    ]
    observed.vulnerabilities = {
        "pkg:maven/mysql/mysql-connector-java@8.0.28": [{"id": "CVE-mysql"}]
    }

    class Planner:
        def resolve(self, request):
            return DestinationChoices(spring_boot_version="4.0.0", rationale="newer")

    monkeypatch.setattr(
        VersionCandidateProvider,
        "candidates",
        lambda self, g, a: (
            [
                VersionCandidate(
                    version=v, source="https://repo.test/metadata", retrieved_at="2026-11-27"
                )
                for v in ["8.4.1", "9.0.1"]
            ]
            if (g, a) == ("com.mysql", "mysql-connector-j")
            else []
        ),
    )
    monkeypatch.setattr(OsvClient, "query", lambda self, purls: {p: [] for p in purls})
    rows = json.loads(
        (
            Path(__file__).parents[1] / "src/refinery_ai/modernization/data/core-recipes.json"
        ).read_text()
    )
    catalog = RecipeCatalogSession(
        [
            RecipeSource.model_validate(
                {k: v for k, v in r.items() if k not in {"options_metadata", "descriptor_digest"}}
            )
            for r in rows
        ]
    )
    plan = resolve_intent(
        tmp_path,
        17,
        "full",
        Settings(),
        planner=Planner(),
        evidence=observed,
        catalog=catalog,
        followup=True,
    )
    assert not plan.blocked_reasons
    assert next(t.version for t in plan.targets if t.component == "spring_boot") == "3.5.16"
    assert not next(o for o in plan.objectives if o.id == "java").transformations
    repair = next(o for o in plan.objectives if o.category == "security")
    assert repair.target.group == "com.mysql"
    assert repair.target.artifact == "mysql-connector-j"
    assert repair.target.version == "8.4.1"
    assert repair.transformations[0].recipe == "refinery.RelocateMySql"


def test_mysql_relocation_pins_version_even_when_new_coordinate_is_managed():
    from refinery_ai.modernization.transformations import recipe_entries

    options = recipe_entries("refinery.RelocateMySql", {"newVersion": "8.4.1"})[0][
        "org.openrewrite.maven.ChangeDependencyGroupIdAndArtifactId"
    ]
    assert options["overrideManagedVersion"] is True


def test_security_wrappers_reject_unrelated_saved_targets(tmp_path):
    import json
    from pathlib import Path

    import pytest

    from refinery_ai.modernization.models import (
        CompletionPredicate,
        ModernizationIntentPlan,
        ModernizationObjective,
        TargetSelection,
        TransformationSpec,
    )
    from refinery_ai.modernization.validation import validate_intent
    from refinery_ai.recipes.catalog import RecipeCatalogSession
    from refinery_ai.recipes.sources import RecipeSource

    rows = json.loads(
        (
            Path(__file__).parents[1] / "src/refinery_ai/modernization/data/core-recipes.json"
        ).read_text()
    )
    catalog = RecipeCatalogSession(
        [
            RecipeSource.model_validate(
                {k: v for k, v in r.items() if k not in {"options_metadata", "descriptor_digest"}}
            )
            for r in rows
        ]
    )
    target = TargetSelection(
        component="dependency",
        group="g",
        artifact="unrelated",
        version="2.1.1",
        evidence_ids=["discovery"],
        rationale="test",
    )
    for recipe, options in [
        ("refinery.RelocateMySql", {"newVersion": "2.1.1"}),
        ("refinery.UpgradeBootFamily", {"property": "jackson-bom.version", "newVersion": "2.1.1"}),
    ]:
        plan = ModernizationIntentPlan(
            plan_id="test",
            repository=tmp_path,
            source_revision="a",
            build_fingerprint="b",
            source_fingerprint="c",
            requested_jdk=17,
            mode="full",
            evidence=[{"id": "discovery", "source": "pom.xml", "detail": "test"}],
            targets=[target],
            objectives=[
                ModernizationObjective(
                    id="security",
                    category="security",
                    rationale="test",
                    evidence_ids=["discovery"],
                    target=target,
                    transformations=[
                        TransformationSpec(
                            recipe=recipe,
                            artifact="org.openrewrite:rewrite-maven:8.90.2",
                            options=options,
                            effects=["security"],
                        )
                    ],
                    completion=CompletionPredicate(
                        kind="finding", analyzer="dependencies", finding_ids=["CVE"]
                    ),
                )
            ],
        )
        catalog.get(recipe)
        with pytest.raises(ValueError, match="target"):
            validate_intent(plan, catalog)


def test_full_followup_repairs_jackson_family_coherently(tmp_path, monkeypatch):
    import json
    from pathlib import Path

    from test_modernization_resolver import Planner, evidence

    from refinery_ai.config import Settings
    from refinery_ai.modernization.resolver import resolve_intent
    from refinery_ai.modernization.versions import VersionCandidate, VersionCandidateProvider
    from refinery_ai.recipes.catalog import RecipeCatalogSession
    from refinery_ai.recipes.sources import RecipeSource

    observed = evidence(tmp_path)
    observed.snapshot.spring_boot_version = "3.5.16"
    observed.owners = {
        "org.springframework.boot:spring-boot-starter-parent": {
            "kind": "parent",
            "version": "3.5.16",
            "module": ".",
        }
    }
    observed.inventory = [
        dict(group="com.fasterxml.jackson.core", artifact=a, version="2.18.0", direct=False)
        for a in ["jackson-core", "jackson-databind"]
    ]
    observed.vulnerabilities = {
        f"pkg:maven/{d['group']}/{d['artifact']}@2.18.0": [{"id": "CVE-" + d["artifact"]}]
        for d in observed.inventory
    }
    monkeypatch.setattr(
        VersionCandidateProvider,
        "candidates",
        lambda *args: [
            VersionCandidate(
                version="2.18.1", source="https://repo.test/metadata", retrieved_at="2026-11-27"
            )
        ],
    )
    monkeypatch.setattr(
        VersionCandidateProvider,
        "managed_versions",
        lambda *args, property_overrides=None, **kw: {
            ("com.fasterxml.jackson.core", a): "2.18.1" if property_overrides else "2.18.0"
            for a in ["jackson-core", "jackson-databind"]
        },
    )
    monkeypatch.setattr(OsvClient, "query", lambda self, purls: {p: [] for p in purls})
    rows = json.loads(
        (
            Path(__file__).parents[1] / "src/refinery_ai/modernization/data/core-recipes.json"
        ).read_text()
    )
    catalog = RecipeCatalogSession(
        [
            RecipeSource.model_validate(
                {k: v for k, v in r.items() if k not in {"options_metadata", "descriptor_digest"}}
            )
            for r in rows
        ]
    )
    plan = resolve_intent(
        tmp_path,
        17,
        "full",
        Settings(),
        planner=Planner(),
        evidence=observed,
        catalog=catalog,
        followup=True,
    )
    repairs = [o for o in plan.objectives if o.category == "security"]
    assert len(repairs) == 2
    assert all(o.disposition == "executable" and o.target.version == "2.18.1" for o in repairs)
    assert all(
        o.transformations[0].options == {"property": "jackson-bom.version", "newVersion": "2.18.1"}
        for o in repairs
    )
    observed.owners["com.fasterxml.jackson.core:jackson-core"] = {
        "kind": "direct",
        "version": "2.18.0",
    }
    plan = resolve_intent(
        tmp_path,
        17,
        "full",
        Settings(),
        planner=Planner(),
        evidence=observed,
        catalog=catalog,
        followup=True,
    )
    assert all(o.disposition == "advisory" for o in plan.objectives if o.category == "security")


def test_family_candidate_must_not_downgrade_a_present_sibling(tmp_path, monkeypatch):
    from refinery_ai.modernization.security import boot_family_remediation
    from refinery_ai.modernization.versions import VersionCandidate, VersionCandidateProvider

    provider = VersionCandidateProvider(tmp_path)
    monkeypatch.setattr(
        provider,
        "candidates",
        lambda *args: [
            VersionCandidate(
                version="2.18.1", source="https://repo.test/metadata", retrieved_at="2026-11-27"
            )
        ],
    )
    monkeypatch.setattr(
        provider,
        "managed_versions",
        lambda *args, property_overrides=None, **kw: {
            ("com.fasterxml.jackson.core", "jackson-databind"): "2.18.1"
            if property_overrides
            else "2.18.0",
            ("com.fasterxml.jackson.core", "jackson-core"): "2.17.0"
            if property_overrides
            else "2.18.0",
        },
    )

    class Scanner:
        def query(self, purls):
            return {p: [] for p in purls}

    members = [
        dict(group="com.fasterxml.jackson.core", artifact=a, version="2.18.0")
        for a in ["jackson-core", "jackson-databind"]
    ]
    owners = {
        "org.springframework.boot:spring-boot-starter-parent": {
            "kind": "parent",
            "version": "3.5.16",
        }
    }
    assert (
        boot_family_remediation(members[1], members, owners, "3.5.16", provider, Scanner()) is None
    )


def test_versionless_direct_postgres_and_tomcat_keep_boot_property_ownership(tmp_path, monkeypatch):
    from refinery_ai.modernization.security import boot_family_remediation
    from refinery_ai.modernization.versions import VersionCandidate, VersionCandidateProvider

    provider = VersionCandidateProvider(tmp_path)

    class Scanner:
        def query(self, purls):
            return {p: [] for p in purls}

    for group, artifact, current, fixed, prop in [
        ("org.postgresql", "postgresql", "42.7.1", "42.7.2", "postgresql.version"),
        ("org.apache.tomcat.embed", "tomcat-embed-core", "10.1.1", "10.1.2", "tomcat.version"),
        ("org.apache.logging.log4j", "log4j-core", "2.23.0", "2.23.1", "log4j2.version"),
        ("org.springframework", "spring-core", "6.2.0", "6.2.1", "spring-framework.version"),
    ]:
        monkeypatch.setattr(
            provider,
            "candidates",
            lambda *args, fixed=fixed: [
                VersionCandidate(
                    version=fixed, source="https://repo.test/metadata", retrieved_at="2026-11-27"
                )
            ],
        )

        def managed(
            *args,
            property_overrides=None,
            key=(group, artifact),
            fixed=fixed,
            current=current,
            **kw,
        ):
            return {key: fixed if property_overrides else current}

        monkeypatch.setattr(provider, "managed_versions", managed)
        member = dict(group=group, artifact=artifact, version=current, direct=True)
        owners = {
            "org.springframework.boot:spring-boot-starter-parent": {
                "kind": "parent",
                "version": "3.5.16",
            },
            f"{group}:{artifact}": {"kind": "direct", "version": None},
        }
        result = boot_family_remediation(member, [member], owners, "3.5.16", provider, Scanner())
        assert result is not None, prop
        assert result[0] == prop
