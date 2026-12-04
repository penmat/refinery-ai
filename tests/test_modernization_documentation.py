from pathlib import Path

import pytest

from refinery_ai.config import Settings
from refinery_ai.modernization.evidence import collect_evidence
from refinery_ai.modernization.policy import mode_policy
from refinery_ai.modernization.versions import VersionCandidateProvider
from refinery_ai.recipes.catalog import RecipeCatalogSession

FIXTURE = Path(__file__).parent / "fixtures/documentation/ApplicationSwaggerConfig.java"


def project(tmp_path, group="io.springfox", artifact="springfox-boot-starter", version="3.0.0"):
    (tmp_path / "pom.xml").write_text(f"""<project><modelVersion>4.0.0</modelVersion>
    <parent><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-parent</artifactId><version>2.7.18</version></parent>
    <properties><java.version>21</java.version></properties><dependencies><dependency>
    <groupId>{group}</groupId><artifactId>{artifact}</artifactId><version>{version}</version>
    </dependency></dependencies></project>""")
    return collect_evidence(tmp_path, mode_policy("minimal"), Settings())


def provider(tmp_path):
    return VersionCandidateProvider(
        tmp_path / "cache",
        fetch=lambda url: (
            "<metadata><versioning><versions><version>2.8.9</version><version>2.8.17</version><version>2.9.1</version><version>3.0.0</version></versions></versioning></metadata>"
        ),
    )


def plan(tmp_path, observed):
    from refinery_ai.modernization.documentation import plan_documentation_upgrade

    return plan_documentation_upgrade(
        observed, "3.5.16", RecipeCatalogSession([]), provider(tmp_path)
    )


def test_plan_freezes_compatible_version_and_preserves_metadata(tmp_path):
    observed = project(tmp_path)
    file = tmp_path / "src/main/java/example/ApplicationSwaggerConfig.java"
    file.parent.mkdir(parents=True)
    file.write_text(FIXTURE.read_text())
    step = plan(tmp_path, observed)
    assert step.documentation["springdoc_version"] == "2.8.17"
    assert step.documentation["generator_version"] == "6.6.0"
    edit = step.documentation["sources"][0]
    assert edit["before"] == FIXTURE.read_text()
    assert "new io.swagger.v3.oas.models.OpenAPI().info(getApiInfo())" in edit["after"]
    assert "REST Petclinic backend Api Documentation" in edit["after"]
    assert "Vitaliy Fedoriv" in edit["after"]
    assert "http://www.apache.org/licenses/LICENSE-2.0" in edit["after"]
    assert "springfox." not in edit["after"]
    assert "springfoxHandlerProviderBeanPostProcessor" not in edit["after"]
    assert file.read_text() == FIXTURE.read_text()


@pytest.mark.parametrize(
    "group,artifact,version",
    [
        ("org.springdoc", "springdoc-openapi-starter-webmvc-ui", "2.8.17"),
        ("example", "library", "1.0"),
    ],
)
def test_compatible_or_absent_stack_is_unchanged(tmp_path, group, artifact, version):
    assert plan(tmp_path, project(tmp_path, group, artifact, version)) is None


def test_springdoc_one_is_upgraded_separately(tmp_path):
    step = plan(tmp_path, project(tmp_path, "org.springdoc", "springdoc-openapi-ui", "1.8.0"))
    assert step.documentation["stack"] == "springdoc1"


@pytest.mark.parametrize("change", ["webflux", "modules", "custom"])
def test_unsupported_inputs_block_explicitly(tmp_path, change):
    observed = project(tmp_path)
    file = tmp_path / "src/main/java/example/Config.java"
    file.parent.mkdir(parents=True)
    source = FIXTURE.read_text()
    if change == "custom":
        source = source.replace(
            ".paths(PathSelectors.any())", '.paths(PathSelectors.regex("/private.*"))'
        )
    if change == "webflux":
        observed = project(tmp_path, "org.springdoc", "springdoc-openapi-webflux-ui", "1.8.0")
    if change == "modules":
        observed.snapshot.build_files.append(Path("child/pom.xml"))
    file.write_text(source)
    with pytest.raises(ValueError):
        plan(tmp_path, observed)


