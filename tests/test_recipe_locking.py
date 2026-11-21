from copy import deepcopy

import pytest

from refinery_ai.modernization.versions import VersionCandidateProvider
from refinery_ai.recipes.catalog import RecipeCatalogSession
from refinery_ai.recipes.sources import parse_recipe_yaml


def catalog(body):
    return RecipeCatalogSession(parse_recipe_yaml(body, "test.yml"))


def provider(tmp_path):
    return VersionCandidateProvider(
        tmp_path,
        fetch=lambda url: (
            "<metadata><versioning><versions>"
            + "".join(f"<version>{v}</version>" for v in ["3.9.0", "3.10.0", "4.0.0", "29.0-jre"])
            + "</versions></versioning></metadata>"
        ),
    )


DOCUMENT = """
type: specs.openrewrite.org/v1beta/recipe
name: test.Root
description: Root
preconditions:
  - org.openrewrite.java.search.UsesType:
      fullyQualifiedTypeName: java.util.List
recipeList:
  - test.Child
---
type: specs.openrewrite.org/v1beta/recipe
name: test.Child
description: Child
recipeList:
  - org.openrewrite.java.dependencies.UpgradeDependencyVersion:
      groupId: example
      artifactId: lib*
      newVersion: 3.x
  - org.openrewrite.java.dependencies.AddDependency:
      groupId: other
      artifactId: added
      version: latest.release
      onlyIfUsing: example.Type
"""


def test_freezes_reachable_composites_preconditions_and_wildcards(tmp_path):
    from refinery_ai.recipes.locking import LockedRecipe, lock_recipe

    locked = lock_recipe(catalog(DOCUMENT), "test.Root", provider(tmp_path), {("example", "lib")})
    assert locked.active_recipe != "test.Root"
    root, child = locked.documents
    assert root["recipeList"] == [child["name"]]
    assert root["preconditions"] == [
        {"org.openrewrite.java.search.UsesType": {"fullyQualifiedTypeName": "java.util.List"}}
    ]
    assert child["recipeList"][0]["org.openrewrite.java.dependencies.UpgradeDependencyVersion"] == {
        "groupId": "example",
        "artifactId": "lib",
        "newVersion": "3.10.0",
    }
    assert (
        child["recipeList"][1]["org.openrewrite.java.dependencies.AddDependency"]["version"]
        == "4.0.0"
    )
    assert len(locked.selections) == 2
    assert LockedRecipe.model_validate(locked.model_dump()) == locked


def test_change_dependency_resolves_destination_and_keeps_pattern(tmp_path):
    from refinery_ai.recipes.locking import lock_recipe

    doc = DOCUMENT.split("---")[0].replace(
        "  - test.Child",
        """  - org.openrewrite.java.dependencies.ChangeDependency:
      oldGroupId: example
      oldArtifactId: lib
      newArtifactId: replacement
      newVersion: 3.x
  - org.openrewrite.java.dependencies.AddDependency:
      groupId: other
      artifactId: added
      version: '29.0'
      versionPattern: '-jre' """,
    )
    locked = lock_recipe(catalog(doc), "test.Root", provider(tmp_path), {("example", "lib")})
    assert (
        locked.documents[0]["recipeList"][0]["org.openrewrite.java.dependencies.ChangeDependency"][
            "newVersion"
        ]
        == "3.10.0"
    )
    assert locked.selections[0]["artifact"] == "replacement"
    assert (
        locked.documents[0]["recipeList"][1]["org.openrewrite.java.dependencies.AddDependency"][
            "versionPattern"
        ]
        == "-jre"
    )


def test_omits_unmatched_upgrade_but_never_conditional_add(tmp_path):
    from refinery_ai.recipes.locking import lock_recipe

    locked = lock_recipe(catalog(DOCUMENT), "test.Root", provider(tmp_path), set())
    assert len(locked.documents[1]["recipeList"]) == 1


@pytest.mark.parametrize("selector", ["[3,4)", "3.^", "${version}"])
def test_rejects_unsupported_selectors(tmp_path, selector):
    from refinery_ai.recipes.locking import lock_recipe

    with pytest.raises(ValueError, match="selector"):
        lock_recipe(
            catalog(DOCUMENT.replace("3.x", repr(selector))),
            "test.Root",
            provider(tmp_path),
            {("example", "lib")},
        )


