from pathlib import Path
from unittest.mock import Mock

import pytest

from refinery_ai.discovery import discover

FIXTURE = Path(__file__).parent / "fixtures/zfile-bootstrap"
PATHS = {
    "DriveConfigService.java": "service/DriveConfigService.java",
    "DriveContext.java": "context/DriveContext.java",
    "SystemConfig.java": "model/entity/SystemConfig.java",
    "StorageConfig.java": "model/entity/StorageConfig.java",
}
BASE = "src/main/java/im/zhaojun/zfile/"
CONFIG = "src/main/resources/application.yml"


def project(root, h2="1.4.200"):
    pin = "" if h2 is None else f"<version>{h2}</version>"
    (root / "pom.xml").write_text(f"""<project><modelVersion>4.0.0</modelVersion>
    <parent><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-parent</artifactId><version>2.7.18</version></parent>
    <dependencies><dependency><groupId>com.h2database</groupId><artifactId>h2</artifactId>{pin}<scope>runtime</scope></dependency>
    <dependency><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-data-jpa</artifactId></dependency>
    </dependencies></project>""")
    for name, relative in PATHS.items():
        path = root / BASE / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text((FIXTURE / name).read_text())
    path = root / CONFIG
    path.parent.mkdir(parents=True)
    path.write_text("""# Preserve this comment and the existing database path.
zfile:
  db:
    path: ${user.home}/.zfile/db/zfile
spring:
  profiles:
    active: prod
  datasource:
    driver-class-name: org.h2.Driver
    url: jdbc:h2:${zfile.db.path}
  jpa:
    hibernate:
      ddl-auto: update
    defer-datasource-initialization: true
  sql:
    init:
      mode: always
      data-locations: classpath:db/data.sql
""")
    return root


def prepare(root, **kwargs):
    from refinery_ai.legacy_drive_bootstrap_support import prepare_legacy_drive_bootstrap_edits

    return prepare_legacy_drive_bootstrap_edits(root, **kwargs)


def test_only_verified_url_and_injection_edge_change(tmp_path):
    project(tmp_path)
    service = tmp_path / BASE / PATHS["DriveConfigService.java"]
    config = tmp_path / CONFIG
    originals = {p: p.read_text() for p in (service, config)}
    changes = prepare(tmp_path)
    assert set(changes) == {service, config}
    assert changes[config] == originals[config].replace(
        "jdbc:h2:${zfile.db.path}", "jdbc:h2:${zfile.db.path};NON_KEYWORDS=KEY,VALUE"
    )
    assert changes[service] == originals[service].replace(
        "    @Resource\n    private DriveContext driveContext;",
        "    @Resource\n    @org.springframework.context.annotation.Lazy\n"
        "    private DriveContext driveContext;",
    )
    assert {p: p.read_text() for p in originals} == originals
    for path, content in changes.items():
        path.write_text(content)
    assert prepare(tmp_path) == {}


def test_old_javax_resource_shape_is_supported(tmp_path):
    project(tmp_path)
    for path in (tmp_path / BASE).rglob("*.java"):
        path.write_text(path.read_text().replace("jakarta.", "javax."))
    assert len(prepare(tmp_path)) == 2


def test_unrelated_project_is_unchanged(tmp_path):
    assert prepare(tmp_path) == {}


