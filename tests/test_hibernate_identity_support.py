"""Standard identity support is based on mappings, not application identities."""

import pytest

from refinery_ai.discovery import discover
from refinery_ai.modernization.boot_capabilities import discover_boot_gaps


def project(root, source, namespace="javax", filename="domain/Record.java"):
    (root / "pom.xml").write_text(
        "<project><modelVersion>4.0.0</modelVersion><parent>"
        "<groupId>org.springframework.boot</groupId>"
        "<artifactId>spring-boot-starter-parent</artifactId><version>2.7.18</version>"
        "</parent><dependencies><dependency><groupId>org.springframework.boot</groupId>"
        "<artifactId>spring-boot-starter-data-jpa</artifactId></dependency>"
        "</dependencies></project>"
    )
    path = root / "src/main/java" / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source.replace("PERSISTENCE", namespace + ".persistence"))
    return path


IDENTITY = """import PERSISTENCE.*;
@Entity class Record {
    @Id @GeneratedValue(strategy = GenerationType.IDENTITY) private Long key;
}
"""


@pytest.mark.parametrize("namespace", ["javax", "jakarta"])
@pytest.mark.parametrize(
    "source",
    [
        IDENTITY,
        IDENTITY.replace("@Entity class Record", "@MappedSuperclass abstract class Root")
        + "@Entity class Delivery extends Root {}",
        """import PERSISTENCE.*;
        @Entity class Item {
            private Integer id;
            @GeneratedValue(strategy=GenerationType.IDENTITY) @Id
            public Integer getId() { return id; }
        }""",
        """@PERSISTENCE.Entity class Asset {
            @PERSISTENCE.Id
            @PERSISTENCE.GeneratedValue(strategy=PERSISTENCE.GenerationType.IDENTITY)
            protected long identifier;
        }""",
        """import PERSISTENCE.Entity;
        import PERSISTENCE.Id;
        import PERSISTENCE.GeneratedValue;
        import static PERSISTENCE.GenerationType.IDENTITY;
        @Entity class Package {
            @Id @GeneratedValue(strategy=IDENTITY) @PERSISTENCE.Column(name="id") Long id;
        }""",
    ],
)
def test_standard_identity_needs_no_manual_manifest(tmp_path, source, namespace):
    path = project(tmp_path, source, namespace)
    before = path.read_bytes()
    assert discover_boot_gaps(discover(tmp_path), "3.5.16") == []
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "source",
    [
        IDENTITY.replace("GenerationType.IDENTITY", "GenerationType.AUTO"),
        IDENTITY.replace("strategy = GenerationType.IDENTITY", ""),
        IDENTITY.replace("GenerationType.IDENTITY", "GenerationType.SEQUENCE"),
        IDENTITY.replace("GenerationType.IDENTITY", 'GenerationType.IDENTITY, generator="named"'),
        IDENTITY + "@Entity class Other { @Id @GeneratedValue Long id; }",
        IDENTITY
        + '@org.hibernate.annotations.GenericGenerator(name="custom", strategy="custom")'
        + " class Custom {}",
        IDENTITY.replace("import PERSISTENCE.*;", "import other.*;"),
        IDENTITY + "class Other { @javax.persistence.custom.GeneratedValue Long id; }",
        IDENTITY + "@interface GeneratedValue { GenerationType strategy(); }",
        IDENTITY.replace("@Id @GeneratedValue", "@GeneratedValue"),
        IDENTITY.replace("@Id @GeneratedValue", "@EmbeddedId @GeneratedValue"),
        IDENTITY.replace("@Entity", "@Entity @IdClass(Key.class)"),
        IDENTITY.replace("@Id @GeneratedValue", "@Id Long other; @GeneratedValue"),
        IDENTITY.replace(
            "@Id @GeneratedValue",
            "@Id @org.hibernate.annotations.IdGeneratorType(Custom.class) @GeneratedValue",
        ),
        IDENTITY.replace("@Entity", "@interface Fake {} @Fake"),
        IDENTITY.replace("private Long key", "private String key"),
        IDENTITY.replace(
            "import PERSISTENCE.*;", "import PERSISTENCE.*; import other.GeneratedValue;"
        ),
    ],
)
def test_unknown_or_mixed_mapping_keeps_verification_gap(tmp_path, source):
    project(tmp_path, source)
    assert any(
        gap.capability == "hibernate-identifiers"
        for gap in discover_boot_gaps(discover(tmp_path), "3.5.16")
    )