def test_rejects_cycles_and_mutated_lock(tmp_path):
    from refinery_ai.recipes.locking import LockedRecipe, lock_recipe

    with pytest.raises(ValueError, match="cycle"):
        lock_recipe(
            catalog(DOCUMENT.replace("  - test.Child", "  - test.Root")),
            "test.Root",
            provider(tmp_path),
            set(),
        )
    locked = lock_recipe(catalog(DOCUMENT), "test.Root", provider(tmp_path), {("example", "lib")})
    data = deepcopy(locked.model_dump())
    data["documents"][1]["recipeList"][0][
        "org.openrewrite.java.dependencies.UpgradeDependencyVersion"
    ]["newVersion"] = "3.x"
    with pytest.raises(ValueError):
        LockedRecipe.model_validate(data)


def test_fails_closed_without_matching_release(tmp_path):
    from refinery_ai.recipes.locking import lock_recipe

    with pytest.raises(ValueError, match="No release matches"):
        lock_recipe(
            catalog(DOCUMENT.replace("3.x", "7.x")),
            "test.Root",
            provider(tmp_path),
            {("example", "lib")},
        )


def test_gradle_calls_omitted_but_applicability_never_omitted(tmp_path):
    from refinery_ai.recipes.locking import lock_recipe

    doc = DOCUMENT.split("---")[0].replace(
        "  - test.Child",
        "  - org.openrewrite.gradle.UpdateGradleWrapper:\n      version: latest.release",
    )
    locked = lock_recipe(catalog(doc), "test.Root", provider(tmp_path), set())
    assert locked.documents[0]["recipeList"] == []
    with pytest.raises(ValueError, match="precondition"):
        lock_recipe(
            catalog(
                doc.replace(
                    "org.openrewrite.java.search.UsesType",
                    "org.openrewrite.gradle.search.FindDependency",
                )
            ),
            "test.Root",
            provider(tmp_path),
            set(),
        )


@pytest.mark.parametrize("change", ["cycle", "missing", "malformed", "nonrecipe"])
def test_rejects_corrupt_document_graph(tmp_path, change):
    from refinery_ai.recipes.locking import LockedRecipe, lock_recipe

    data = lock_recipe(catalog(DOCUMENT), "test.Root", provider(tmp_path), set()).model_dump()
    root = data["documents"][0]
    if change == "cycle":
        root["recipeList"] = [root["name"]]
    elif change == "missing":
        root["recipeList"] = ["refinery.locked.missing"]
    elif change == "malformed":
        root["recipeList"] = [{"test.A": {}, "test.B": {}}]
    else:
        root["type"] = "specs.openrewrite.org/v1beta/style"
    with pytest.raises(ValueError):
        LockedRecipe.model_validate(data)


def test_rejects_malformed_source_recipe_list(tmp_path):
    from refinery_ai.recipes.locking import lock_recipe

    with pytest.raises(ValueError, match="recipeList"):
        lock_recipe(
            catalog(DOCUMENT.split("---")[0].replace("  - test.Child", "  invalid: item")),
            "test.Root",
            provider(tmp_path),
            set(),
        )


def test_floating_version_pattern_selects_release_and_preserves_suffix(tmp_path):
    from refinery_ai.recipes.locking import lock_recipe

    doc = DOCUMENT.split("---")[0].replace(
        "  - test.Child",
        """  - org.openrewrite.java.dependencies.AddDependency:
      groupId: other
      artifactId: added
      version: latest.release
      versionPattern: '-jre' """,
    )
    locked = lock_recipe(catalog(doc), "test.Root", provider(tmp_path), set())
    options = locked.documents[0]["recipeList"][0][
        "org.openrewrite.java.dependencies.AddDependency"
    ]
    assert options["version"] == "29.0"
    assert options["versionPattern"] == "-jre"
    assert locked.selections[0]["version"] == "29.0-jre"


def test_catalog_compiled_descriptors_remain_executable_leaves(tmp_path):
    from refinery_ai.recipes.locking import lock_recipe
    from refinery_ai.recipes.sources import RecipeSource

    sources = parse_recipe_yaml(DOCUMENT, "test.yml")
    sources.append(
        RecipeSource(
            recipe="org.openrewrite.java.dependencies.UpgradeDependencyVersion",
            display_name="Upgrade",
            description="Compiled recipe",
            repository="core",
            file_path="descriptor.json",
        )
    )
    locked = lock_recipe(
        RecipeCatalogSession(sources), "test.Root", provider(tmp_path), {("example", "lib")}
    )
    assert (
        locked.documents[1]["recipeList"][0][
            "org.openrewrite.java.dependencies.UpgradeDependencyVersion"
        ]["newVersion"]
        == "3.10.0"
    )
    assert len(locked.documents) == 2


