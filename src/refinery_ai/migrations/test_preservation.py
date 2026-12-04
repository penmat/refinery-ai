"""Conservative guards for repairs, captured after the deterministic recipe.

Repairs may update imports and dependency versions, but may not rewrite existing
executable test bodies or test-selection configuration. Gradle is executable code:
without an independent execution inventory its scripts are frozen conservatively.
"""

import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from refinery_ai.documentation_java import tokens


def _test_body(source: str) -> str:
    # Permit mechanical import/package migration; preserve executable structure,
    # annotation placement, assertions and disabled-test disposition together.
    source = re.sub(r"(?m)^\s*(?:import|package)\s+[^;\n]+;?", "", source)
    return " ".join(tokens(source))


def _maven_settings(source: str) -> Counter[str]:
    try:
        root = ET.fromstring(source)
    except ET.ParseError:
        return Counter({source: 1})  # Invalid XML cannot weaken the old contract.
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    settings: Counter[str] = Counter()
    references: set[str] = set()
    for element in root.iter():
        if element.tag == "plugin" and element.findtext("artifactId") in {
            "maven-surefire-plugin",
            "maven-failsafe-plugin",
        }:
            for child in element:
                if child.tag not in {"version", "dependencies"}:
                    value = ET.tostring(child, encoding="unicode")
                    settings[value] += 1
                    references.update(re.findall(r"\$\{([^}]+)\}", value))
        elif element.tag in {"testSourceDirectory", "modules", "activation"}:
            settings[ET.tostring(element, encoding="unicode")] += 1
    properties = [child for parent in root.iter("properties") for child in parent]
    # Include indirect properties used by frozen test-plugin configuration.
    while True:
        expanded = references | {
            name
            for element in properties
            if element.tag in references
            for name in re.findall(r"\$\{([^}]+)\}", element.text or "")
        }
        if expanded == references:
            break
        references = expanded
    for element in properties:
        if element.tag in references or re.search(
            r"test|surefire|failsafe|skip|include|exclude", element.tag, re.I
        ):
            settings[ET.tostring(element, encoding="unicode")] += 1
    return settings


def capture_test_contract(root: Path) -> dict[str, Counter[str]]:
    result: dict[str, Counter[str]] = {}
    for path in root.rglob("*"):
        relative = path.relative_to(root)
        if {".git", ".refinery", "target", "build", ".gradle"}.intersection(relative.parts):
            continue
        if not path.is_file() or path.is_symlink():
            continue
        name = relative.as_posix()
        if path.suffix in {".java", ".kt", ".groovy"} and {"test", "integrationTest"}.intersection(
            relative.parts
        ):
            result[name] = Counter({_test_body(path.read_text()): 1})
        elif path.name == "pom.xml":
            result["build:" + name] = _maven_settings(path.read_text())
        elif path.suffix in {".gradle", ".kts"} or path.name in {
            "gradle.properties",
            "maven.config",
            "jvm.config",
            "mvnw",
            "gradlew",
        }:
            result["build:" + name] = Counter({path.read_text(): 1})
    return result


def changed_test_contract(root: Path, original: dict[str, Counter[str]]) -> str | None:
    current = capture_test_contract(root)
    for path in original.keys() | current.keys():
        before, after = original.get(path, Counter()), current.get(path, Counter())
        if path.startswith("build:"):
            if before != after:
                return f"Repair changed test execution configuration: {path.removeprefix('build:')}"
        elif path in original and before != after:
            return f"Repair removed or changed original test assertions/annotations: {path}"
    return None
