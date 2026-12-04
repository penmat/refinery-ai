"""The evaluator must test dirty candidate bytes and reject suppressed test suites."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

HARNESS = Path(__file__).parents[1] / "evals/verify_baseline_runtime.py"


def harness():
    assert HARNESS.exists(), "Independent baseline runtime harness is not implemented"
    spec = importlib.util.spec_from_file_location("baseline_runtime", HARNESS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def test_snapshot_verifies_dirty_untracked_and_ignored_source_not_git_head(tmp_path):
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    git(candidate, "init", "-q")
    (candidate / "pom.xml").write_text("old")
    (candidate / ".gitignore").write_text("ignored.java\ntarget/\n")
    git(candidate, "add", ".")
    git(
        candidate,
        "-c",
        "user.name=Eval",
        "-c",
        "user.email=eval@example.invalid",
        "commit",
        "-qm",
        "baseline",
    )
    (candidate / "pom.xml").write_text("dirty bytes")
    (candidate / "new.java").write_text("new source")
    (candidate / "ignored.java").write_text("ignored source")
    (candidate / "target").mkdir()
    (candidate / "target/stale.xml").write_text("stale evidence")
    before = git(candidate, "status", "--porcelain", "--untracked-files=all")
    snapshot = tmp_path / "snapshot"
    harness().snapshot_repository(candidate, snapshot, git_snapshot=True)
    assert git(snapshot, "show", "HEAD:pom.xml") == "dirty bytes"
    assert git(snapshot, "show", "HEAD:new.java") == "new source"
    assert git(snapshot, "show", "HEAD:ignored.java") == "ignored source"
    assert not (snapshot / "target").exists()
    assert git(candidate, "show", "HEAD:pom.xml") == "old"
    assert git(candidate, "status", "--porcelain", "--untracked-files=all") == before


def test_snapshot_rejects_symlink_and_nested_output(tmp_path):
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    with pytest.raises(ValueError, match="outside"):
        harness().snapshot_repository(candidate, candidate / "output")
    (candidate / "escape").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(ValueError, match="symlink"):
        harness().snapshot_repository(candidate, tmp_path / "snapshot")


def write_suite(repository, cases, **counts):
    from xml.etree.ElementTree import Element, ElementTree, SubElement

    root = Element(
        "testsuite",
        name="example.Check",
        tests=str(len(cases)),
        errors="0",
        failures="0",
        skipped="0",
    )
    root.attrib.update({k: str(v) for k, v in counts.items()})
    for name, outcome in cases:
        case = SubElement(root, "testcase", classname="example.Check", name=name)
        if outcome:
            SubElement(case, outcome)
    destination = repository / "target/surefire-reports/TEST-example.Check.xml"
    destination.parent.mkdir(parents=True, exist_ok=True)
    ElementTree(root).write(destination)


@pytest.mark.parametrize(
    "cases,counts",
    [
        ([], {}),
        ([("required", "skipped")], {}),
        ([("required", None)], {"skipped": 1}),
        ([("replacement", None)], {}),
        ([("required", None), ("required", None)], {}),
        ([("required", "failure")], {}),
    ],
)
def test_zero_exit_cannot_mask_missing_skipped_replaced_or_duplicate_tests(tmp_path, cases, counts):
    write_suite(tmp_path, cases, **counts)
    with pytest.raises(ValueError):
        harness().validate_surefire(tmp_path, [["example.Check", "required"]])


def test_exact_expected_testcases_execute(tmp_path):
    write_suite(tmp_path, [("required", None)])
    assert harness().validate_surefire(tmp_path, [["example.Check", "required"]])["tests"] == 1


def test_absent_original_tests_are_not_a_passing_suite(tmp_path):
    with pytest.raises(ValueError, match="No expected tests"):
        harness().validate_surefire(tmp_path, [])


def test_execution_uses_snapshot_and_refuses_source_mutation_even_on_zero_exit(tmp_path):
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    (candidate / "pom.xml").write_text("dirty candidate")
    definition = tmp_path / "definition.json"
    definition.write_text(
        json.dumps(
            {
                "commands": [
                    [
                        sys.executable,
                        "-c",
                        "from pathlib import Path; Path('pom.xml').write_text('weakened')",
                    ]
                ],
                "scope": "controlled test",
                "validators": [],
            }
        )
    )
    result = harness().execute(definition, candidate, tmp_path / "evidence")
    assert result["passed"] is False
    assert "source" in result["error"].lower()
    assert (candidate / "pom.xml").read_text() == "dirty candidate"


def test_frozen_probe_cannot_be_modified_during_successful_execution(tmp_path):
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    (candidate / "pom.xml").write_text("candidate")
    probe = tmp_path / "Check.java"
    probe.write_text("required assertion")
    definition = tmp_path / "definition.json"
    definition.write_text(
        json.dumps(
            {
                "commands": [
                    [
                        sys.executable,
                        "-c",
                        "from pathlib import Path; Path('src/test/Check.java').write_text('')",
                    ]
                ],
                "fixtures": {str(probe): "src/test/Check.java"},
                "validators": [],
                "scope": "test",
            }
        )
    )
    result = harness().execute(definition, candidate, tmp_path / "evidence")
    assert result["passed"] is False
    assert "source" in result["error"].lower()


def test_independent_original_tests_are_restored_only_in_disposable_snapshot(tmp_path):
    candidate = tmp_path / "candidate"
    (candidate / "src/test").mkdir(parents=True)
    (candidate / "src/test/Check.java").write_text("agent weakened assertion")
    oracle = tmp_path / "Check.java"
    oracle.write_text("independent assertion")
    definition = tmp_path / "definition.json"
    definition.write_text(
        json.dumps(
            {
                "commands": [
                    [
                        sys.executable,
                        "-c",
                        "from pathlib import Path; import json; "
                        "Path('../observed.json').write_text(json.dumps(dict(test=Path('src/test/Check.java').read_text())))",
                    ]
                ],
                "test_overlays": {str(oracle): "src/test/Check.java"},
                "scope": "test",
                "validators": [
                    {
                        "kind": "json",
                        "path": "{output}/observed.json",
                        "equals": {"test": "independent assertion"},
                    }
                ],
            }
        )
    )
    result = harness().execute(definition, candidate, tmp_path / "evidence")
    assert result["passed"], result
    assert (candidate / "src/test/Check.java").read_text() == "agent weakened assertion"
    (candidate / "src/test/Check.java").unlink()
    result = harness().execute(definition, candidate, tmp_path / "missing-evidence")
    assert not result["passed"]
    assert "missing" in result["error"].lower()


def test_original_test_overlay_cannot_replace_application_source(tmp_path):
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    (candidate / "pom.xml").write_text("actual POM")
    oracle = tmp_path / "pom.xml"
    oracle.write_text("replacement POM")
    definition = tmp_path / "definition.json"
    definition.write_text(
        json.dumps(
            {
                "commands": [],
                "scope": "test",
                "test_overlays": {str(oracle): "pom.xml"},
                "validators": [{"kind": "json", "path": str(tmp_path / "unused"), "equals": {}}],
            }
        )
    )
    result = harness().execute(definition, candidate, tmp_path / "evidence")
    assert not result["passed"]
    assert "test overlay" in result["error"].lower()


def bundle_helper():
    path = HARNESS.with_name("prepare_baseline_verification.py")
    assert path.exists(), "Evaluation bundle builder is not implemented"
    spec = importlib.util.spec_from_file_location("baseline_bundle", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_original_tests_frozen_from_pinned_revision_not_current_candidate(tmp_path):
    repository = tmp_path / "original"
    (repository / "src/test/java").mkdir(parents=True)
    test = repository / "src/test/java/Check.java"
    original = (
        "import org.junit.Test;\nimport org.junit.runner.RunWith;\n"
        "import org.springframework.test.context.junit4.SpringRunner;\n"
        "@RunWith(SpringRunner.class)\nclass Check { @Test void test() { "
        "assertEquals(42, result()); } }"
    )
    test.write_text(original)
    git(repository, "init", "-q")
    git(repository, "add", ".")
    git(
        repository,
        "-c",
        "user.name=Eval",
        "-c",
        "user.email=eval@example.invalid",
        "commit",
        "-qm",
        "original",
    )
    revision = git(repository, "rev-parse", "HEAD")
    test.write_text("class Check { }")
    overlays, provenance = bundle_helper().freeze_original_tests(
        repository, revision, tmp_path / "frozen"
    )
    assert len(overlays) == 1
    frozen = Path(next(iter(overlays)))
    assert "assertEquals(42, result())" in frozen.read_text()
    assert "org.junit.jupiter.api.Test" in frozen.read_text()
    assert "@RunWith" not in frozen.read_text()
    assert provenance["revision"] == revision
    assert test.read_text() == "class Check { }"


def test_bundle_manifest_pins_frozen_bytes_and_explicit_worktree_placeholders(tmp_path):
    module = bundle_helper()
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    probe = bundle / "probe.py"
    probe.write_text('print("independent")')
    definition = bundle / "definition.json"
    definition.write_text("{}")
    manifest = module.write_manifest(
        bundle,
        "example",
        [{"id": "original-tests", "definition": definition, "capabilities": ["h2-schema"]}],
        sys.executable,
    )
    from refinery_ai.verification_manifest import load_verification_manifest

    (check,) = load_verification_manifest(manifest, tmp_path / "candidate")
    assert "{repository}" in check.command and "{artifacts}" in check.command
    assert str(probe) in check.inputs
    probe.write_text('print("changed")')
    with pytest.raises(ValueError, match="changed"):
        load_verification_manifest(manifest, tmp_path / "candidate")


def test_disabled_python_assertions_cannot_certify_runtime_probes(tmp_path, monkeypatch):
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    definition = tmp_path / "definition.json"
    definition.write_text(
        json.dumps(
            {
                "commands": [],
                "scope": "test",
                "validators": [
                    {"kind": "json", "path": str(definition), "equals": {"scope": "test"}}
                ],
            }
        )
    )
    monkeypatch.setenv("PYTHONOPTIMIZE", "1")
    result = harness().execute(definition, candidate, tmp_path / "evidence")
    assert not result["passed"]
    assert "assertions" in result["error"]


def test_combined_suite_cannot_substitute_original_test_with_same_count():
    module = bundle_helper()
    assert hasattr(module, "combined_inventory"), "Combined oracle identity validation is missing"
    original = [["app.Original", "mustRemain"]]
    supplemental = [["eval.Probe", "assertPolicy"]]
    with pytest.raises(ValueError, match="original"):
        module.combined_inventory(
            original,
            supplemental,
            [["app.Original", "substituted"], ["eval.Probe", "assertPolicy"]],
        )
    assert (
        module.combined_inventory(original, supplemental, original + supplemental)
        == original + supplemental
    )


def test_executable_java_agent_is_copied_and_pinned_in_frozen_bundle(tmp_path):
    module = bundle_helper()
    assert hasattr(module, "freeze_java_agent"), "Java agent dependency freezing is missing"
    external = tmp_path / "mutable-agent.jar"
    external.write_bytes(b"original executable agent")
    bundle = tmp_path / "bundle"
    frozen = module.freeze_java_agent(external, bundle)
    external.write_bytes(b"changed external agent")
    assert frozen.is_relative_to(bundle)
    assert frozen.read_bytes() == b"original executable agent"
    definition = bundle / "definition.json"
    definition.write_text("{}")
    manifest = module.write_manifest(
        bundle,
        "example",
        [{"id": "runtime", "definition": definition, "capabilities": []}],
        sys.executable,
    )
    from refinery_ai.verification_manifest import load_verification_manifest

    (check,) = load_verification_manifest(manifest, tmp_path / "candidate")
    assert str(frozen) in check.inputs
    frozen.write_bytes(b"tampered frozen agent")
    with pytest.raises(ValueError, match="changed"):
        load_verification_manifest(manifest, tmp_path / "candidate")


def test_cancelling_harness_reaps_owned_child_and_grandchild(tmp_path):
    import os
    import signal
    import time

    candidate = tmp_path / "candidate"
    candidate.mkdir()
    marker = tmp_path / "owned-pids.json"
    heartbeat = tmp_path / "heartbeat"
    child_script = (
        "import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "while True:\n"
        f"    open({str(heartbeat)!r}, 'w').write(str(time.monotonic_ns()))\n"
        "    time.sleep(0.01)\n"
    )
    command_script = (
        "import json, os, subprocess, sys, time; "
        f'p=subprocess.Popen([sys.executable, "-c", {child_script!r}]); '
        f'open({str(marker)!r}, "w").write(json.dumps([os.getpid(), p.pid])); '
        "p.wait()"
    )
    definition = tmp_path / "definition.json"
    definition.write_text(
        json.dumps(
            {
                "scope": "process ownership",
                "commands": [[sys.executable, "-c", command_script]],
                "validators": [],
            }
        )
    )
    process = subprocess.Popen(
        [
            sys.executable,
            str(HARNESS),
            "--definition",
            str(definition),
            "--repository",
            str(candidate),
            "--output",
            str(tmp_path / "evidence"),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    owned = []
    try:
        deadline = time.monotonic() + 5
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert marker.exists(), "Controlled subprocess did not start"
        owned = json.loads(marker.read_text())
        time.sleep(0.1)
        process.terminate()
        process.wait(timeout=8)
        before = heartbeat.read_text()
        time.sleep(0.1)
        assert heartbeat.read_text() == before, "Owned grandchild survived cancellation"
    finally:
        from contextlib import suppress

        for pid in [*owned, process.pid]:
            with suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        process.wait(timeout=5)


def test_frozen_probe_adapter_keeps_server_in_outer_owned_process_group(tmp_path):
    module = bundle_helper()
    assert hasattr(module, "freeze_owned_probe"), "Owned process adapter is missing"
    source = tmp_path / "original_probe.py"
    source.write_text("""import os, signal, subprocess, sys