def test_applies_documentation_after_boot_without_downgrading_it(tmp_path):
    from refinery_ai.documentation_support import prepare_documentation_edits

    observed = project(tmp_path)
    pom = tmp_path / "pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "</project>",
            """<build><plugins><plugin>
    <groupId>org.openapitools</groupId><artifactId>openapi-generator-maven-plugin</artifactId>
    <version>${generator.version}</version><executions><execution><configuration>
    <generatorName>spring</generatorName><configOptions><useSpringBoot3>false</useSpringBoot3></configOptions>
    </configuration></execution></executions></plugin></plugins></build></project>""",
        )
    )
    step = plan(tmp_path, observed)
    pom.write_text(pom.read_text().replace("2.7.18", "3.5.16"))
    edits = prepare_documentation_edits(tmp_path, step.documentation)
    text = edits[pom]
    import xml.etree.ElementTree as ET

    tree = ET.fromstring(text)
    assert tree.findtext("./parent/version") == "3.5.16"
    assert (
        tree.findtext("./dependencies/dependency/artifactId")
        == "springdoc-openapi-starter-webmvc-ui"
    )
    assert tree.findtext("./dependencies/dependency/version") == "2.8.17"
    assert tree.findtext(".//plugin/version") == "6.6.0"
    assert tree.findtext(".//configOptions/useSpringBoot3") == "true"
    assert "springfox" not in text
    for path, value in edits.items():
        path.write_text(value)
    assert prepare_documentation_edits(tmp_path, step.documentation) == {}


def test_source_drift_is_rejected_before_any_changes(tmp_path):
    from refinery_ai.documentation_support import prepare_documentation_edits

    observed = project(tmp_path)
    source = tmp_path / "src/main/java/example/Config.java"
    source.parent.mkdir(parents=True)
    source.write_text(FIXTURE.read_text())
    step = plan(tmp_path, observed)
    source.write_text(source.read_text().replace("REST Petclinic", "Changed Petclinic"))
    before = (tmp_path / "pom.xml").read_text()
    with pytest.raises(ValueError, match="changed"):
        prepare_documentation_edits(tmp_path, step.documentation)
    assert (tmp_path / "pom.xml").read_text() == before


def test_resolver_keeps_boot_and_documentation_in_one_step(tmp_path, monkeypatch):
    from test_java_prerequisites import Planner, catalog

    from refinery_ai.modernization.resolver import resolve_intent
    from refinery_ai.modernization.versions import VersionCandidate

    observed = project(tmp_path)
    monkeypatch.setattr(
        VersionCandidateProvider,
        "candidates",
        lambda self, g, a: [
            VersionCandidate(
                version="2.8.17", source="https://example.org", retrieved_at="2026-11-21"
            )
        ],
    )
    result = resolve_intent(
        tmp_path, 21, "full", Settings(), planner=Planner(), evidence=observed, catalog=catalog()
    )
    assert not result.blocked_reasons
    boot = next(o for o in result.objectives if o.id == "spring-boot")
    assert len(boot.transformations) == 1
    assert boot.transformations[0].documentation["target_boot"] == "3.5.16"


def test_adapter_applies_docs_only_after_successful_rewrite(tmp_path, monkeypatch):
    from refinery_ai.models import VerificationResult
    from refinery_ai.openrewrite import OpenRewriteAdapter

    observed = project(tmp_path)
    step = plan(tmp_path, observed)
    pom = tmp_path / "pom.xml"

    def rewrite(*args, **kwargs):
        assert "springfox-boot-starter" in pom.read_text()
        pom.write_text(pom.read_text().replace("2.7.18", "3.5.16"))
        return VerificationResult(command=["rewrite"], exit_code=0, duration_seconds=0)

    monkeypatch.setattr("refinery_ai.openrewrite.verify", rewrite)
    result = OpenRewriteAdapter(frozenset({step.recipe})).run(
        observed.snapshot,
        step.recipe,
        apply=True,
        options=step.options,
        documentation=step.documentation,
    )
    assert result.green
    assert "springdoc-openapi-starter-webmvc-ui" in pom.read_text()
    assert "3.5.16" in pom.read_text()


