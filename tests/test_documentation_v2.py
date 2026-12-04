from pathlib import Path

import pytest
from pydantic import ValidationError
from test_modernization_documentation import FIXTURE, plan, project

from refinery_ai.documentation_support import (
    DocumentationPlan,
    SourceEdit,
    convert_source,
    prepare_documentation_edits,
)

CONTROLLER = """package example;
import io.swagger.annotations.ApiOperation;
import javax.validation.Valid;
public class Controller {
    @ApiOperation(value = "hello", notes = "javax.validation.Valid stays literal")
    public void hello(@Valid Object value) {}
}
"""


def source(root: Path, content: str) -> Path:
    path = root / "src/main/java/example/Config.java"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return path


def test_new_plans_version_conversion_without_changing_historical_edits(tmp_path):
    observed = project(tmp_path)
    source(tmp_path, FIXTURE.read_text())
    saved = plan(tmp_path, observed).documentation
    assert saved["schema_version"] == 2
    assert saved["sources"][0]["converter_version"] == 2
    legacy = SourceEdit(
        path="src/main/java/example/Config.java",
        before=FIXTURE.read_text(),
        after=convert_source(FIXTURE.read_text()),
    )
    assert legacy.converter_version == 1
    assert convert_source(legacy.before) == legacy.after
    assert "getApiInfo()" in saved["sources"][0]["after"]


def test_version_two_converts_annotations_but_unversioned_payload_rejects_them(tmp_path):
    observed = project(tmp_path)
    source(tmp_path, CONTROLLER)
    payload = plan(tmp_path, observed).documentation
    edit = payload["sources"][0]
    assert "@Operation" in edit["after"]
    with pytest.raises(ValueError):
        convert_source(CONTROLLER)
    historical = {k: v for k, v in edit.items() if k != "converter_version"}
    with pytest.raises(ValidationError):
        SourceEdit.model_validate(historical)
    payload["schema_version"] = 1
    with pytest.raises(ValidationError):
        DocumentationPlan.model_validate(payload)


def test_compose_jakarta_and_swagger_changes_without_accepting_unrelated_drift(tmp_path):
    observed = project(tmp_path)
    path = source(tmp_path, CONTROLLER)
    payload = plan(tmp_path, observed).documentation
    rewritten = CONTROLLER.replace("import javax.validation", "import jakarta.validation")
    path.write_text(rewritten)
    with pytest.raises(ValueError, match="changed"):
        prepare_documentation_edits(tmp_path, payload)
    edits = prepare_documentation_edits(tmp_path, payload, after_rewrite=True, migrate_jakarta=True)
    assert "import jakarta.validation.Valid" in edits[path]
    assert "@Operation" in edits[path]
    assert "javax.validation.Valid stays literal" in edits[path]
    path.write_text(rewritten.replace("void hello", "void other"))
    with pytest.raises(ValueError, match="changed"):
        prepare_documentation_edits(tmp_path, payload, after_rewrite=True, migrate_jakarta=True)


def test_post_rewrite_reordering_is_allowed_but_string_drift_is_not(tmp_path):
    observed = project(tmp_path)
    path = source(tmp_path, CONTROLLER)
    payload = plan(tmp_path, observed).documentation
    rewritten = CONTROLLER.replace(
        "import io.swagger.annotations.ApiOperation;\nimport javax.validation.Valid;",
        "import jakarta.validation.Valid;\nimport io.swagger.annotations.ApiOperation;",
    )
    path.write_text(rewritten)
    assert path in prepare_documentation_edits(
        tmp_path, payload, after_rewrite=True, migrate_jakarta=True
    )
    path.write_text(rewritten.replace("javax.validation.Valid stays literal", "changed literal"))
    with pytest.raises(ValueError, match="changed"):
        prepare_documentation_edits(tmp_path, payload, after_rewrite=True, migrate_jakarta=True)


def test_split_springfox_dependencies_are_replaced_together(tmp_path):
    observed = project(tmp_path, "io.springfox", "springfox-swagger2", "2.7.0")
    pom = tmp_path / "pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "</dependencies>",
            """<dependency>
      <groupId>io.springfox</groupId><artifactId>springfox-swagger-ui</artifactId>
      <version>2.7.0</version></dependency></dependencies>""",
        )
    )
    from refinery_ai.models import Dependency

    observed.snapshot.dependencies.append(
        Dependency(group="io.springfox", artifact="springfox-swagger-ui", version="2.7.0")
    )
    payload = plan(tmp_path, observed).documentation
    changes = prepare_documentation_edits(tmp_path, payload)
    assert "springfox" not in changes[pom]
    assert changes[pom].count("springdoc-openapi-starter-webmvc-ui") == 1


