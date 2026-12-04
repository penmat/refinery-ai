from pathlib import Path
from unittest.mock import Mock

import pytest

from refinery_ai.discovery import discover
from refinery_ai.documentation_java import tokens
from refinery_ai.modernization.boot_companions import companion_options
from refinery_ai.modernization.transformations import recipe_entries

FIXTURE = Path(__file__).parent / "fixtures/zfile-webdav"
BASE = Path("src/main/java/im/zhaojun/zfile")
CONFIG = BASE / "config/SaTokenConfigure.java"
PATHS = {
    "SaTokenConfigure.java": "config/SaTokenConfigure.java",
    "WebDavConfiguration.java": "config/webdav/WebDavConfiguration.java",
    "MiltonConfiguration.java": "config/webdav/MiltonConfiguration.java",
    "ZFileConstant.java": "model/constant/ZFileConstant.java",
}


def project(root, legacy=False):
    artifact, version = (
        ("sa-token-spring-boot-starter", "1.26.0")
        if legacy
        else ("sa-token-spring-boot3-starter", "1.46.0")
    )
    (root / "pom.xml").write_text(
        f"<project><modelVersion>4.0.0</modelVersion><dependencies><dependency><groupId>cn.dev33</groupId><artifactId>{artifact}</artifactId><version>{version}</version></dependency></dependencies></project>"
    )
    for name, relative in PATHS.items():
        path = root / BASE / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text((FIXTURE / name).read_text())
    if legacy:
        (root / CONFIG).write_text((FIXTURE / "SaTokenConfigure.legacy.java").read_text())
    return root


def prepare(root, **kwargs):
    from refinery_ai.legacy_webdav_support import prepare_legacy_webdav_edits

    return prepare_legacy_webdav_edits(root, **kwargs)


def options():
    return dict(
        groupId="org.springframework.boot",
        artifactId="spring-boot-starter-parent",
        newVersion="3.5.16",
        migrateJakarta=True,
        saTokenVersion="1.46.0",
        preserveLegacyWebDavMethods=True,
    )


@pytest.mark.parametrize("legacy", [False, True])
def test_exact_proven_scoped_policy_and_admin_rule(tmp_path, legacy):
    project(tmp_path, legacy)
    before = (tmp_path / CONFIG).read_text()
    changes = prepare(tmp_path)
    assert set(changes) == {tmp_path / CONFIG}
    assert tokens(changes[tmp_path / CONFIG]) == tokens(
        (FIXTURE / "SaTokenConfigure.target.java").read_text()
    )
    assert (tmp_path / CONFIG).read_text() == before
    for path, source in changes.items():
        path.write_text(source)
    assert prepare(tmp_path) == {}


@pytest.mark.parametrize(
    "case", ["admin", "route", "constant", "custom_policy", "version", "profile", "duplicate"]
)
def test_unknown_policy_or_dependency_owner_rejected(tmp_path, case):
    project(tmp_path)
    path = tmp_path / CONFIG
    if case == "admin":
        path.write_text(path.read_text().replace('"/admin/**"', '"/different/**"'))
    elif case == "route":
        path = tmp_path / BASE / PATHS["WebDavConfiguration.java"]
        path.write_text(path.read_text().replace('"/*"', '"/**"'))
    elif case == "constant":
        path = tmp_path / BASE / PATHS["ZFileConstant.java"]
        path.write_text(path.read_text().replace('"/webdav"', '"/"'))
    elif case == "custom_policy":
        (tmp_path / BASE / "Other.java").write_text(
            "class Other { void x() { SaFirewallStrategy.instance.checkHooks.clear(); } }"
        )
    else:
        path = tmp_path / "pom.xml"
        source = path.read_text()
        if case == "version":
            source = source.replace("1.46.0", "1.47.0")
        elif case == "profile":
            source = source.replace(
                "</project>", "<profiles><profile><id>custom</id></profile></profiles></project>"
            )
        else:
            source = source.replace(
                "</dependencies>",
                source[
                    source.index("<dependency>") : source.index("</dependency>")
                    + len("</dependency>")
                ]
                + "</dependencies>",
            )
        path.write_text(source)
    with pytest.raises(ValueError, match="WebDAV"):
        prepare(tmp_path)