@pytest.mark.parametrize(
    "case",
    [
        "profile",
        "duplicate_url",
        "import",
        "dynamic_profile",
        "different_url",
        "cycle_edge",
        "resource_name",
        "other_lazy",
        "entity_column",
        "missing_context",
        "datasource_bean",
    ],
)
def test_unknown_ownership_is_rejected_before_writes(tmp_path, case):
    project(tmp_path)
    config = tmp_path / CONFIG
    service = tmp_path / BASE / PATHS["DriveConfigService.java"]
    if case == "profile":
        config.with_name("application-prod.yml").write_text("spring: {}\n")
    elif case == "duplicate_url":
        config.write_text(
            config.read_text().replace("    url:", "    url: jdbc:h2:other\n    url:")
        )
    elif case == "import":
        config.write_text(
            config.read_text().replace(
                "spring:\n", "spring:\n  config:\n    import: optional:file:external.yml\n"
            )
        )
    elif case == "dynamic_profile":
        config.write_text(config.read_text().replace("active: prod", "active: ${PROFILE}"))
    elif case == "different_url":
        config.write_text(
            config.read_text().replace("jdbc:h2:${zfile.db.path}", "jdbc:mysql://localhost/db")
        )
    elif case == "cycle_edge":
        service.write_text(
            service.read_text().replace(
                "private DriveContext driveContext;", "private OtherContext driveContext;"
            )
        )
    elif case == "resource_name":
        service.write_text(
            service.read_text().replace(
                "@Resource\n    private DriveContext",
                '@Resource(name = "custom")\n    private DriveContext',
            )
        )
    elif case == "other_lazy":
        service.write_text(
            service.read_text().replace(
                "@Resource\n    private DriveContext",
                "@Resource\n    @Lazy(false)\n    private DriveContext",
            )
        )
    elif case == "entity_column":
        path = tmp_path / BASE / PATHS["StorageConfig.java"]
        path.write_text(
            path.read_text().replace(
                "private String value;", '@Column(name = "other")\n    private String value;'
            )
        )
    elif case == "missing_context":
        (tmp_path / BASE / PATHS["DriveContext.java"]).unlink()
    else:
        path = tmp_path / BASE / "CustomConfig.java"
        path.write_text("class CustomConfig { @Bean DataSource dataSource() { return custom; } }")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    with pytest.raises(ValueError, match="legacy drive"):
        prepare(tmp_path)
    assert {p: p.read_bytes() for p in before} == before


def test_post_rewrite_requires_actual_h2_target_before_url_edit(tmp_path):
    project(tmp_path)
    with pytest.raises(ValueError, match="H2"):
        prepare(tmp_path, after_rewrite=True, h2_version="2.3.232", boot_version="3.5.16")
    pom = tmp_path / "pom.xml"
    pom.write_text(pom.read_text().replace("1.4.200", "2.3.232").replace("2.7.18", "3.5.16"))
    assert (
        len(prepare(tmp_path, after_rewrite=True, h2_version="2.3.232", boot_version="3.5.16")) == 2
    )


def test_planning_freezes_h2_bom_and_both_source_options(tmp_path):
    from refinery_ai.modernization.boot_companions import companion_options

    project(tmp_path)
    versions = Mock()
    versions.managed_versions.return_value = {("com.h2database", "h2"): "2.3.232"}
    assert companion_options(discover(tmp_path), "3.5.16", versions) == {
        "h2Version": "2.3.232",
        "preserveLegacyH2Keywords": True,
        "deferLegacyDriveContext": True,
    }


def options():
    return {
        "groupId": "org.springframework.boot",
        "artifactId": "spring-boot-starter-parent",
        "newVersion": "3.5.16",
        "migrateJakarta": True,
        "h2Version": "2.3.232",
        "preserveLegacyH2Keywords": True,
        "deferLegacyDriveContext": True,
    }


def test_saved_boot_options_include_exact_driver_upgrade():
    from refinery_ai.modernization.transformations import recipe_entries

    entries = recipe_entries("refinery.UpgradeSpringBoot", options())
    assert {
        "org.openrewrite.maven.UpgradeDependencyVersion": {
            "groupId": "com.h2database",
            "artifactId": "h2",
            "newVersion": "2.3.232",
        }
    } in entries
    assert entries[0] == {
        "org.openrewrite.maven.UpgradeParentVersion": {
            "groupId": "org.springframework.boot",
            "artifactId": "spring-boot-starter-parent",
            "newVersion": "3.5.16",
        }
    }


@pytest.mark.parametrize("case", ["driver_missing", "old_driver", "lazy_missing", "keyword_false"])
def test_partial_or_unsafe_saved_options_are_rejected(case):
    from refinery_ai.modernization.transformations import validate_options

    value = options()
    if case == "driver_missing":
        value.pop("h2Version")
    elif case == "old_driver":
        value["h2Version"] = "1.4.200"
    elif case == "lazy_missing":
        value.pop("deferLegacyDriveContext")
    else:
        value["preserveLegacyH2Keywords"] = False
    with pytest.raises(ValueError):
        validate_options("refinery.UpgradeSpringBoot", value)


