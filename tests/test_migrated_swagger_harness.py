"""The real-project verifier must preserve source provenance and original suites."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "evals/verify_migrated_swagger.py"


def harness():
    spec = importlib.util.spec_from_file_location("verify_migrated_swagger", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_preparation_preserves_exact_application_and_existing_tests(tmp_path: Path) -> None:
    repository = tmp_path / "source"
    files = {
        "pom.xml": "<project/>",
        "src/main/java/ActualController.java": "class ActualController {}",
        "src/main/resources/application.properties": "server.port=8081\n",
        "src/test/java/ExistingTest.java": "class ExistingTest {}",
        "target/stale.class": "stale generated file",
        ".refinery/old-report.json": "old report",
    }
    for relative, content in files.items():
        path = repository / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    output = tmp_path / "verification"

    metadata = harness().prepare_project(repository, output)

    copied = output / "repository"
    for relative, content in files.items():
        assert (repository / relative).read_text() == content
        if relative.startswith(("pom.xml", "src/")):
            assert (copied / relative).read_text() == content
    assert not (copied / "target").exists()
    assert not (copied / ".refinery").exists()
    assert (copied / "src/test/java/refinery/verification/RealDocumentationTest.java").is_file()
    assert not (repository / "src/test/java/refinery").exists()
    assert metadata["source_files"]["pom.xml"] == (
        "618a333ca21cdc97fc758355c6127cb83ae2a1b0c892a8b7a1b726b02d378a54"
    )
    assert "src/test/java/ExistingTest.java" in metadata["source_files"]


def test_preparation_refuses_outputs_inside_source_checkout(tmp_path: Path) -> None:
    repository = tmp_path / "source"
    repository.mkdir()
    (repository / "pom.xml").write_text("<project/>")

    with pytest.raises(ValueError, match="outside"):
        harness().prepare_project(repository, repository / "verification")

    assert not (repository / "verification").exists()


def test_preparation_refuses_to_replace_prior_evidence(tmp_path: Path) -> None:
    repository = tmp_path / "source"
    repository.mkdir()
    (repository / "pom.xml").write_text("<project/>")
    output = tmp_path / "verification"
    output.mkdir()
    report = output / "report.json"
    report.write_text("prior evidence")

    with pytest.raises(FileExistsError):
        harness().prepare_project(repository, output)

    assert report.read_text() == "prior evidence"


EXPECTED_TESTS = {
    "preservesOriginalMetadata",
    "documentsEveryActualRouteAndExcludesOutsidePackage",
    "preservesRealAnnotationsAndResponseSchemas",
    "preservesGlobalTokenAndIgnoredAuthenticationArguments",
    "generatesDocumentationWithoutExecutingBusinessCollaborators",
}
SUITE = "refinery.verification.RealDocumentationTest"


def evidence(tmp_path: Path, project: str = "flight") -> Path:
    import json
    import xml.etree.ElementTree as ET

    baseline = json.loads(
        (
            SCRIPT.parent.parent
            / "tests/fixtures/documentation/runtime-real/baselines"
            / f"{project}.json"
        ).read_text()
    )
    output = tmp_path / "evidence"
    reports = output / "repository/target/surefire-reports"
    reports.mkdir(parents=True)
    suite = ET.Element("testsuite", name=SUITE, tests="5", failures="0", errors="0", skipped="0")
    for name in sorted(EXPECTED_TESTS):
        ET.SubElement(suite, "testcase", name=name, classname=SUITE)
    ET.ElementTree(suite).write(reports / f"TEST-{SUITE}.xml")
    paths = {}
    registered = []
    for operation in baseline["operations"]:
        method, path = operation["route"].split(" ", 1)
        paths.setdefault(path, {})[method.lower()] = {"responses": {"200": {"description": "ok"}}}
        registered.append(
            {
                "paths": [path],
                "httpMethods": [method],
                "controller": operation["controller"],
                "method": "handler",
            }
        )
    artifacts = {
        "api-docs.json": {"openapi": "3.0.1", "paths": paths},
        "runtime.json": {
            "javaVersion": "21",
            "javaHome": "/jdk21",
            "springBootVersion": "3.5.16",
            "springdocVersion": "2.8.9",
        },
        "controllers.json": baseline["controllers"],
        "registered-routes.json": registered,
        "documented-routes.json": baseline["routes"],
        "mocked-collaborators.json": {"example.Service": ["service"]},
    }
    for filename, content in artifacts.items():
        (output / filename).write_text(json.dumps(content))
    return output


def test_evidence_gate_accepts_exact_documentation_suite_and_complete_artifacts(
    tmp_path: Path,
) -> None:
    result = harness().validate_evidence(evidence(tmp_path), "flight")
    assert result["tests"] == 5
    assert result["documented_operation_count"] == 8


def test_evidence_gate_rejects_five_unrelated_passing_tests(tmp_path: Path) -> None:
    import xml.etree.ElementTree as ET

    output = evidence(tmp_path)
    report = output / f"repository/target/surefire-reports/TEST-{SUITE}.xml"
    suite = ET.parse(report)
    suite.getroot().set("name", "example.UnrelatedTest")
    for case in suite.getroot().findall("testcase"):
        case.set("classname", "example.UnrelatedTest")
    suite.write(report)
    with pytest.raises(ValueError, match="suite"):
        harness().validate_evidence(output, "flight")


def test_evidence_gate_rejects_wrong_test_names_even_with_correct_totals(tmp_path: Path) -> None:
    import xml.etree.ElementTree as ET

    output = evidence(tmp_path)
    report = output / f"repository/target/surefire-reports/TEST-{SUITE}.xml"
    suite = ET.parse(report)
    suite.getroot().find("testcase").set("name", "unrelatedPassingTest")
    suite.write(report)
    with pytest.raises(ValueError, match="test names"):
        harness().validate_evidence(output, "flight")


@pytest.mark.parametrize(
    "filename",
    [
        "api-docs.json",
        "runtime.json",
        "controllers.json",
        "registered-routes.json",
        "documented-routes.json",
        "mocked-collaborators.json",
    ],
)
def test_evidence_gate_rejects_each_missing_runtime_artifact(tmp_path: Path, filename: str) -> None:
    output = evidence(tmp_path)
    (output / filename).unlink()
    with pytest.raises(ValueError, match="artifact"):
        harness().validate_evidence(output, "flight")


def test_evidence_gate_rejects_invalid_json(tmp_path: Path) -> None:
    output = evidence(tmp_path)
    (output / "api-docs.json").write_text("not JSON")
    with pytest.raises(ValueError, match="artifact"):
        harness().validate_evidence(output, "flight")


def test_evidence_gate_rejects_wrong_actual_jvm(tmp_path: Path) -> None:
    import json

    output = evidence(tmp_path)
    runtime = json.loads((output / "runtime.json").read_text())
    runtime["javaVersion"] = "17.0.9"
    (output / "runtime.json").write_text(json.dumps(runtime))
    with pytest.raises(ValueError, match="Java 21"):
        harness().validate_evidence(output, "flight")


def test_original_newbee_inventory_detects_route_deleted_from_both_live_and_docs(
    tmp_path: Path,
) -> None:
    import json

    output = evidence(tmp_path, "newbee")
    omitted = "GET /api/v1/categories"
    routes = json.loads((output / "documented-routes.json").read_text())
    routes.remove(omitted)
    (output / "documented-routes.json").write_text(json.dumps(routes))
    registered = json.loads((output / "registered-routes.json").read_text())
    registered = [entry for entry in registered if entry["paths"] != ["/api/v1/categories"]]
    (output / "registered-routes.json").write_text(json.dumps(registered))
    docs = json.loads((output / "api-docs.json").read_text())
    del docs["paths"]["/api/v1/categories"]
    (output / "api-docs.json").write_text(json.dumps(docs))
    with pytest.raises(ValueError, match=r"original.*route"):
        harness().validate_evidence(output, "newbee")
