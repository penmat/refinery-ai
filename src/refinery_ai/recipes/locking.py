"""Freeze declarative recipe graphs and repository-backed version selections."""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from fnmatch import fnmatchcase
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, model_validator

from refinery_ai.modernization.versions import VersionCandidateProvider
from refinery_ai.recipes.catalog import RecipeCatalogSession

_TYPE = "specs.openrewrite.org/v1beta/recipe"
_PREFIX = "refinery.locked."
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*\Z")
_EXACT = re.compile(r"\d[\w.-]*\Z")
_FLOAT = re.compile(r"\d+(?:\.\d+)*\.(?:x|X|\*)\Z")


def _exact(value: Any) -> bool:
    return (
        isinstance(value, (str, int))
        and not isinstance(value, bool)
        and bool(_EXACT.fullmatch(str(value)))
        and not re.search(r"(?:^|[.-])[xX](?:$|[.-])", str(value))
        and not str(value).upper().endswith("SNAPSHOT")
    )


def _call(entry: Any) -> tuple[str, dict[str, Any] | None]:
    if isinstance(entry, str):
        name, options = entry, None
    elif isinstance(entry, dict) and len(entry) == 1:
        name, options = next(iter(entry.items()))
        if not isinstance(options, dict):
            raise ValueError("Recipe options must be a mapping")
    else:
        raise ValueError("Malformed recipe invocation")
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError("Invalid recipe name")
    return name, options


def _validate_options(options: dict[str, Any]) -> None:
    for key in (
        "groupId",
        "artifactId",
        "oldGroupId",
        "oldArtifactId",
        "newGroupId",
        "newArtifactId",
    ):
        if key in options and options[key] is not None:
            value = options[key]
            if (
                not isinstance(value, str)
                or not re.fullmatch(
                    r"[A-Za-z0-9_.-]+" if key.startswith("new") else r"[A-Za-z0-9_.*?+-]+",
                    value,
                )
                or ".." in value
            ):
                raise ValueError(f"Malformed Maven coordinate {key}")
    pattern = options.get("versionPattern")
    if pattern is not None and (
        not isinstance(pattern, str) or not re.fullmatch(r"-[A-Za-z0-9_-]+", pattern)
    ):
        raise ValueError(
            "Unsupported versionPattern: only a literal hyphenated suffix is supported"
        )


class LockedRecipe(BaseModel):
    model_config = ConfigDict(extra="forbid")
    original_recipe: str
    active_recipe: str
    documents: list[dict[str, Any]]
    selections: list[dict[str, Any]]

    @model_validator(mode="after")
    def validate_graph(self) -> Self:
        # JSON round-tripping bounds the payload to data that safe_dump can emit.
        try:
            json.dumps(self.documents, allow_nan=False)
        except (TypeError, ValueError, RecursionError) as error:
            raise ValueError("Malformed recipe documents") from error
        names = [doc.get("name") for doc in self.documents]
        if (
            not _NAME.fullmatch(self.original_recipe)
            or not names
            or any(
                not isinstance(n, str) or not _NAME.fullmatch(n) or not n.startswith(_PREFIX)
                for n in names
            )
            or len(set(names)) != len(names)
            or self.active_recipe not in names
        ):
            raise ValueError("Invalid locked recipe identity")
        edges: dict[str, list[str]] = {}
        for doc in self.documents:
            if doc.get("type") != _TYPE or not isinstance(doc.get("recipeList"), list):
                raise ValueError("Malformed recipe document")
            edges[doc["name"]] = []
            for field in ("recipeList", "preconditions"):
                entries = doc.get(field, [])
                if not isinstance(entries, list):
                    raise ValueError("Malformed recipe conditions")
                for entry in entries:
                    name, options = _call(entry)
                    if name.startswith(_PREFIX):
                        if name not in names:
                            raise ValueError("Missing locked recipe reference")
                        edges[doc["name"]].append(name)
                    if options:
                        _validate_options(options)
                        for key in ("version", "newVersion", "gradleVersion"):
                            if key in options and not _exact(options[key]):
                                raise ValueError(f"Unresolved version selector in {name}.{key}")
        visited: set[str] = set()

        def visit(name: str, path: set[str]) -> None:
            if name in path:
                raise ValueError("Recipe cycle in lock")
            if name in visited:
                return
            for child in edges[name]:
                visit(child, path | {name})
            visited.add(name)

        visit(self.active_recipe, set())
        if visited != set(names):
            raise ValueError("Unreachable locked recipe document")
        return self