def test_saved_documentation_requires_matching_receipt_and_batch(tmp_path):
    from test_modernization_models import intent
    from test_modernization_progress import evidence

    from refinery_ai.models import RecipePlan
    from refinery_ai.modernization.batching import plan_batch
    from refinery_ai.modernization.progress import (
        ModernizationProgress,
        ObjectiveProgress,
        check_objectives,
    )
    from refinery_ai.modernization.transformations import execution_identity
    from refinery_ai.modernization.validation import validate_batch

    p = intent(tmp_path)
    p.objectives[0].transformations[0].documentation = {"version": "2.8.17"}
    assert check_objectives(p, evidence(tmp_path), [])[0].status == "pending"
    progress = ModernizationProgress(
        plan_id=p.plan_id,
        plan_digest="d",
        expected_revision="a",
        build_fingerprint="b",
        source_fingerprint="s",
        settings_digest="s",
        objectives=[ObjectiveProgress(objective_id="java")],
    )
    step = plan_batch(p, progress, evidence(tmp_path), Settings()).plan.recommendations[0]
    assert step.documentation == {"version": "2.8.17"}
    original = execution_identity(step)
    step.documentation = {"version": "2.8.18"}
    assert execution_identity(step) != original
    with pytest.raises(ValueError):
        validate_batch(RecipePlan(recommendations=[step]), p)


def test_boot3_required_mode_repair_does_not_downgrade_to_springdoc1(tmp_path):
    from refinery_ai.migrations.deterministic_repair import (
        configure_openapi_generator_for_springdoc,
    )
    from refinery_ai.models import VerificationResult

    project(tmp_path, "org.springdoc", "springdoc-openapi-ui", "1.5.13")
    p = tmp_path / "pom.xml"
    p.write_text(
        p.read_text()
        .replace("2.7.18", "3.5.16")
        .replace(
            "</project>",
            "<build><plugins><plugin><artifactId>openapi-generator-maven-plugin</artifactId></plugin></plugins></build></project>",
        )
    )
    before = p.read_text()
    failure = VerificationResult(
        command=["mvn"],
        exit_code=1,
        duration_seconds=0,
        stdout=(
            "symbol:   method requiredMode()\n"
            "location: @interface io.swagger.v3.oas.annotations.media.Schema"
        ),
    )
    assert not configure_openapi_generator_for_springdoc(tmp_path, failure)
    assert p.read_text() == before


@pytest.mark.parametrize("change", ["metadata", "workaround", "security", "extra_bean"])
def test_source_conversion_preserves_or_blocks_customizations(change):
    from refinery_ai.documentation_support import convert_source

    source = FIXTURE.read_text()
    if change == "metadata":
        source = source.replace('"1.0",', "readVersion(),")
    if change == "workaround":
        source = source.replace("mappings.removeIf", "audit(); mappings.removeIf")
    if change == "security":
        source = source.replace(".build()", ".build().securityContexts(customSecurity())")
    if change == "extra_bean":
        source = source.replace(
            "   @Bean\n   public Docket",
            '   @Bean\n   public String unrelatedBean() { return "keep me"; }\n'
            "\n   @Bean\n   public Docket",
        )
        assert 'public String unrelatedBean() { return "keep me"; }' in convert_source(source)
    else:
        with pytest.raises(ValueError):
            convert_source(source)


def test_incompatible_springdoc2_is_not_silently_skipped(tmp_path):
    with pytest.raises(ValueError, match="Springdoc 2"):
        plan(
            tmp_path,
            project(tmp_path, "org.springdoc", "springdoc-openapi-starter-webmvc-ui", "2.1.0"),
        )


def test_documentation_preflight_rejects_custom_plugin_and_explicit_swagger(tmp_path):
    observed = project(tmp_path)
    pom = tmp_path / "pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "</dependencies>",
            "<dependency><groupId>io.swagger.core.v3</groupId><artifactId>swagger-annotations</artifactId><version>2.1.2</version></dependency></dependencies>",
        )
    )
    with pytest.raises(ValueError, match="Explicit Swagger"):
        plan(tmp_path, observed)


