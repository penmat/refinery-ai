import pytest

from refinery_ai.models import BuildSystem, DiscoverySnapshot, VerificationResult
from refinery_ai.openrewrite import OpenRewriteAdapter


@pytest.mark.parametrize(
    "apply,exit_code,changed", [(False, 0, False), (True, 1, False), (True, 0, True)]
)
@pytest.mark.parametrize(
    "flag,module,function",
    [
        ("migrateLegacyGoogleSso", "oauth2_support", "prepare_oauth2_edits"),
        (
            "preserveLegacyHibernateSequence",
            "hibernate_sequence_support",
            "prepare_hibernate_sequence_edits",
        ),
    ],
)
def test_saved_source_conversion_applies_only_after_successful_boot_rewrite(
    tmp_path, monkeypatch, apply, exit_code, changed, flag, module, function
):
    import importlib

    import refinery_ai.openrewrite as rewrite

    path = tmp_path / "Security.java"
    path.write_text("original authentication")
    calls = []

    def prepare(root):
        calls.append(path.read_text())
        return {path: "preserved authentication"}

    monkeypatch.setattr(importlib.import_module("refinery_ai." + module), function, prepare)

    def verify(*args, **kwargs):
        assert calls == ["original authentication"]
        assert path.read_text() == "original authentication"
        return VerificationResult(command=["mvn"], exit_code=exit_code, duration_seconds=0)

    monkeypatch.setattr(rewrite, "verify", verify)
    result = OpenRewriteAdapter(frozenset({"refinery.UpgradeSpringBoot"})).run(
        DiscoverySnapshot(repository=tmp_path, build_system=BuildSystem.MAVEN),
        "refinery.UpgradeSpringBoot",
        apply=apply,
        options={
            "groupId": "org.springframework.boot",
            "artifactId": "spring-boot-starter-parent",
            "newVersion": "3.5.16",
            "migrateJakarta": True,
            flag: True,
        },
    )
    assert result.exit_code == exit_code
    assert path.read_text() == (
        "preserved authentication" if changed else "original authentication"
    )


def test_unsupported_authentication_rejects_before_rewrite(tmp_path, monkeypatch):
    import refinery_ai.oauth2_support as oauth
    import refinery_ai.openrewrite as rewrite

    def prepare(root):
        raise ValueError("Unsupported authentication")

    monkeypatch.setattr(oauth, "prepare_oauth2_edits", prepare)
    monkeypatch.setattr(rewrite, "verify", lambda *a, **k: pytest.fail("must not run rewrite"))
    with pytest.raises(ValueError, match="Unsupported authentication"):
        OpenRewriteAdapter(frozenset({"refinery.UpgradeSpringBoot"})).run(
            DiscoverySnapshot(repository=tmp_path, build_system=BuildSystem.MAVEN),
            "refinery.UpgradeSpringBoot",
            apply=True,
            options={
                "groupId": "org.springframework.boot",
                "artifactId": "spring-boot-starter-parent",
                "newVersion": "3.5.16",
                "migrateJakarta": True,
                "migrateLegacyGoogleSso": True,
            },
        )