def lock_recipe(
    catalog: RecipeCatalogSession,
    recipe: str,
    versions: VersionCandidateProvider,
    coordinates: set[tuple[str, str]],
    build_system: str = "maven",
) -> LockedRecipe:
    """Resolve supported selectors once, preserving composite execution semantics."""
    documents: list[dict[str, Any]] = []
    selections: list[dict[str, Any]] = []
    names: dict[str, str] = {}
    pending: set[str] = set()

    def resolve(name: str, options: dict[str, Any], condition: bool) -> list[dict[str, Any]]:
        _validate_options(options)
        keys = [k for k in ("version", "newVersion", "gradleVersion") if k in options]
        floating = [k for k in keys if not _exact(options[k])]
        if not floating:
            return [{name: options}]
        for key in floating:
            selector = str(options[key])
            if selector != "latest.release" and not _FLOAT.fullmatch(selector):
                raise ValueError(f"Unsupported version selector {selector!r} in {name}")
        changing = "oldGroupId" in options
        group_key, artifact_key = (
            ("oldGroupId", "oldArtifactId") if changing else ("groupId", "artifactId")
        )
        group, artifact = options.get(group_key), options.get(artifact_key)
        if not isinstance(group, str) or not isinstance(artifact, str):
            raise ValueError(f"Cannot resolve version selector coordinates in {name}")
        adding = name.rsplit(".", 1)[-1].startswith("Add")
        matches = sorted(
            (g, a) for g, a in coordinates if fnmatchcase(g, group) and fnmatchcase(a, artifact)
        )
        if adding:
            if any(c in group + artifact for c in "*?["):
                raise ValueError(f"Cannot resolve wildcard Add recipe {name}")
            matches = [(group, artifact)]
        if condition and not matches:
            raise ValueError(f"Cannot omit unmatched precondition {name}")
        result = []
        for g, a in matches:
            updated = deepcopy(options)
            updated[group_key], updated[artifact_key] = g, a
            destination = (
                (options.get("newGroupId", g), options.get("newArtifactId", a))
                if changing
                else (g, a)
            )
            for key in floating:
                selector = str(options[key])
                pattern = options.get("versionPattern")
                candidates = []
                for candidate in versions.candidates(*destination):
                    value = candidate.version
                    if pattern:
                        if not isinstance(pattern, str) or not value.endswith(pattern):
                            continue
                        value = value[: -len(pattern)]
                    if not re.fullmatch(r"\d+(?:\.\d+)*", value):
                        continue
                    prefix = selector[:-1] if selector != "latest.release" else ""
                    if value.startswith(prefix):
                        candidates.append(
                            (tuple(int(n) for n in value.split(".")), candidate, value)
                        )
                if not candidates:
                    raise ValueError(
                        f"No release matches selector {selector!r} for "
                        f"{destination[0]}:{destination[1]}"
                    )
                _, selected, selected_value = max(candidates, key=lambda item: item[0])
                updated[key] = selected_value
                selections.append(
                    {
                        "recipe": name,
                        "option": key,
                        "selector": selector,
                        "group": destination[0],
                        "artifact": destination[1],
                        **selected.model_dump(),
                    }
                )
            result.append({name: updated})
        return result

    def entries(items: list[Any], condition: bool = False) -> list[Any]:
        result: list[Any] = []
        for item in items:
            name, options = _call(item)
            if build_system == "maven" and name.startswith("org.openrewrite.gradle."):
                if condition:
                    raise ValueError("Cannot omit Gradle applicability precondition")
                continue
            detail = catalog.get(name)
            if detail is not None and (
                detail.recipe_list or detail.definition.get("type") == _TYPE
            ):
                renamed = visit(name)
                result.append(renamed if options is None else {renamed: deepcopy(options)})
            elif options is None:
                result.append(name)
            else:
                result.extend(resolve(name, deepcopy(options), condition))
        return result

    def visit(name: str) -> str:
        if name in pending:
            raise ValueError(f"Recipe cycle at {name}")
        if name in names:
            return names[name]
        detail = catalog.get(name)
        if detail is None:
            raise ValueError(f"No declarative recipe definition for {name}")
        renamed = _PREFIX + hashlib.sha256(name.encode()).hexdigest()
        names[name] = renamed
        pending.add(name)
        doc = deepcopy(detail.definition) or {
            "type": _TYPE,
            "displayName": detail.display_name,
            "description": detail.description,
        }
        if "recipeList" in doc and not isinstance(doc["recipeList"], list):
            raise ValueError(f"Malformed recipeList for {name}")
        doc["name"] = renamed
        documents.append(doc)
        recipe_items = doc.get("recipeList", []) if detail.definition else detail.recipe_list
        conditions = doc.get("preconditions", []) if detail.definition else detail.preconditions
        if not isinstance(conditions, list):
            raise ValueError(f"Malformed preconditions for {name}")
        doc["recipeList"] = entries(recipe_items)
        if conditions:
            doc["preconditions"] = entries(conditions, True)
        pending.remove(name)
        return renamed

    active = visit(recipe)
    return LockedRecipe(
        original_recipe=recipe, active_recipe=active, documents=documents, selections=selections
    )