@pytest.mark.parametrize("filename", ["orm.xml", "persistence.xml", "mapping.hbm.xml"])
def test_xml_mapping_cannot_be_overridden_by_java_identity(tmp_path, filename):
    project(tmp_path, IDENTITY)
    mapping = tmp_path / "src/main/resources/META-INF" / filename
    mapping.parent.mkdir(parents=True)
    mapping.write_text("<mapping/>")
    assert any(
        gap.capability == "hibernate-identifiers"
        for gap in discover_boot_gaps(discover(tmp_path), "3.5.16")
    )


def test_identity_decoy_does_not_hide_auto_mapping(tmp_path):
    source = IDENTITY.replace("GenerationType.IDENTITY", "GenerationType.AUTO")
    source += "\n// @GeneratedValue(strategy=GenerationType.IDENTITY)\n"
    source += 'class Text { String example = "@GeneratedValue(strategy=GenerationType.IDENTITY)"; }'
    project(tmp_path, source)
    assert any(
        g.capability == "hibernate-identifiers"
        for g in discover_boot_gaps(discover(tmp_path), "3.5.16")
    )


@pytest.mark.parametrize(
    "extra",
    [
        "@Entity class Other { @Id @org.hibernate.annotations.UuidGenerator java.util.UUID id; }",
        "@Entity class Other extends Record { @Id Long second; }",
    ],
)
def test_identity_does_not_hide_other_identifier_strategies(tmp_path, extra):
    project(tmp_path, IDENTITY + extra)
    assert any(
        g.capability == "hibernate-identifiers"
        for g in discover_boot_gaps(discover(tmp_path), "3.5.16")
    )


def test_multiple_ids_on_one_entity_require_verification(tmp_path):
    project(tmp_path, IDENTITY.replace("private Long key;", "private Long key; @Id Long other;"))
    assert any(
        g.capability == "hibernate-identifiers"
        for g in discover_boot_gaps(discover(tmp_path), "3.5.16")
    )


@pytest.mark.parametrize("inherited", [False, True])
def test_multiple_generated_ids_require_verification(tmp_path, inherited):
    second = "@Id @GeneratedValue(strategy=GenerationType.IDENTITY) Long second;"
    source = (
        IDENTITY + "@Entity class Child extends Record { " + second + " }"
        if inherited
        else IDENTITY.replace("private Long key;", "private Long key; " + second)
    )
    project(tmp_path, source)
    assert any(
        g.capability == "hibernate-identifiers"
        for g in discover_boot_gaps(discover(tmp_path), "3.5.16")
    )


def test_identity_inherited_from_separate_mapped_superclass(tmp_path):
    project(tmp_path, IDENTITY.replace("@Entity class Record", "@MappedSuperclass class Record"))
    (tmp_path / "src/main/java/domain/Delivery.java").write_text(
        "import javax.persistence.Entity; @Entity class Delivery extends Record {}"
    )
    assert discover_boot_gaps(discover(tmp_path), "3.5.16") == []


def test_assigned_string_id_does_not_require_generator_verification(tmp_path):
    project(tmp_path, IDENTITY + "@Entity class Account { @Id private String username; }")
    assert discover_boot_gaps(discover(tmp_path), "3.5.16") == []


@pytest.mark.parametrize("key", ["spring.jpa.mappingResources", "spring.jpa.mapping_resources"])
def test_relaxed_mapping_property_names_require_verification(tmp_path, key):
    project(tmp_path, IDENTITY)
    resource = tmp_path / "src/main/resources/application.properties"
    resource.parent.mkdir(parents=True)
    resource.write_text(key + "=classpath:from-library.xml\n")
    assert any(
        g.capability == "hibernate-identifiers"
        for g in discover_boot_gaps(discover(tmp_path), "3.5.16")
    )


def test_programmatic_mapping_registration_requires_verification(tmp_path):
    project(tmp_path, IDENTITY)
    config = tmp_path / "src/main/java/PersistenceConfig.java"
    config.write_text(
        "class PersistenceConfig { void configure(LocalContainerEntityManagerFactoryBean factory) {"
        ' factory.setMappingResources("from-library.xml"); } }'
    )
    assert any(
        g.capability == "hibernate-identifiers"
        for g in discover_boot_gaps(discover(tmp_path), "3.5.16")
    )


def test_alternate_jvm_entity_cannot_hide_behind_java_identity(tmp_path):
    project(tmp_path, IDENTITY)
    other = tmp_path / "src/main/groovy/Other.groovy"
    other.parent.mkdir(parents=True)
    other.write_text(
        "import javax.persistence.*\n@Entity class Other {"
        " @Id @GeneratedValue(strategy=GenerationType.AUTO) Long id }"
    )
    assert any(
        g.capability == "hibernate-identifiers"
        for g in discover_boot_gaps(discover(tmp_path), "3.5.16")
    )