def test_tooling_prerequisite_preserves_conditions_and_plugin_options(tmp_path):
    from refinery_ai.recipes.locking import lock_recipe, tooling_prerequisite

    text = """
type: specs.openrewrite.org/v1beta/recipe
name: test.Root
description: root
preconditions:
  - test.Condition
recipeList:
  - test.Mixed
  - test.Source
---
type: specs.openrewrite.org/v1beta/recipe
name: test.Mixed
description: mixed
preconditions:
  - org.openrewrite.java.search.UsesType:
      fullyQualifiedTypeName: example.Type
recipeList:
  - org.openrewrite.maven.UpgradePluginVersion:
      groupId: example
      artifactId: plugin
      newVersion: '3.10.0'
      versionPattern: '-jre'
      addVersionIfMissing: true
  - org.openrewrite.java.ChangeType:
      oldFullyQualifiedTypeName: example.Before
      newFullyQualifiedTypeName: example.After
---
type: specs.openrewrite.org/v1beta/recipe
name: test.Source
description: source
recipeList:
  - org.openrewrite.java.RemoveUnusedImports
---
type: specs.openrewrite.org/v1beta/recipe
name: test.Condition
description: condition
recipeList:
  - org.openrewrite.java.search.UsesType:
      fullyQualifiedTypeName: example.Other
"""
    original = lock_recipe(catalog(text), "test.Root", provider(tmp_path), set())
    before = original.model_dump()
    tooling = tooling_prerequisite(original)
    assert tooling is not None
    assert tooling.original_recipe == "refinery.PrepareJavaTooling"
    assert tooling.active_recipe != original.active_recipe
    by_name = {doc["name"]: doc for doc in tooling.documents}
    root = by_name[tooling.active_recipe]
    assert len(root["recipeList"]) == 1
    child = by_name[root["recipeList"][0]]
    assert child["preconditions"] == [
        {"org.openrewrite.java.search.UsesType": {"fullyQualifiedTypeName": "example.Type"}}
    ]
    assert child["recipeList"] == [
        {
            "org.openrewrite.maven.UpgradePluginVersion": {
                "groupId": "example",
                "artifactId": "plugin",
                "newVersion": "3.10.0",
                "versionPattern": "-jre",
                "addVersionIfMissing": True,
            }
        }
    ]
    condition = by_name[root["preconditions"][0]]
    assert condition["recipeList"] == [
        {"org.openrewrite.java.search.UsesType": {"fullyQualifiedTypeName": "example.Other"}}
    ]
    assert len(tooling.documents) == 3
    assert original.model_dump() == before


def test_tooling_prerequisite_returns_none_without_plugin_work(tmp_path):
    from refinery_ai.recipes.locking import lock_recipe, tooling_prerequisite

    assert (
        tooling_prerequisite(lock_recipe(catalog(DOCUMENT), "test.Root", provider(tmp_path), set()))
        is None
    )


@pytest.mark.parametrize(
    "options",
    [
        {"gradleVersion": "8.x"},
        {"groupId": "../bad", "artifactId": "lib", "newVersion": "1.0"},
        {"groupId": "good", "artifactId": "lib", "newVersion": "1.0", "versionPattern": ".*"},
    ],
)
def test_lock_rejects_unsupported_version_options(options):
    from refinery_ai.recipes.locking import LockedRecipe

    with pytest.raises(ValueError):
        LockedRecipe(
            original_recipe="test.Root",
            active_recipe="refinery.locked.root",
            documents=[
                {
                    "type": "specs.openrewrite.org/v1beta/recipe",
                    "name": "refinery.locked.root",
                    "recipeList": [{"test.Operation": options}],
                }
            ],
            selections=[],
        )