def test_old_starter_after_rewrite_cannot_publish_typed_hook(tmp_path):
    project(tmp_path, True)
    with pytest.raises(ValueError, match="WebDAV"):
        prepare(tmp_path, after_rewrite=True)


def test_normal_companion_selection_freezes_verified_api(tmp_path):
    project(tmp_path, True)
    versions = Mock()
    versions.candidates.return_value = [Mock(version="1.46.0")]
    assert companion_options(discover(tmp_path), "3.5.16", versions) == {
        "saTokenVersion": "1.46.0",
        "preserveLegacyWebDavMethods": True,
    }
    versions.candidates.assert_called_once_with("cn.dev33", "sa-token-spring-boot3-starter")
    versions.candidates.return_value = []
    with pytest.raises(ValueError, match="SaToken"):
        companion_options(discover(tmp_path), "3.5.16", versions)


def test_saved_wrapper_changes_starter_and_pins_existing_boot3_starter():
    entries = recipe_entries("refinery.UpgradeSpringBoot", options())
    assert {
        "org.openrewrite.maven.ChangeDependencyGroupIdAndArtifactId": {
            "oldGroupId": "cn.dev33",
            "oldArtifactId": "sa-token-spring-boot-starter",
            "newArtifactId": "sa-token-spring-boot3-starter",
            "newVersion": "1.46.0",
            "overrideManagedVersion": True,
        }
    } in entries
    assert {
        "org.openrewrite.maven.UpgradeDependencyVersion": {
            "groupId": "cn.dev33",
            "artifactId": "sa-token-spring-boot3-starter",
            "newVersion": "1.46.0",
        }
    } in entries


def test_source_dispatch_obeys_saved_option_and_post_rewrite_guard(tmp_path):
    from refinery_ai.boot_source_support import prepare_boot_source_edits

    project(tmp_path, True)
    assert prepare_boot_source_edits(tmp_path, {}) == {}
    assert prepare_boot_source_edits(tmp_path, options())
    with pytest.raises(ValueError, match="WebDAV"):
        prepare_boot_source_edits(tmp_path, options(), after_rewrite=True)


@pytest.mark.parametrize(
    "change",
    [
        {"saTokenVersion": "1.47.0"},
        {"preserveLegacyWebDavMethods": False},
        {"newVersion": "3.4.9"},
        {"saTokenVersion": None},
        {"preserveLegacyWebDavMethods": None},
    ],
)
def test_unverified_or_partial_saved_webdav_options_rejected(change):
    payload = options()
    for key, value in change.items():
        if value is None:
            payload.pop(key)
        else:
            payload[key] = value
    with pytest.raises(ValueError):
        recipe_entries("refinery.UpgradeSpringBoot", payload)


def test_comment_preservation_and_foreign_prefix_assignment_guard(tmp_path):
    project(tmp_path)
    path = tmp_path / CONFIG
    path.write_text(
        path.read_text().replace("// 如果", "// keep custom comment\n                // 如果")
    )
    assert "// keep custom comment" in prepare(tmp_path)[path]
    (tmp_path / BASE / "Other.java").write_text(
        'class Other { void mutate() { ZFileConstant.WEB_DAV_PREFIX = "/"; } }'
    )
    with pytest.raises(ValueError, match="WebDAV"):
        prepare(tmp_path)


def test_full_java_pattern_binding_preserves_milton_and_normal_plan(tmp_path):
    project(tmp_path, True)
    milton = tmp_path / BASE / PATHS["MiltonConfiguration.java"]
    original = (FIXTURE / "MiltonConfiguration.pattern.java").read_bytes()
    milton.write_bytes(original)
    changes = prepare(tmp_path)
    assert set(changes) == {tmp_path / CONFIG}
    assert tokens(changes[tmp_path / CONFIG]) == tokens(
        (FIXTURE / "SaTokenConfigure.target.java").read_text()
    )
    versions = Mock()
    versions.candidates.return_value = [Mock(version="1.46.0")]
    assert companion_options(discover(tmp_path), "3.5.16", versions) == {
        "saTokenVersion": "1.46.0",
        "preserveLegacyWebDavMethods": True,
    }
    assert milton.read_bytes() == original
    milton.write_text(
        milton.read_text().replace(
            "builder.setSecurityManager(securityManager)", "builder.setSecurityManager(null)"
        )
    )
    with pytest.raises(ValueError, match="WebDAV"):
        prepare(tmp_path)