@pytest.mark.parametrize("case", ["dry_run", "failed", "driver_unchanged", "success"])
def test_driver_upgrade_gates_atomic_source_changes(tmp_path, monkeypatch, case):
    import refinery_ai.openrewrite as rewrite
    from refinery_ai.models import VerificationResult
    from refinery_ai.openrewrite import OpenRewriteAdapter

    project(tmp_path)
    before = (tmp_path / CONFIG).read_text()

    def execute(*args, **kwargs):
        assert (tmp_path / CONFIG).read_text() == before
        if case == "success":
            pom = tmp_path / "pom.xml"
            pom.write_text(
                pom.read_text().replace("1.4.200", "2.3.232").replace("2.7.18", "3.5.16")
            )
        return VerificationResult(
            command=["fixture-rewrite"], exit_code=1 if case == "failed" else 0, duration_seconds=0
        )

    monkeypatch.setattr(rewrite, "verify", execute)
    result = OpenRewriteAdapter(frozenset({"refinery.UpgradeSpringBoot"})).run(
        discover(tmp_path), "refinery.UpgradeSpringBoot", apply=case != "dry_run", options=options()
    )
    assert result.exit_code == (1 if case in {"failed", "driver_unchanged"} else 0)
    assert (tmp_path / CONFIG).read_text() == (
        before.replace(
            "jdbc:h2:${zfile.db.path}", "jdbc:h2:${zfile.db.path};NON_KEYWORDS=KEY,VALUE"
        )
        if case == "success"
        else before
    )
    assert (
        "@org.springframework.context.annotation.Lazy"
        in (tmp_path / BASE / PATHS["DriveConfigService.java"]).read_text()
    ) == (case == "success")


def test_historical_plan_without_flags_keeps_source_behavior(tmp_path):
    from refinery_ai.boot_source_support import prepare_boot_source_edits

    project(tmp_path)
    old = {
        k: v
        for k, v in options().items()
        if k not in {"h2Version", "preserveLegacyH2Keywords", "deferLegacyDriveContext"}
    }
    assert prepare_boot_source_edits(tmp_path, old) == {}


@pytest.mark.parametrize("webdav", [False, True])
def test_normal_full_plan_selects_fix_and_manual_database_limitation(tmp_path, monkeypatch, webdav):
    from test_modernization_resolver import evidence

    from refinery_ai.config import Settings
    from refinery_ai.modernization.resolver import DestinationChoices, resolve_intent
    from refinery_ai.modernization.versions import VersionCandidateProvider
    from refinery_ai.recipes.catalog import RecipeCatalogSession
    from refinery_ai.recipes.sources import RecipeSource

    project(tmp_path)
    if webdav:
        from test_legacy_webdav_support import FIXTURE as DAV_FIXTURE
        from test_legacy_webdav_support import PATHS as DAV_PATHS

        for name, relative in DAV_PATHS.items():
            path = tmp_path / BASE / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text((DAV_FIXTURE / name).read_text())
        pom = tmp_path / "pom.xml"
        pom.write_text(
            pom.read_text().replace(
                "</dependencies>",
                "<dependency><groupId>cn.dev33</groupId><artifactId>sa-token-spring-boot3-starter</artifactId><version>1.46.0</version></dependency></dependencies>",
            )
        )
        monkeypatch.setattr(
            VersionCandidateProvider, "candidates", lambda *args: [Mock(version="1.46.0")]
        )
    observed = evidence(tmp_path)
    observed.snapshot = discover(tmp_path)
    observed.snapshot.java_version = "17"
    observed.module_versions["."]["spring_boot"] = "2.7.18"
    observed.owners = {
        "org.springframework.boot:spring-boot-starter-parent": {
            "version": "2.7.18",
            "kind": "parent",
        }
    }
    monkeypatch.setattr(
        VersionCandidateProvider,
        "managed_versions",
        lambda *args, **kwargs: {("com.h2database", "h2"): "2.3.232"},
    )

    class Planner:
        def resolve(self, request):
            return DestinationChoices(spring_boot_version="3.5.16", rationale="Verified target")

    catalog = RecipeCatalogSession(
        [
            RecipeSource(
                recipe="org.openrewrite.java.migrate.UpgradeToJava17",
                display_name="Java17",
                description="fixture",
                repository="openrewrite",
                file_path="java17.yml",
                artifact="org.openrewrite.recipe:rewrite-migrate-java:3.42.1",
                recipe_list=[{"org.openrewrite.java.migrate.UpgradeJavaVersion": {"version": 17}}],
            ),
            RecipeSource(
                recipe="refinery.UpgradeSpringBoot",
                display_name="Pinned Boot",
                description="Atomic migration",
                repository="refinery",
                file_path="modernization/transformations.py",
                artifact="org.openrewrite.recipe:rewrite-migrate-java:3.42.1",
            ),
        ]
    )
    result = resolve_intent(
        tmp_path, 17, "full", Settings(), planner=Planner(), evidence=observed, catalog=catalog
    )
    assert not result.blocked_reasons
    step = next(o for o in result.objectives if o.id == "spring-boot").transformations[0]
    expected = options()
    if webdav:
        expected.update(saTokenVersion="1.46.0", preserveLegacyWebDavMethods=True)
    assert step.options == expected
    assert any(
        "manual offline export" in text and "does not open" in text for text in result.limitations
    )