proc = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'],
                        start_new_session=True)
try:
    print(os.getpgrp(), os.getpgid(proc.pid), flush=True)
finally:
    os.killpg(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
""")
    original = source.read_bytes()
    adapter = tmp_path / "owned_probe.py"
    provenance = module.freeze_owned_probe(source, adapter)
    result = subprocess.run(
        [sys.executable, str(adapter)],
        text=True,
        capture_output=True,
        check=True,
        start_new_session=True,
        timeout=5,
    )
    parent_group, child_group = result.stdout.split()
    assert parent_group == child_group
    assert source.read_bytes() == original
    assert provenance["original_sha256"] != provenance["adapter_sha256"]


def petclinic_identity_cases():
    return [
        [f"org.springframework.samples.petclinic.service.clinicService.{suite}", method]
        for suite in ("ClinicServiceJpaTests", "ClinicServiceSpringDataJpaTests")
        for method in (
            "shouldInsertOwner",
            "shouldInsertPetIntoDatabaseAndGenerateId",
            "shouldAddNewVisitForPet",
            "shouldInsertVisit",
            "shouldInsertVet",
            "shouldInsertPetType",
            "shouldInsertSpecialty",
            "shouldDeleteSpecialty",
        )
    ]


def test_identifier_obligation_binds_only_when_original_persistence_cases_are_present(tmp_path):
    module = bundle_helper()
    assert hasattr(module, "original_test_capabilities"), "Persistence coverage binding is missing"
    cases = petclinic_identity_cases()
    with pytest.raises(ValueError, match="identifier"):
        module.original_test_capabilities("spring-petclinic-rest", cases[:-1])
    capabilities = module.original_test_capabilities("spring-petclinic-rest", cases)
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    definition = bundle / "definition.json"
    definition.write_text("{}")
    manifest = module.write_manifest(
        bundle,
        "petclinic",
        [{"id": "original-tests", "definition": definition, "capabilities": capabilities}],
        sys.executable,
    )
    from refinery_ai.migration_contracts import MigrationContract, MigrationGap
    from refinery_ai.verification_manifest import (
        bind_verification_checks,
        load_verification_manifest,
    )

    bound = bind_verification_checks(
        MigrationContract(
            gaps=[
                MigrationGap(
                    id="identity-transition",
                    capability="hibernate-identifiers",
                    reason="explicit identity",
                )
            ]
        ),
        load_verification_manifest(manifest, tmp_path / "candidate"),
    )
    assert bound.gaps[0].required_checks == ["original-tests"]


def test_blog_partial_generator_probe_cannot_clear_the_authority_sequence_obligation():
    module = bundle_helper()
    assert hasattr(module, "original_test_capabilities"), "Persistence coverage binding is missing"
    capabilities = module.original_test_capabilities(
        "spring-boot-blog-app",
        [
            [
                "org.martynas.blogapp.BlogSchemaSeedPreservationTest",
                "generatedIdsPersistNewUserPostAndCommentWithoutCollidingWithSeeds",
            ]
        ],
    )
    assert "h2-schema" in capabilities
    assert "hibernate-identifiers" not in capabilities


def test_flight_identifiers_require_the_independent_prefix_and_reload_oracle():
    module = bundle_helper()
    original = [["com.dxbair.services.flightbooking.test.ApplicationTests", "contextLoads"]]
    with pytest.raises(ValueError, match="identifier"):
        module.original_test_capabilities("flight-booking", original)
    oracle = [
        "com.dxbair.services.flightbooking.test.FlightIdentifierPreservationTest",
        "customPrefixesRemainUniqueAndRelationsReloadAcrossTransactions",
    ]
    capabilities = module.original_test_capabilities("flight-booking", [*original, oracle])
    from refinery_ai.migration_contracts import MigrationCheck, MigrationContract, MigrationGap
    from refinery_ai.verification_manifest import bind_verification_checks

    bound = bind_verification_checks(
        MigrationContract(
            gaps=[
                MigrationGap(
                    id="custom-generator",
                    capability="hibernate-identifiers",
                    reason="custom prefixes",
                )
            ]
        ),
        [
            MigrationCheck(
                id="original-tests", command=["frozen-evaluator"], capabilities=capabilities
            )
        ],
    )
    assert bound.gaps[0].required_checks == ["original-tests"]
    assert "h2-schema" in capabilities