def test_workaround_with_extra_annotation_is_not_deleted():
    from refinery_ai.documentation_support import convert_source

    source = FIXTURE.read_text().replace(
        "@Bean\n    public static", '@Profile("custom")\n    @Bean\n    public static'
    )
    with pytest.raises(ValueError, match="annotations"):
        convert_source(source)


@pytest.mark.parametrize("apply,exit_code", [(False, 0), (True, 1)])
def test_adapter_leaves_documentation_untouched_on_preview_or_failure(
    tmp_path, monkeypatch, apply, exit_code
):
    from refinery_ai.models import VerificationResult
    from refinery_ai.openrewrite import OpenRewriteAdapter

    observed = project(tmp_path)
    step = plan(tmp_path, observed)
    before = (tmp_path / "pom.xml").read_text()
    monkeypatch.setattr(
        "refinery_ai.openrewrite.verify",
        lambda *a, **kw: VerificationResult(
            command=["rewrite"], exit_code=exit_code, duration_seconds=0
        ),
    )
    result = OpenRewriteAdapter(frozenset({step.recipe})).run(
        observed.snapshot,
        step.recipe,
        apply=apply,
        options=step.options,
        documentation=step.documentation,
    )
    assert result.exit_code == exit_code
    assert (tmp_path / "pom.xml").read_text() == before


def test_saved_plan_roundtrip_freezes_documentation_and_old_shape(tmp_path):
    from test_modernization_models import intent

    from refinery_ai.models import RecipeRecommendation
    from refinery_ai.modernization.models import TransformationSpec
    from refinery_ai.modernization.store import IntentPlanStore, intent_digest

    p = intent(tmp_path)
    observed = project(tmp_path)
    p.objectives[0].transformations = [plan(tmp_path, observed)]
    store = IntentPlanStore(tmp_path, Path(".refinery"))
    store.save(p)
    loaded = store.load(p.plan_id)
    assert (
        loaded.objectives[0].transformations[0].documentation
        == p.objectives[0].transformations[0].documentation
    )
    assert intent_digest(loaded) == intent_digest(p)
    assert (
        "documentation"
        not in TransformationSpec(recipe="test.Recipe", artifact="g:a:1").model_dump()
    )
    step = RecipeRecommendation(
        recipe="test.Recipe",
        reason="test",
        evidence=["test"],
        expected_benefit="test",
        priority="high",
        confidence=1,
    )
    assert "documentation" not in step.model_dump()


def test_documentation_scope_rejects_wrong_mode_or_target(tmp_path):
    from test_java_prerequisites import catalog

    from refinery_ai.modernization.validation import validate_transformation_scope

    step = plan(tmp_path, project(tmp_path))
    inspected = catalog()
    inspected.get(step.recipe)
    validate_transformation_scope(step, "full", inspected)
    with pytest.raises(ValueError):
        validate_transformation_scope(step, "minimal", inspected)
    step.options["newVersion"] = "3.5.15"
    with pytest.raises(ValueError):
        validate_transformation_scope(step, "full", inspected)


def test_boot3_unknown_swagger_stack_reports_actionable_failure(tmp_path):
    from refinery_ai.migrations.deterministic_repair import DeterministicMigrationRepairer
    from refinery_ai.models import RecipeRecommendation, VerificationResult

    project(tmp_path, "org.springdoc", "springdoc-openapi-ui", "1.5.13")
    p = tmp_path / "pom.xml"
    p.write_text(p.read_text().replace("2.7.18", "3.5.16"))
    failure = VerificationResult(
        command=["mvn"],
        exit_code=1,
        duration_seconds=0,
        stdout=(
            "symbol:   method requiredMode()\n"
            "location: @interface io.swagger.v3.oas.annotations.media.Schema"
        ),
    )
    step = RecipeRecommendation(
        recipe="refinery.UpgradeSpringBoot",
        options={
            "groupId": "org.springframework.boot",
            "artifactId": "spring-boot-starter-parent",
            "newVersion": "3.5.16",
            "migrateJakarta": True,
        },
        reason="test",
        evidence=["test"],
        expected_benefit="test",
        priority="high",
        confidence=1,
    )
    result = DeterministicMigrationRepairer().repair(tmp_path, step, failure)
    assert not result.green
    assert "Springdoc 2" in result.stderr