@pytest.mark.parametrize("other", ["2.8.0", "${missing.version}"])
def test_split_springfox_dependency_conflicts_remain_blocked(tmp_path, other):
    observed = project(tmp_path, "io.springfox", "springfox-swagger2", "2.7.0")
    pom = tmp_path / "pom.xml"
    pom.write_text(
        pom.read_text().replace(
            "</dependencies>",
            f"""<dependency>
      <groupId>io.springfox</groupId><artifactId>springfox-swagger-ui</artifactId>
      <version>{other}</version></dependency></dependencies>""",
        )
    )
    with pytest.raises(ValueError):
        plan(tmp_path, observed)


@pytest.mark.parametrize(
    "fixture", ["FlightBookingSwaggerConfig.java", "NewbeeSwagger3Config.java"]
)
def test_real_configuration_payload_round_trips_and_applies_idempotently(tmp_path, fixture):
    observed = project(tmp_path)
    original = (FIXTURE.parent / fixture).read_text()
    path = source(tmp_path, original)
    payload = plan(tmp_path, observed).documentation
    assert payload["schema_version"] == 2
    assert DocumentationPlan.model_validate(payload).sources[0].before == original
    changes = prepare_documentation_edits(tmp_path, payload)
    assert "refineryDocumentationSelection" in changes[path]
    for file, value in changes.items():
        file.write_text(value)
    assert prepare_documentation_edits(tmp_path, payload) == {}


def test_historical_unplanned_annotation_scan_keeps_original_rule(tmp_path):
    observed = project(tmp_path)
    payload = plan(tmp_path, observed).documentation
    payload["schema_version"] = 1
    source(tmp_path, CONTROLLER)
    with pytest.raises(ValueError, match="legacy Swagger"):
        prepare_documentation_edits(tmp_path, payload)


def test_nonrecursive_jakarta_subpackages_are_not_rebased():
    from refinery_ai.documentation_composition import matches_rewritten_source

    before = "import javax.annotation.processing.Processor; class C {}"
    assert not matches_rewritten_source(
        before, before.replace("javax", "jakarta"), migrate_jakarta=True
    )


@pytest.mark.parametrize(
    "before,after",
    [
        ("return x + ++n;", "return x++ + n;"),
        ("return x - --n;", "return x-- - n;"),
        ("import com.example.javax.validation.Dto;", "import com.example.jakarta.validation.Dto;"),
        ("// original comment\nclass C {}", "// modified comment\nclass C {}"),
    ],
)
def test_rewrite_composition_rejects_behavior_namespace_and_comment_drift(before, after):
    from refinery_ai.documentation_composition import matches_rewritten_source

    assert not matches_rewritten_source(before, after, migrate_jakarta=True)


@pytest.mark.parametrize(
    "fixture", ["ApplicationSwaggerConfig.java", "FlightBookingSwaggerConfig.java"]
)
def test_version_two_preserves_java_text_blocks(fixture):
    original = (FIXTURE.parent / fixture).read_text()
    block = '''
    public String example() { return """
import springfox.sample.Example;
" quoted @EnableSwagger2 org.springdoc.core.GroupedOpenApi
"""; }
'''
    original = original[: original.rindex("}")] + block + original[original.rindex("}") :]
    assert block in convert_source(original, version=2)


def test_multiple_dockets_across_project_are_rejected(tmp_path):
    observed = project(tmp_path)
    source(tmp_path, (FIXTURE.parent / "FlightBookingSwaggerConfig.java").read_text())
    other = tmp_path / "src/main/java/example/Other.java"
    other.write_text((FIXTURE.parent / "NewbeeSwagger3Config.java").read_text())
    with pytest.raises(ValueError, match=r"single.*Docket"):
        plan(tmp_path, observed)


@pytest.mark.parametrize(
    "declaration",
    [
        '@Bean public String refineryDocumentationSelection() { return "test"; }',
        '@Bean("refineryDocumentationSelection") public String somethingElse() { return "test"; }',
    ],
)
def test_generated_documentation_bean_collisions_are_checked_across_project(tmp_path, declaration):
    observed = project(tmp_path)
    source(tmp_path, (FIXTURE.parent / "FlightBookingSwaggerConfig.java").read_text())
    other = tmp_path / "src/main/java/example/Other.java"
    other.write_text("class Other { " + declaration + " }")
    with pytest.raises(ValueError, match="collision"):
        plan(tmp_path, observed)