@pytest.mark.parametrize("version", ["1.4.197", "1.4.200", "2.3.232"])
def test_verified_h2_source_versions(version, tmp_path):
    from refinery_ai.modernization.boot_companions import companion_options

    project(tmp_path, version)
    versions = Mock()
    versions.managed_versions.return_value = {("com.h2database", "h2"): "2.3.232"}
    assert companion_options(discover(tmp_path), "3.5.16", versions)["h2Version"] == "2.3.232"


@pytest.mark.parametrize(
    "version,pin",
    [("2.4.240", "2.3.232"), ("1.4.199", "2.3.232"), ("1.4.197", ""), ("1.4.197", "1.4.200")],
)
def test_unknown_h2_mapping_fails_closed(version, pin, tmp_path):
    from refinery_ai.modernization.boot_companions import companion_options

    project(tmp_path, version)
    versions = Mock()
    versions.managed_versions.return_value = {("com.h2database", "h2"): pin}
    with pytest.raises(ValueError, match="H2"):
        companion_options(discover(tmp_path), "3.5.16", versions)


@pytest.mark.parametrize("case", ["foreign_entity", "duplicate_property", "custom_pool"])
def test_unknown_bootstrap_owners_rejected(case, tmp_path):
    project(tmp_path)
    if case == "foreign_entity":
        path = tmp_path / BASE / PATHS["SystemConfig.java"]
        path.write_text(path.read_text().replace("jakarta.persistence.Lob", "custom.Lob"))
    elif case == "duplicate_property":
        path = tmp_path / "pom.xml"
        path.write_text(
            path.read_text()
            .replace(
                "</project>",
                "<properties><h2pin>1.4.200</h2pin><h2pin>2.3.232</h2pin></properties></project>",
            )
            .replace("<version>1.4.200</version>", "<version>${h2pin}</version>")
        )
    else:
        path = tmp_path / CONFIG
        path.write_text(
            path.read_text().replace(
                "    driver-class-name:", "    type: custom.Pool\n    driver-class-name:"
            )
        )
    with pytest.raises(ValueError):
        prepare(tmp_path)


@pytest.mark.parametrize("case", ["aliased_management", "duplicate_version"])
def test_post_rewrite_rejects_hidden_h2_owner(case, tmp_path):
    project(tmp_path, None if case == "aliased_management" else "2.3.232")
    pom = tmp_path / "pom.xml"
    source = pom.read_text().replace("2.7.18", "3.5.16")
    if case == "aliased_management":
        source = source.replace(
            "</project>",
            """<properties><db.group>com.h2database</db.group></properties>
        <dependencyManagement><dependencies><dependency><groupId>${db.group}</groupId>
        <artifactId>h2</artifactId><version>1.4.197</version></dependency></dependencies>
        </dependencyManagement></project>""",
        )
    else:
        source = source.replace(
            "<version>2.3.232</version>", "<version>2.3.232</version><version>1.4.197</version>"
        )
    pom.write_text(source)
    with pytest.raises(ValueError):
        prepare(tmp_path, after_rewrite=True, h2_version="2.3.232", boot_version="3.5.16")


def test_actual_published_pom_allows_unrelated_httpclient_management(tmp_path):
    project(tmp_path)
    (tmp_path / "pom.xml").write_bytes((FIXTURE / "pom.boot-3.5.16.xml").read_bytes())
    assert (
        len(prepare(tmp_path, after_rewrite=True, h2_version="2.3.232", boot_version="3.5.16")) == 2
    )


@pytest.mark.parametrize("group,artifact", [("${unknown}", "h2"), ("com.h2database", "${unknown}")])
def test_unresolved_management_coordinates_fail_closed(tmp_path, group, artifact):
    project(tmp_path)
    pom = tmp_path / "pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "</project>",
            f"<dependencyManagement><dependencies><dependency><groupId>{group}</groupId><artifactId>{artifact}</artifactId><version>1.4.197</version></dependency></dependencies></dependencyManagement></project>",
        )
    )
    with pytest.raises(ValueError):
        prepare(tmp_path)