def test_tooling_keeps_full_shared_precondition_tree_separate_from_pruned_execution(tmp_path):
    from refinery_ai.recipes.locking import LockedRecipe, lock_recipe, tooling_prerequisite

    original = lock_recipe(
        catalog(
            DOCUMENT.replace(
                "org.openrewrite.java.dependencies.UpgradeDependencyVersion",
                "org.openrewrite.maven.UpgradePluginVersion",
            )
        ),
        "test.Root",
        provider(tmp_path),
        {("example", "lib")},
    )
    data = original.model_dump()
    data["documents"][0]["preconditions"] = [data["documents"][1]["name"]]
    tooling = tooling_prerequisite(LockedRecipe.model_validate(data))
    assert tooling is not None
    docs = {doc["name"]: doc for doc in tooling.documents}
    root = docs[tooling.active_recipe]
    condition = docs[root["preconditions"][0]]
    execution = docs[root["recipeList"][0]]
    assert len(condition["recipeList"]) == 2
    assert len(execution["recipeList"]) == 1
    assert condition["name"] != execution["name"]
    assert "org.openrewrite.java.dependencies.AddDependency" in condition["recipeList"][1]


def test_bouncycastle_literal_plus_source_coordinate_can_be_unmatched(tmp_path):
    from refinery_ai.recipes.locking import lock_recipe

    text = """
type: specs.openrewrite.org/v1beta/recipe
name: test.BouncyCastle
description: Migrate legacy BouncyCastle artifacts
recipeList:
  - org.openrewrite.java.dependencies.ChangeDependency:
      oldGroupId: org.bouncycastle
      oldArtifactId: bcprov-jdk15+
      newArtifactId: bcprov-jdk18on
      newVersion: latest.release
"""
    skipped = lock_recipe(catalog(text), "test.BouncyCastle", provider(tmp_path), set())
    assert skipped.documents[0]["recipeList"] == []
    matched = lock_recipe(
        catalog(text),
        "test.BouncyCastle",
        provider(tmp_path),
        {("org.bouncycastle", "bcprov-jdk15+")},
    )
    options = matched.documents[0]["recipeList"][0][
        "org.openrewrite.java.dependencies.ChangeDependency"
    ]
    assert options["oldArtifactId"] == "bcprov-jdk15+"
    assert options["newArtifactId"] == "bcprov-jdk18on"
    assert options["newVersion"] == "4.0.0"


def test_lock_rejects_invalid_member_hidden_by_source_normalization(tmp_path):
    from refinery_ai.recipes.locking import lock_recipe

    text = DOCUMENT.split("---")[0].replace("  - test.Child", "  - valid.Recipe\n  - 123")
    with pytest.raises(ValueError, match="Malformed recipe invocation"):
        lock_recipe(catalog(text), "test.Root", provider(tmp_path), set())


def test_raw_preconditions_are_authoritative(tmp_path):
    from refinery_ai.recipes.locking import lock_recipe
    from refinery_ai.recipes.sources import RecipeSource

    source = RecipeSource(
        recipe="test.Raw",
        display_name="Raw",
        description="Raw",
        repository="test",
        file_path="test.yml",
        definition={
            "type": "specs.openrewrite.org/v1beta/recipe",
            "name": "test.Raw",
            "recipeList": ["valid.Recipe"],
            "preconditions": [123],
        },
    )
    with pytest.raises(ValueError, match="Malformed recipe invocation"):
        lock_recipe(RecipeCatalogSession([source]), "test.Raw", provider(tmp_path), set())


def test_raw_precondition_composite_is_frozen_despite_empty_normalized_field(tmp_path):
    from refinery_ai.recipes.locking import lock_recipe
    from refinery_ai.recipes.sources import RecipeSource

    source = RecipeSource(
        recipe="test.Raw",
        display_name="Raw",
        description="Raw",
        repository="test",
        file_path="test.yml",
        definition={
            "type": "specs.openrewrite.org/v1beta/recipe",
            "name": "test.Raw",
            "recipeList": ["valid.Recipe"],
            "preconditions": ["test.Condition"],
        },
    )
    condition = RecipeSource(
        recipe="test.Condition",
        display_name="Condition",
        description="Condition",
        repository="test",
        file_path="test.yml",
        recipe_list=["valid.Search"],
    )
    locked = lock_recipe(
        RecipeCatalogSession([source, condition]), "test.Raw", provider(tmp_path), set()
    )
    assert len(locked.documents) == 2
    assert locked.documents[0]["recipeList"] == ["valid.Recipe"]
    assert locked.documents[0]["preconditions"] == [locked.documents[1]["name"]]