def test_wrapper_repair_preserves_legacy_request_mapping_slash(tmp_path):
    from refinery_ai.migrations.deterministic_repair import configure_boot3_test_compatibility
    from refinery_ai.models import VerificationResult

    source = tmp_path / "src/main/java/example/OwnerController.java"
    source.parent.mkdir(parents=True)
    source.write_text(
        '@RequestMapping(value = "", method = RequestMethod.GET, '
        'produces = "application/json")\npublic Object list() { return null; }'
    )
    failure = VerificationResult(
        command=["mvn"],
        exit_code=1,
        duration_seconds=0,
        stdout="Status expected:<200> but was:<400>",
    )
    assert configure_boot3_test_compatibility(tmp_path, failure)
    assert '@RequestMapping(value = {"", "/"}, method = RequestMethod.GET' in source.read_text()


@pytest.mark.parametrize(
    "extra",
    [
        "<dependency><groupId>io.springfox</groupId><artifactId>springfox-bean-validators</artifactId><version>3.0.0</version></dependency>",
        "<dependency><groupId>org.springdoc</groupId><artifactId>springdoc-openapi-starter-webmvc-ui</artifactId><version>2.8.17</version></dependency>",
    ],
)
def test_rejects_mixed_or_custom_springfox_stack(tmp_path, extra):
    observed = project(tmp_path)
    p = tmp_path / "pom.xml"
    p.write_text(p.read_text().replace("</dependencies>", extra + "</dependencies>"))
    with pytest.raises(ValueError):
        plan(tmp_path, observed)


@pytest.mark.parametrize(
    "custom",
    [
        "<scope>test</scope>",
        "<classifier>custom</classifier>",
        "<type>pom</type>",
        "<optional>true</optional>",
    ],
)
def test_rejects_nonruntime_documentation_dependency(tmp_path, custom):
    observed = project(tmp_path)
    p = tmp_path / "pom.xml"
    p.write_text(p.read_text().replace("</dependency>", custom + "</dependency>"))
    with pytest.raises(ValueError):
        plan(tmp_path, observed)


@pytest.mark.parametrize(
    "location,config",
    [
        (
            "pluginManagement",
            "<configuration><generatorName>spring</generatorName></configuration>",
        ),
        ("plugins", "<configuration/>"),
        ("plugins", "<configuration><generatorName>java</generatorName></configuration>"),
    ],
)
def test_generator_requires_direct_resolved_spring_ownership(tmp_path, location, config):
    observed = project(tmp_path)
    p = tmp_path / "pom.xml"
    plugin = (
        "<plugin><groupId>org.openapitools</groupId><artifactId>openapi-generator-maven-plugin</artifactId><version>5.2.1</version>"
        + config
        + "</plugin>"
    )
    build = (
        "<build>"
        + (
            "<pluginManagement><plugins>" + plugin + "</plugins></pluginManagement>"
            if location == "pluginManagement"
            else "<plugins>" + plugin + "</plugins>"
        )
        + "</build>"
    )
    p.write_text(p.read_text().replace("</project>", build + "</project>"))
    with pytest.raises(ValueError):
        plan(tmp_path, observed)


def test_springdoc_conversion_preserves_literals_and_rejects_unknown_apis():
    from refinery_ai.documentation_support import convert_source

    text = (
        "import org.springdoc.core.GroupedOpenApi;\n"
        'class Config { String text="org.springdoc.core.GroupedOpenApi"; }'
    )
    result = convert_source(text)
    assert "import org.springdoc.core.models.GroupedOpenApi;" in result
    assert '"org.springdoc.core.GroupedOpenApi"' in result
    with pytest.raises(ValueError):
        convert_source("import org.springdoc.core.customizers.CustomUnknown; class Config {}")


def test_unplanned_springdoc_source_is_rejected_on_replay(tmp_path):
    from refinery_ai.documentation_support import prepare_documentation_edits

    observed = project(tmp_path, "org.springdoc", "springdoc-openapi-ui", "1.8.0")
    step = plan(tmp_path, observed)
    file = tmp_path / "src/main/java/example/NewConfig.java"
    file.parent.mkdir(parents=True)
    file.write_text("import org.springdoc.core.GroupedOpenApi; class NewConfig {}")
    with pytest.raises(ValueError):
        prepare_documentation_edits(tmp_path, step.documentation)


