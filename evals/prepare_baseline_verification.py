#!/usr/bin/env python3
"""Freeze explicit evaluator manifests for the pinned twelve-project acceptance corpus.

This is evaluation orchestration, never production project detection. It reads
pinned upstream test blobs and historical inventories, but never derives an oracle
from the current repair candidate. Run after evaluator source freeze, before any
model invocation. It performs no Maven/Java execution or network requests.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
RUNS = {
    "spring-thymeleaf-shop": "thymeleaf-final",
    "kid-bank": "kid-bank-final",
    "spring-petclinic-rest": "petclinic-final-20261204T034210Z",
    "flight-booking": "flight-target",
    "spring-boot-blog-app": "spring-boot-blog-app-companions",
    "spring-boot-blog-rest-api": "spring-boot-blog-rest-api-companions",
    "my-blog-zhenfeng13": "my-blog-zhenfeng13-companions",
    "newbee-mall": "newbee-mall-companions",
    "newbee-mall-api": "newbee-full-final",
    "xxl-job": "xxl-final",
    "zfile": "zfile-target-final",
}
ORIGINAL_COUNTS = {
    "spring-thymeleaf-shop": 4,
    "kid-bank": 121,
    "spring-petclinic-rest": 171,
    "flight-booking": 6,
    "spring-boot-blog-app": 1,
    "spring-boot-blog-rest-api": 1,
    "spring-boot-crud-rest": 9,
    "my-blog-zhenfeng13": 1,
    "xxl-job": 3,
    "newbee-mall": 0,
    "newbee-mall-api": 0,
    "zfile": 0,
}

SECURITY_TESTS = [
    ["online.patologia.shop.SecurityAccessPreservationTest", method]
    for method in (
        "anonymousLoginPageRemainsPublic",
        "anonymousLoginErrorRemainsPublic",
        "anonymousRegistrationRemainsPublic",
        "adminPanelRemainsProtected",
        "userCannotReadAdminPanel",
        "userCannotCreateProduct",
        "knownUserCanStillAuthenticate",
        "userDoesNotSeeAdminControls",
        "adminStillSeesAdminControls",
    )
]
PETCLINIC_TESTS = [
    ["org.springframework.samples.petclinic.GeneratedDtoValidationPreservationTest", method]
    for method in (
        "petTypeIdRetainsOriginalNotNullValidation",
        "petTypeNameRemainsOptional",
        "userPasswordRemainsOptionalAtDtoValidationBoundary",
    )
] + [
    [f"org.springframework.samples.petclinic.service.clinicService.{suite}", method]
    for suite in ("PetTypeDeletionJpaPreservationTest", "PetTypeDeletionSpringDataPreservationTest")
    for method in ("deletionKeepsUnrelatedManagedChanges", "detachedInputEvictsOnlyDeletedType")
]
BLOG_TESTS = [
    ["org.martynas.blogapp.BlogSchemaSeedPreservationTest", method]
    for method in (
        "originalSchemaConstraintsSurvive",
        "originalSeedIdentitiesRolesAndRelationshipsSurvive",
        "generatedIdsPersistNewUserPostAndCommentWithoutCollidingWithSeeds",
    )
]
PETCLINIC_IDENTITY_CASES = [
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
FLIGHT_IDENTIFIER_CASE = [
    "com.dxbair.services.flightbooking.test.FlightIdentifierPreservationTest",
    "customPrefixesRemainUniqueAndRelationsReloadAcrossTransactions",
]


def original_test_capabilities(project: str, expected: list[list[str]]) -> list[str]:
    if project == "flight-booking":
        if FLIGHT_IDENTIFIER_CASE not in expected:
            raise ValueError("Required independent custom identifier preservation test is absent")
        return ["h2-schema", "hibernate-identifiers"]
    if project == "spring-petclinic-rest":
        if Counter(map(tuple, PETCLINIC_IDENTITY_CASES)) - Counter(map(tuple, expected)):
            raise ValueError("Required original JPA identifier persistence tests are absent")
        return ["hibernate-identifiers"]
    if project in {
        "spring-thymeleaf-shop",
        "spring-boot-blog-app",
        "spring-boot-crud-rest",
    }:
        return ["h2-schema"]
    return []


def combined_inventory(
    original: list[list[str]], supplemental: list[list[str]], observed: list[list[str]]
) -> list[list[str]]:
    expected = original + supplemental
    if Counter(map(tuple, expected)) != Counter(map(tuple, observed)):
        raise ValueError("Combined suite must preserve every original and independent fixture test")
    return expected


def freeze_java_agent(source: Path, bundle: Path) -> Path:
    data = source.read_bytes()
    destination = bundle / "dependencies" / source.name
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)
    if source.read_bytes() != data:
        raise ValueError("Java agent changed while freezing the independent executable input")
    return destination


def freeze_owned_probe(source: Path, destination: Path) -> dict[str, str]:
    """Adapt process ownership only; all original runtime assertions stay intact."""
    original = source.read_bytes()
    adapted = original.decode()
    for before, after in (
        ("start_new_session=True", "start_new_session=False"),
        ("os.killpg(proc.pid, signal.SIGTERM)", "proc.terminate()"),
        ("os.killpg(proc.pid, signal.SIGKILL)", "proc.kill()"),
    ):
        if adapted.count(before) != 1:
            raise ValueError(f"Unexpected runtime probe process structure: {before}")
        adapted = adapted.replace(before, after)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(adapted)
    return {
        "original_sha256": hashlib.sha256(original).hexdigest(),
        "adapter_sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
        "scope": "Only session creation and owned child signal delivery were adapted",
    }


def dump(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n")


def adapt_original_test(text: str) -> str:
    """Only public API namespace adaptations; assertion bodies stay original."""
    text = text.replace("javax.validation.", "jakarta.validation.")
    text = text.replace("javax.persistence.", "jakarta.persistence.")
    text = text.replace("javax.servlet.", "jakarta.servlet.")
    text = text.replace(
        "org.springframework.boot.web.server.LocalServerPort",
        "org.springframework.boot.test.web.server.LocalServerPort",
    )
    if "@RunWith(SpringRunner.class)" in text:
        text = text.replace("import org.junit.Test;", "import org.junit.jupiter.api.Test;")
        text = text.replace("import org.junit.runner.RunWith;", "")
        text = text.replace("import org.springframework.test.context.junit4.SpringRunner;", "")
        text = text.replace("@RunWith(SpringRunner.class)", "")
    return text


def freeze_original_tests(
    repository: Path, revision: str, output: Path
) -> tuple[dict[str, str], dict[str, Any]]:
    files = subprocess.check_output(
        ["git", "-C", str(repository), "ls-tree", "-r", "--name-only", revision], text=True
    ).splitlines()
    overlays = {}
    provenance: dict[str, Any] = {"repository": str(repository), "revision": revision, "tests": []}
    for name in files:
        if "/src/test/" not in "/" + name:
            continue
        data = subprocess.check_output(["git", "-C", str(repository), "show", f"{revision}:{name}"])
        adapted = adapt_original_test(data.decode()).encode() if name.endswith(".java") else data
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(adapted)
        overlays[str(target)] = name
        provenance["tests"].append(
            {
                "path": name,
                "original_sha256": hashlib.sha256(data).hexdigest(),
                "frozen_sha256": hashlib.sha256(adapted).hexdigest(),
                "api_import_adaptation": data != adapted,
            }
        )
    return overlays, provenance


def write_manifest(bundle: Path, project: str, checks: list[dict[str, Any]], python: str) -> Path:
    inputs = {
        str(p): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(bundle.rglob("*"))
        if p.is_file()
        and "manifests" not in p.relative_to(bundle).parts
        and p.name not in {"corpus.json", "bundle-summary.json"}
    }
    path = bundle / "manifests" / f"{project}.json"
    dump(
        path,
        {
            "schema_version": 1,
            "checks": [
                {
                    "id": check["id"],
                    "command": [
                        python,
                        str(bundle / "evals/verify_baseline_runtime.py"),
                        "--definition",
                        str(check["definition"]),
                        "--repository",
                        "{repository}",
                        "--output",
                        "{artifacts}",
                    ],
                    "capabilities": check["capabilities"],
                    "required": True,
                    "java": 21,
                    "timeout": 3600,
                    "inputs": inputs,
                }
                for check in checks
            ],
        },
    )
    return path


def cases_from_reports(paths: list[Path]) -> list[list[str]]:
    return sorted(
        [
            [case.attrib["classname"], case.attrib["name"]]
            for path in paths
            for case in ET.parse(path).getroot().findall("testcase")
        ]
    )


def prepare(
    bundle: Path,
    historical: Path,
    *,
    python: str,
    maven: str,
    jdk: Path,
    mockito_agent: Path | None,
) -> dict[str, Any]:
    bundle, historical = bundle.resolve(), historical.resolve()
    if bundle.is_relative_to(ROOT) or bundle.is_relative_to(historical):
        raise ValueError(
            "Frozen evaluator bundle must be outside candidate and historical workspaces"
        )
    bundle.mkdir(parents=True, exist_ok=False)
    if mockito_agent is not None:
        mockito_agent = freeze_java_agent(mockito_agent, bundle)
    for name in (
        "verify_baseline_runtime.py",
        "verify_migrated_swagger.py",
        "verify_newbee_startup.py",
    ):
        target = bundle / "evals" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "evals" / name, target)
    for name in ("__init__.py", "jdks.py"):
        target = bundle / "src/refinery_ai" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "src/refinery_ai" / name, target)
    shutil.copytree(ROOT / "tests/fixtures", bundle / "tests/fixtures")
    corpus = yaml.safe_load((ROOT / "evals/corpora/refinery-java21-baseline.yaml").read_text())
    runs = historical / ".refinery/real-project-runs"
    baseline = historical / ".refinery/corpus-runs/swagger-baseline-pi/repositories"
    all_checks: dict[str, list[dict[str, Any]]] = {}
    summary: dict[str, Any] = {"historical_workspace": str(historical), "projects": {}}
    fixtures = bundle / "tests/fixtures"

    def add(project: str, identifier: str, definition: dict[str, Any], caps: list[str]) -> None:
        path = bundle / "definitions" / project / f"{identifier}.json"
        dump(path, definition)
        all_checks.setdefault(project, []).append(
            {"id": identifier, "definition": path, "capabilities": caps}
        )

    def maven_command(*extra: str) -> list[str]:
        return [
            maven,
            "--offline",
            "--batch-mode",
            "--no-transfer-progress",
            "-DfailIfNoTests=true",
            "-DskipTests=false",
            "-Dmaven.test.skip=false",
            *extra,
        ]

    for project in corpus["projects"]:
        name = project["id"]
        if name not in ORIGINAL_COUNTS:
            raise ValueError(f"Unexpected acceptance corpus project: {name}")
        original_repository = baseline / name
        if not original_repository.is_dir():
            original_repository = runs / RUNS[name] / "repository"
        overlays, provenance = freeze_original_tests(
            original_repository, project["ref"], bundle / "original-tests" / name
        )
        dump(bundle / "provenance" / f"{name}.json", provenance)
        expected: list[list[str]] = []
        reports: list[Path] = []
        if ORIGINAL_COUNTS[name]:
            reports = sorted((baseline / name / "target/surefire-reports").glob("TEST-*.xml"))
            if name == "xxl-job":
                detail = json.loads((runs / "xxl-final/selected-tests.json").read_text())
                expected = sorted(
                    [[s["name"], method] for s in detail["suites"] for method in s["methods"]]
                )
            else:
                if not reports:
                    candidates = sorted(
                        (runs / RUNS[name] / "repository").glob("**/target/surefire-reports")
                    )
                    if len(candidates) != 1:
                        raise ValueError(
                            f"Original report selection is ambiguous or absent: {name}"
                        )
                    reports = sorted(candidates[0].glob("TEST-*.xml"))
                expected = cases_from_reports(reports)
            if len(expected) != ORIGINAL_COUNTS[name]:
                raise ValueError(f"Original testcase inventory changed for {name}: {len(expected)}")
        summary["projects"][name] = {
            "original_tests": ORIGINAL_COUNTS[name],
            "original_report_sources": [str(p) for p in reports],
            "pinned_revision": project["ref"],
            "original_tests_absent": not ORIGINAL_COUNTS[name],
            "unverified": [],
            "checks": [],
        }
        if name == "xxl-job":
            summary["projects"][name]["unverified"].append(
                "18 original methods need external contexts/services"
            )
        if name in {"newbee-mall", "newbee-mall-api"}:
            summary["projects"][name]["unverified"].append(
                "Real SQL, authenticated business flows and comprehensive security"
            )
        if name == "zfile":
            summary["projects"][name]["unverified"].append(
                "Existing H2 1.x files, cloud drives, anonymous/incorrect-credential WebDAV policy"
            )
        if not expected:
            continue
        added = {}
        if name == "spring-thymeleaf-shop":
            fixture = fixtures / "security/SecurityAccessPreservationTest.java"
            added[str(fixture)] = "src/test/java/online/patologia/shop/" + fixture.name
            observed = cases_from_reports(
                sorted(
                    (
                        runs / "thymeleaf-final/runtime-evidence/repository/target/surefire-reports"
                    ).glob("TEST-*.xml")
                )
            )
            expected = combined_inventory(expected, SECURITY_TESTS, observed)
        if name == "spring-petclinic-rest":
            for fixture in (fixtures / "petclinic").glob("*.java"):
                target = "src/test/java/org/springframework/samples/petclinic/"
                if fixture.name.startswith("PetTypeDeletion"):
                    target += "service/clinicService/"
                added[str(fixture)] = target + fixture.name
            observed = cases_from_reports(
                sorted(
                    (
                        runs
                        / "petclinic-final-20261204T034210Z"
                        / "verification-repository/target/surefire-reports"
                    ).glob("TEST-*.xml")
                )
            )
            expected = combined_inventory(expected, PETCLINIC_TESTS, observed)
        if name == "spring-boot-blog-app":
            fixture = fixtures / "blog-runtime/BlogSchemaSeedPreservationTest.java"
            if not fixture.is_file():
                raise ValueError("Independent blog schema fixture is unavailable")
            added[str(fixture)] = "src/test/java/org/martynas/blogapp/" + fixture.name
            expected += BLOG_TESTS
        if name == "flight-booking":
            fixture = fixtures / "flight-identifiers/junit5/FlightIdentifierPreservationTest.java"
            if not fixture.is_file():
                raise ValueError("Independent Flight identifier fixture is unavailable")
            added[str(fixture)] = (
                "src/test/java/com/dxbair/services/flightbooking/test/" + fixture.name
            )
            expected.append(FLIGHT_IDENTIFIER_CASE)
        expected_file = bundle / "expectations" / f"{name}-tests.json"
        dump(expected_file, expected)
        extra = []
        if name == "spring-boot-blog-app":
            extra += ["-Dh2.bindAddress=127.0.0.1"]
        if mockito_agent and name in {"spring-thymeleaf-shop", "spring-petclinic-rest"}:
            extra += [f"-DargLine=-javaagent:{mockito_agent}"]
        if name == "xxl-job":
            extra += [
                "-pl",
                "xxl-job-admin,xxl-job-executor-samples/xxl-job-executor-sample-frameless",
                "-am",
                "-Dtest=JacksonUtilTest,FramelessApplicationTest",
                "-Dsurefire.failIfNoSpecifiedTests=false",
                "test-compile",
                "org.apache.maven.plugins:maven-surefire-plugin:3.5.4:test",
            ]
        else:
            extra += ["test"]
        definition: dict[str, Any] = {
            "scope": (
                f"{ORIGINAL_COUNTS[name]} independent original tests plus "
                f"{len(expected) - ORIGINAL_COUNTS[name]} retained runtime assertions"
            ),
            "commands": [maven_command(*extra)],
            "test_overlays": overlays,
            "fixtures": added,
            "validators": [
                {"kind": "surefire", "path": "{snapshot}", "expected": str(expected_file)}
            ],
        }
        caps = original_test_capabilities(name, expected)
        if name == "flight-booking":
            definition["scope"] += (
                "; actual FL/PS/FB identifier prefixes, max-plus-one uniqueness and "
                "relationship reload across transactions; no concurrent-generator claim"
            )
        if name == "spring-petclinic-rest":
            model_path = "src/main/java/org/springframework/samples/petclinic/model/BaseEntity.java"
            model = subprocess.check_output(
                ["git", "-C", str(original_repository), "show", f"{project['ref']}:{model_path}"]
            )
            definition["scope"] += (
                "; shared BaseEntity IDENTITY insertion/generated IDs/relookup in real JPA and "
                "Spring Data JPA HSQLDB profiles; no other-dialect or custom-generator claim"
            )
            dump(
                bundle / "provenance/petclinic-identifiers.json",
                {
                    "source_revision": project["ref"],
                    "generator_source": model_path,
                    "generator_source_sha256": hashlib.sha256(model).hexdigest(),
                    "required_testcases": PETCLINIC_IDENTITY_CASES,
                    "scope": definition["scope"],
                },
            )
        if name != "kid-bank":
            add(name, "original-tests", definition, caps)
            summary["projects"][name]["checks"].append(
                {"id": "original-tests", "tests": len(expected), "capabilities": caps}
            )
        if name == "kid-bank":
            oauth = dict(definition)
            oauth["commands"] = [
                *definition["commands"],
                [
                    python,
                    str(fixtures / "oauth2/runtime/verify_login.py"),
                    "{snapshot}",
                    "{output}/oauth",
                ],
            ]
            oauth["validators"] = [
                *definition["validators"],
                {
                    "kind": "json",
                    "path": "{output}/oauth/result.json",
                    "equals": {
                        "passed": True,
                        "schema": "project",
                        "java_version": "21",
                        "verified_roles": ["ROLE_PARENT", "ROLE_KID", "ROLE_USER"],
                    },
                },
            ]
            oauth["scope"] = (
                "121 original tests and actual OAuth callback/roles/CSRF/logout; "
                "original schema migrations and generated profile identifiers"
            )
            add(
                name,
                "oauth-runtime",
                oauth,
                ["oauth2-policy", "hibernate-identifiers", "h2-schema"],
            )
            summary["projects"][name]["checks"].append(
                {
                    "id": "oauth-runtime",
                    "tests": 121,
                    "roles": 3,
                    "capabilities": ["oauth2-policy", "hibernate-identifiers", "h2-schema"],
                }
            )

    # Existing documentation verifiers validate exact named tests and pinned routes.
    for name, short in [("flight-booking", "flight"), ("newbee-mall-api", "newbee")]:
        add(
            name,
            "api-documentation",
            {
                "scope": (
                    "Five isolated MVC documentation assertions using "
                    "pinned original controller/route baseline"
                ),
                "commands": [
                    [
                        python,
                        str(bundle / "evals/verify_migrated_swagger.py"),
                        "--project",
                        short,
                        "--repository",
                        "{snapshot}",
                        "--output",
                        "{output}/documentation",
                        "--offline",
                    ]
                ],
                "validators": [
                    {
                        "kind": "json",
                        "path": "{output}/documentation/report.json",
                        "equals": {
                            "passed": True,
                            "tests": 5,
                            "failures": 0,
                            "errors": 0,
                            "skipped": 0,
                        },
                    }
                ],
                "limits": ["Business services and authentication middleware are excluded"],
            },
            ["api-documentation"],
        )
        summary["projects"][name]["checks"].append(
            {"id": "api-documentation", "tests": 5, "capabilities": ["api-documentation"]}
        )
    add(
        "newbee-mall-api",
        "actual-startup",
        {
            "scope": (
                "Two actual-context checks, 13 mappers, original documentation routes, "
                "zero DB connections"
            ),
            "commands": [
                [
                    python,
                    str(bundle / "evals/verify_newbee_startup.py"),
                    "--repository",
                    "{snapshot}",
                    "--output",
                    "{output}/startup",
                    "--offline",
                ]
            ],
            "validators": [
                {
                    "kind": "json",
                    "path": "{output}/startup/report.json",
                    "equals": {
                        "passed": True,
                        "tests": 2,
                        "database_connection_attempts": 0,
                        "service_mocks": 0,
                        "mappers": 13,
                    },
                }
            ],
        },
        ["dependency-cycle"],
    )
    summary["projects"]["newbee-mall-api"]["checks"].append(
        {"id": "actual-startup", "tests": 2, "capabilities": ["dependency-cycle"]}
    )

    mall_expected = bundle / "expectations/mall-tests.json"
    dump(
        mall_expected,
        cases_from_reports(
            sorted(
                (
                    runs / "newbee-mall-companions/green-startup/repository/target/surefire-reports"
                ).glob("TEST-*.xml")
            )
        ),
    )
    if len(json.loads(mall_expected.read_text())) != 3:
        raise ValueError("Mall startup requires three exact expected tests")
    mall_baseline = bundle / "expectations/mall-baseline.json"
    shutil.copyfile(runs / "newbee-mall-companions/green-startup/baseline.json", mall_baseline)
    add(
        "newbee-mall",
        "actual-startup",
        {
            "scope": (
                "Three startup/template/anonymous-redirect checks; 9 mappers, 98 statements, "
                "8 services, 15 controllers; no database connections"
            ),
            "fixtures": {
                str(
                    fixtures / "mybatis/NewbeeMallStartupTest.java"
                ): "src/test/java/refinery/verification/NewbeeMallStartupTest.java"
            },
            "commands": [
                ["cp", str(mall_baseline), "{output}/baseline.json"],
                maven_command(
                    "test",
                    "-Dtest=refinery.verification.NewbeeMallStartupTest",
                    "-Drefinery.artifacts={output}",
                ),
            ],
            "validators": [
                {"kind": "surefire", "path": "{snapshot}", "expected": str(mall_expected)},
                {
                    "kind": "json",
                    "path": "{output}/database-isolation.json",
                    "equals": {"connectionAttempts": 0},
                },
            ],
        },
        ["dependency-cycle"],
    )
    summary["projects"]["newbee-mall"]["checks"].append(
        {"id": "actual-startup", "tests": 3, "capabilities": ["dependency-cycle"]}
    )

    jwt_expected = bundle / "expectations/jwt-tests.json"
    dump(
        jwt_expected,
        [
            ["com.sopromadze.blogapi.JwtCompatibilityAuditTest", name]
            for name in (
                "existingTokenProviderCanIssueAndReadToken",
                "rejectsTokenSignedWithDifferentSecret",
                "rejectsExpiredToken",
            )
        ],
    )
    add(
        "spring-boot-blog-rest-api",
        "jwt-runtime",
        {
            "scope": "Three token issuance/signature/expiry assertions using actual token provider",
            "fixtures": {
                str(
                    fixtures / "jjwt/JwtCompatibilityAuditTest.java"
                ): "src/test/java/com/sopromadze/blogapi/JwtCompatibilityAuditTest.java"
            },
            "commands": [maven_command("test", "-Dtest=JwtCompatibilityAuditTest")],
            "validators": [
                {"kind": "surefire", "path": "{snapshot}", "expected": str(jwt_expected)}
            ],
        },
        [],
    )
    summary["projects"]["spring-boot-blog-rest-api"]["checks"].append(
        {"id": "jwt-runtime", "tests": 3, "capabilities": []}
    )

    zfile_expected = bundle / "expectations/zfile-original.json"
    zfile_policy = bundle / "expectations/zfile-policy.json"
    zfile_adapter = bundle / "evals/zfile_owned_probe.py"
    dump(
        bundle / "provenance/zfile-process-adapter.json",
        freeze_owned_probe(fixtures / "zfile-runtime/zfile_probe.py", zfile_adapter),
    )
    shutil.copyfile(runs / "zfile-runtime-audit/baseline-checked/result.json", zfile_expected)
    shutil.copyfile(
        runs / "zfile-runtime-audit/baseline-dav-methods/webdav-policy.json", zfile_policy
    )
    if jdk.name != "21-tem":
        raise ValueError(
            "Frozen Zfile probe requires a JDK 21 directory named 21-tem "
            "to execute its policy controls"
        )
    add(
        "zfile",
        "runtime-preservation",
        {
            "scope": (
                "25 original runtime observations, fresh H2 installation/restart, "
                "authenticated WebDAV read/method inventory and three route-policy controls"
            ),
            "git_snapshot": True,
            "commands": [
                [
                    python,
                    str(zfile_adapter),
                    "--source",
                    "{snapshot}",
                    "--revision",
                    "{revision}",
                    "--jdk",
                    str(jdk),
                    "--maven",
                    maven,
                    "--output",
                    "{output}/runtime",
                    "--expect",
                    str(zfile_expected),
                ]
            ],
            "validators": [
                {
                    "kind": "json",
                    "path": "{output}/runtime/result.json",
                    "equals": {"status": "completed", "webDavAuthorizedReadVerified": True},
                },
                {
                    "kind": "zfile-policy",
                    "path": "{output}/runtime/webdav-policy.json",
                    "expected": str(zfile_policy),
                },
            ],
        },
        ["h2-schema", "dependency-cycle", "webdav-policy"],
    )
    summary["projects"]["zfile"]["checks"].append(
        {
            "id": "runtime-preservation",
            "observations": 25,
            "policy_controls": 3,
            "capabilities": ["h2-schema", "dependency-cycle", "webdav-policy"],
        }
    )

    for project in corpus["projects"]:
        name = project["id"]
        project["verification_manifest"] = str(
            write_manifest(bundle, name, all_checks[name], python)
        )
    dump(bundle / "corpus.json", corpus)
    dump(bundle / "bundle-summary.json", summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--historical-workspace", type=Path, required=True)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--maven", required=True)
    parser.add_argument("--jdk", type=Path, required=True)
    parser.add_argument("--mockito-agent", type=Path)
    args = parser.parse_args()
    summary = prepare(
        args.output,
        args.historical_workspace,
        python=args.python,
        maven=args.maven,
        jdk=args.jdk,
        mockito_agent=args.mockito_agent,
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