def tooling_prerequisite(lock: LockedRecipe) -> LockedRecipe | None:
    """Prune execution to Maven plugin upgrades without weakening applicability.

    Execution composites get separate names: a composite shared with a precondition
    must retain its complete original tree when evaluated as that precondition.
    """
    lock = LockedRecipe.model_validate(lock.model_dump())
    originals = {doc["name"]: doc for doc in lock.documents}
    pruned: dict[str, dict[str, Any] | None] = {}
    conditions: dict[str, dict[str, Any]] = {}

    def preserve(name: str) -> None:
        if name not in originals or name in conditions:
            return
        doc = deepcopy(originals[name])
        conditions[name] = doc
        for field in ("recipeList", "preconditions"):
            for entry in doc.get(field, []):
                preserve(_call(entry)[0])

    def prune(name: str) -> dict[str, Any] | None:
        if name in pruned:
            return pruned[name]
        doc = deepcopy(originals[name])
        entries = []
        for entry in doc["recipeList"]:
            child, options = _call(entry)
            if child in originals:
                nested = prune(child)
                if nested is not None:
                    entries.append(nested["name"] if options is None else {nested["name"]: options})
            elif child == "org.openrewrite.maven.UpgradePluginVersion":
                entries.append(entry)
        if not entries:
            pruned[name] = None
            return None
        doc["name"] = name + ".tooling"
        doc["recipeList"] = entries
        for entry in doc.get("preconditions", []):
            preserve(_call(entry)[0])
        pruned[name] = doc
        return doc

    root = prune(lock.active_recipe)
    if root is None:
        return None
    # Walk the final graph to include only reachable definitions and put the root first.
    available = {doc["name"]: doc for doc in pruned.values() if doc is not None} | conditions
    result: dict[str, dict[str, Any]] = {}

    def collect(name: str) -> None:
        if name not in available or name in result:
            return
        result[name] = available[name]
        for field in ("recipeList", "preconditions"):
            for entry in available[name].get(field, []):
                collect(_call(entry)[0])

    collect(root["name"])
    return LockedRecipe(
        original_recipe="refinery.PrepareJavaTooling",
        active_recipe=root["name"],
        documents=list(result.values()),
        selections=deepcopy(lock.selections),
    )