def test_unrelated_names_do_not_shadow_explicit_jpa_imports(tmp_path):
    project(
        tmp_path,
        "package shipping;\n"
        + IDENTITY.replace(
            "import PERSISTENCE.*;",
            "import PERSISTENCE.Entity; import PERSISTENCE.Id; "
            "import PERSISTENCE.GeneratedValue; import PERSISTENCE.GenerationType;",
        ),
    )
    other = tmp_path / "src/main/java/other/Id.java"
    other.parent.mkdir(parents=True)
    other.write_text("package other; public @interface Id {}\nenum Access { READ, WRITE }")
    assert discover_boot_gaps(discover(tmp_path), "3.5.16") == []


def test_jpa_wildcard_with_standard_java_util_import_is_supported(tmp_path):
    project(tmp_path, "import java.util.*;\n" + IDENTITY)
    assert discover_boot_gaps(discover(tmp_path), "3.5.16") == []


def test_explicit_jpa_import_wins_over_same_package_type(tmp_path):
    project(
        tmp_path,
        "package shipping;\n"
        + IDENTITY.replace(
            "import PERSISTENCE.*;",
            "import PERSISTENCE.*; import PERSISTENCE.Id;",
        ),
    )
    (tmp_path / "src/main/java/domain/Id.java").write_text(
        "package shipping; public @interface Id {}"
    )
    assert discover_boot_gaps(discover(tmp_path), "3.5.16") == []


def test_identity_mapping_does_not_hide_source_escape(tmp_path):
    path = project(tmp_path, IDENTITY)
    path.unlink()
    path.symlink_to(__file__)
    with pytest.raises(ValueError, match="symlinked"):
        discover_boot_gaps(discover(tmp_path), "3.5.16")


def test_non_utf8_properties_do_not_prevent_identity_classification(tmp_path):
    project(tmp_path, IDENTITY)
    resource = tmp_path / "src/main/resources/messages_de.properties"
    resource.parent.mkdir(parents=True)
    resource.write_bytes("welcome=Grüße\n".encode("latin1"))
    assert discover_boot_gaps(discover(tmp_path), "3.5.16") == []


def test_nonstandard_xml_filename_still_requires_verification(tmp_path):
    project(tmp_path, IDENTITY)
    mapping = tmp_path / "src/main/resources/identifiers.xml"
    mapping.parent.mkdir(parents=True)
    mapping.write_text('<entity-mappings xmlns="https://jakarta.ee/xml/ns/persistence/orm"/>')
    assert any(
        g.capability == "hibernate-identifiers"
        for g in discover_boot_gaps(discover(tmp_path), "3.5.16")
    )


def test_configured_external_mapping_still_requires_verification(tmp_path):
    project(tmp_path, IDENTITY)
    config = tmp_path / "src/main/resources/application.properties"
    config.parent.mkdir(parents=True)
    config.write_text("spring.jpa.mapping-resources=${CUSTOM_MAPPING}\n")
    assert any(
        g.capability == "hibernate-identifiers"
        for g in discover_boot_gaps(discover(tmp_path), "3.5.16")
    )


def test_plan_records_test_based_identity_verification_and_preserves_saved_gap(tmp_path):
    from test_generic_boot_capabilities import resolve_framework

    from refinery_ai.modernization.store import (
        IntentPlanStore,
        intent_digest,
        render_intent_summary,
    )

    source = project(tmp_path, IDENTITY.replace("GenerationType.IDENTITY", "GenerationType.AUTO"))
    old = resolve_framework(tmp_path)
    old_digest = intent_digest(old)
    source.write_text(IDENTITY.replace("PERSISTENCE", "javax.persistence"))
    new = resolve_framework(tmp_path)
    step = next(o for o in new.objectives if o.id == "spring-boot").transformations[0]
    assert not step.migration_contract or not step.migration_contract.gaps
    summary = render_intent_summary(new)
    assert "IDENTITY" in summary and "existing tests" in summary
    assert "independent persistence" in summary
    retained = IntentPlanStore(tmp_path).load(old.plan_id)
    assert intent_digest(retained) == old_digest
    old_step = next(o for o in retained.objectives if o.id == "spring-boot").transformations[0]
    assert old_step.migration_contract.gaps[0].capability == "hibernate-identifiers"