def test_compatible_springdoc_property_is_not_blocked(tmp_path):
    project(
        tmp_path, "org.springdoc", "springdoc-openapi-starter-webmvc-ui", "${springdoc.version}"
    )
    p = tmp_path / "pom.xml"
    p.write_text(
        p.read_text().replace(
            "<java.version>", "<springdoc.version>2.8.17</springdoc.version><java.version>"
        )
    )
    observed = collect_evidence(tmp_path, mode_policy("minimal"), Settings())
    assert plan(tmp_path, observed) is None


def test_request_mapping_class_annotation_is_not_changed(tmp_path):
    from refinery_ai.migrations.deterministic_repair import configure_boot3_test_compatibility
    from refinery_ai.models import VerificationResult

    source = tmp_path / "src/main/java/example/Controller.java"
    source.parent.mkdir(parents=True)
    text = '@RequestMapping(value = "")\npublic class Controller {}'
    source.write_text(text)
    failure = VerificationResult(
        command=["mvn"],
        exit_code=1,
        duration_seconds=0,
        stdout="Status expected:<200> but was:<400>",
    )
    assert not configure_boot3_test_compatibility(tmp_path, failure)
    assert source.read_text() == text


def test_saved_stack_and_version_provenance_must_match(tmp_path):
    from refinery_ai.documentation_support import DocumentationPlan, prepare_documentation_edits

    step = plan(tmp_path, project(tmp_path))
    payload = step.documentation
    payload["provenance"]["version"] = "2.8.9"
    with pytest.raises(ValueError):
        DocumentationPlan.model_validate(payload)
    payload["provenance"]["version"] = payload["springdoc_version"]
    payload["stack"] = "springdoc1"
    with pytest.raises(ValueError):
        prepare_documentation_edits(tmp_path, payload)


def test_compatible_managed_springdoc_and_inherited_spring_generator(tmp_path):
    from refinery_ai.documentation_support import prepare_documentation_edits

    project(tmp_path, "org.springdoc", "springdoc-openapi-starter-webmvc-ui", "2.8.17")
    pom = tmp_path / "pom.xml"
    pom.write_text(
        pom.read_text()
        .replace("<version>2.8.17</version>", "")
        .replace(
            "</project>",
            "<dependencyManagement><dependencies><dependency><groupId>org.springdoc</groupId><artifactId>springdoc-openapi-starter-webmvc-ui</artifactId><version>2.8.17</version></dependency></dependencies></dependencyManagement></project>",
        )
    )
    observed = collect_evidence(tmp_path, mode_policy("minimal"), Settings())
    assert plan(tmp_path, observed) is None
    observed = project(tmp_path)
    pom.write_text(
        pom.read_text()
        .replace("</properties>", "<generator>spring</generator></properties>")
        .replace(
            "</project>",
            "<build><plugins><plugin><groupId>org.openapitools</groupId><artifactId>openapi-generator-maven-plugin</artifactId><version>5.2.1</version><configuration><generatorName>${generator}</generatorName></configuration><executions><execution><id>api</id><configuration><inputSpec>api.yaml</inputSpec></configuration></execution></executions></plugin></plugins></build></project>",
        )
    )
    step = plan(tmp_path, observed)
    edits = prepare_documentation_edits(tmp_path, step.documentation)
    assert "<version>6.6.0</version>" in edits[pom]
    assert edits[pom].count("<useSpringBoot3>true</useSpringBoot3>") == 2


def test_documentation_pom_preserves_property_comments(tmp_path):
    from refinery_ai.documentation_support import prepare_documentation_edits

    observed = project(tmp_path)
    pom = tmp_path / "pom.xml"
    pom.write_text(pom.read_text().replace("<properties>", "<properties><!-- Java target -->"))
    step = plan(tmp_path, observed)
    assert "<!-- Java target -->" in prepare_documentation_edits(tmp_path, step.documentation)[pom]