def test_identity_plan_does_not_request_legacy_sequence_conversion(tmp_path):
    from test_generic_boot_capabilities import resolve_framework

    project(tmp_path, IDENTITY)
    pom = tmp_path / "pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "</dependencies>",
            "<dependency><groupId>org.flywaydb</groupId><artifactId>flyway-core</artifactId>"
            "</dependency></dependencies>",
        )
    )
    sql = tmp_path / "src/main/resources/db/migration/V1__schema.sql"
    sql.parent.mkdir(parents=True)
    sql.write_text("CREATE SEQUENCE hibernate_sequence;\nCREATE TABLE record (id BIGINT);\n")
    plan = resolve_framework(tmp_path)
    step = next(o for o in plan.objectives if o.id == "spring-boot").transformations[0]
    assert not step.migration_contract or not step.migration_contract.gaps
    assert "preserveLegacyHibernateSequence" not in step.options


@pytest.mark.parametrize("blocker", [None, "build", "explicit-check"])
def test_standard_identity_reaches_generic_repair_and_keeps_verification_gates(tmp_path, blocker):
    import subprocess
    import sys

    from test_generic_boot_capabilities import options
    from test_migration_runner import initialize_git_repository

    from refinery_ai.migration_contracts import MigrationCheck, MigrationContract
    from refinery_ai.migrations.deterministic_repair import DeterministicMigrationRepairer
    from refinery_ai.migrations.runner import MigrationRunner
    from refinery_ai.models import (
        ExecutionType,
        PersistedMigrationPlan,
        RecipeRecommendation,
        RunStatus,
        VerificationResult,
    )
    from refinery_ai.planning_artifacts import MigrationPlanStore
    from refinery_ai.verification_manifest import bind_verification_checks

    initialize_git_repository(tmp_path)
    project(tmp_path, IDENTITY)
    security = tmp_path / "src/main/java/AccessPolicy.java"
    security.write_text(
        "import org.springframework.security.config.annotation.web.configuration."
        "WebSecurityConfigurerAdapter;\n"
        "class AccessPolicy extends WebSecurityConfigurerAdapter {\n"
        " @Override\n protected void configure(HttpSecurity http) throws Exception {\n"
        "  http.authorizeRequests().anyRequest().authenticated();\n }\n}\n"
    )
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-qm",
            "application",
        ],
        cwd=tmp_path,
        check=True,
    )
    snapshot = discover(tmp_path)
    contract = MigrationContract(gaps=discover_boot_gaps(snapshot, "3.5.16"))
    if blocker == "explicit-check":
        contract = bind_verification_checks(
            contract,
            [
                MigrationCheck(
                    id="external",
                    command=[sys.executable, "-c", "raise SystemExit(9)"],
                    capabilities=["hibernate-identifiers"],
                )
            ],
        )
    step = RecipeRecommendation(
        recipe="refinery.UpgradeSpringBoot",
        options=options(),
        migration_contract=contract,
        reason="Upgrade",
        evidence=["boot"],
        expected_benefit="Boot 3",
        priority="high",
        confidence=1,
    )
    store = MigrationPlanStore(tmp_path)
    store.root.mkdir(parents=True)
    (store.root / "identity.json").write_text(
        PersistedMigrationPlan(
            plan_id="identity",
            snapshot=snapshot,
            steps=[step],
        ).model_dump_json()
    )

    class Upgrade:
        def run(self, snapshot, step, **kwargs):
            (snapshot.repository / "upgraded").write_text("Boot 3")
            return VerificationResult(command=["rewrite"], exit_code=0, duration_seconds=0)

    def build(repository, command, **kwargs):
        diagnostic = ""
        if (repository / "upgraded").exists():
            if (
                "extends WebSecurityConfigurerAdapter"
                in (repository / security.relative_to(tmp_path)).read_text()
            ):
                diagnostic = "cannot find symbol: class WebSecurityConfigurerAdapter"
            elif blocker == "build":
                diagnostic = "another compilation failure"
        return VerificationResult(
            command=command, exit_code=int(bool(diagnostic)), stderr=diagnostic, duration_seconds=0
        )

    result = MigrationRunner(
        store,
        runners={ExecutionType.OPENREWRITE: Upgrade()},
        build_verifier=build,
        repairer=DeterministicMigrationRepairer(),
    ).run(apply=True)
    assert len(result.steps[0].repairs) == 1
    assert result.status is (RunStatus.COMPLETED if blocker is None else RunStatus.FAILED)
    if blocker == "explicit-check":
        assert result.steps[0].verification.contract_results[0].exit_code == 9
    if blocker:
        assert result.steps[0].checkpoint is None
