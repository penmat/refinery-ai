from unittest.mock import Mock

import pytest

from refinery_ai.discovery import discover
from refinery_ai.modernization.transformations import recipe_entries


def test_security_dialect_uses_exact_destination_bom_version(tmp_path):
    from refinery_ai.modernization.boot_companions import companion_options

    (tmp_path / "pom.xml").write_text("""<project><modelVersion>4.0.0</modelVersion>
    <parent><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-parent</artifactId><version>2.7.18</version></parent>
    <dependencies><dependency><groupId>org.thymeleaf.extras</groupId>
    <artifactId>thymeleaf-extras-springsecurity5</artifactId><version>3.0.5.RELEASE</version>
    </dependency></dependencies></project>""")
    versions = Mock()
    versions.managed_versions.return_value = {
        ("org.thymeleaf.extras", "thymeleaf-extras-springsecurity6"): "3.1.5.RELEASE"
    }
    result = companion_options(discover(tmp_path), "3.5.16", versions)
    assert result == {"thymeleafSecurityVersion": "3.1.5.RELEASE"}
    versions.managed_versions.assert_called_once_with(
        "org.springframework.boot", "spring-boot-dependencies", "3.5.16"
    )
    options = {
        "groupId": "org.springframework.boot",
        "artifactId": "spring-boot-starter-parent",
        "newVersion": "3.5.16",
        "migrateJakarta": True,
        **result,
    }
    entries = recipe_entries("refinery.UpgradeSpringBoot", options)
    changes = [
        e["org.openrewrite.maven.ChangeDependencyGroupIdAndArtifactId"]
        for e in entries
        if "org.openrewrite.maven.ChangeDependencyGroupIdAndArtifactId" in e
    ]
    assert changes == [
        {
            "oldGroupId": "org.thymeleaf.extras",
            "oldArtifactId": "thymeleaf-extras-springsecurity5",
            "newArtifactId": "thymeleaf-extras-springsecurity6",
            "newVersion": "3.1.5.RELEASE",
            "overrideManagedVersion": False,
        }
    ]
    assert (
        "thymeleafSecurityVersion" not in entries[0]["org.openrewrite.maven.UpgradeParentVersion"]
    )


def test_unknown_companion_version_does_not_guess(tmp_path):
    from refinery_ai.modernization.boot_companions import companion_options

    write_pom(
        tmp_path,
        "<dependencies>"
        + dependency("org.thymeleaf.extras", "thymeleaf-extras-springsecurity5", "3.0.5.RELEASE")
        + "</dependencies>",
    )
    snapshot = discover(tmp_path)
    versions = Mock()
    versions.managed_versions.return_value = {}
    with pytest.raises(ValueError, match="destination BOM"):
        companion_options(snapshot, "3.5.16", versions)
    assert companion_options(snapshot, "2.7.18", versions) == {}


def test_saved_boot_wrapper_without_companion_options_stays_unchanged():
    entries = recipe_entries(
        "refinery.UpgradeSpringBoot",
        {
            "groupId": "org.springframework.boot",
            "artifactId": "spring-boot-starter-parent",
            "newVersion": "3.5.16",
            "migrateJakarta": False,
        },
    )
    assert len(entries) == 1


def test_mybatis_boot35_compatibility_is_pinned_from_metadata(tmp_path):
    from refinery_ai.modernization.boot_companions import companion_options

    mybatis_pom(tmp_path, "2.2.2")
    snapshot = discover(tmp_path)
    versions = Mock()
    versions.candidates.return_value = [
        Mock(version=v) for v in ("3.0.4", "3.0.5", "4.0.0", "3.0.6-SNAPSHOT")
    ]
    result = companion_options(snapshot, "3.5.16", versions)
    assert result == {"mybatisVersion": "3.0.5"}
    entries = recipe_entries(
        "refinery.UpgradeSpringBoot",
        {
            "groupId": "org.springframework.boot",
            "artifactId": "spring-boot-starter-parent",
            "newVersion": "3.5.16",
            "migrateJakarta": True,
            **result,
        },
    )
    assert {
        "org.openrewrite.maven.UpgradeDependencyVersion": {
            "groupId": "org.mybatis.spring.boot",
            "artifactId": "mybatis-spring-boot-starter",
            "newVersion": "3.0.5",
        }
    } in entries


def test_legacy_azure_bom_without_active_azure_dependency_can_be_removed(tmp_path):
    from refinery_ai.modernization.boot_companions import companion_options

    (tmp_path / "pom.xml").write_text("""<project><modelVersion>4.0.0</modelVersion>
    <properties><azure.version>2.1.2</azure.version></properties><dependencyManagement><dependencies>
    <dependency><groupId>com.microsoft.azure</groupId><artifactId>azure-spring-boot-bom</artifactId>
    <version>${azure.version}</version><type>pom</type><scope>import</scope></dependency>
    </dependencies></dependencyManagement></project>""")
    assert companion_options(discover(tmp_path), "3.5.16", azure_versions(tmp_path)) == {
        "removeLegacyAzureBom": True
    }
    p = tmp_path / "src/main/java/Example.java"
    p.parent.mkdir(parents=True)
    p.write_text("import com.microsoft.azure.CloudException; class Example {}")
    with pytest.raises(ValueError, match="Azure"):
        companion_options(discover(tmp_path), "3.5.16", azure_versions(tmp_path))


def dependency(group, artifact, version=None):
    pin = f"<version>{version}</version>" if version is not None else ""
    return (
        f"<dependency><groupId>{group}</groupId>"
        f"<artifactId>{artifact}</artifactId>{pin}</dependency>"
    )


def write_pom(root, body, path="pom.xml"):
    path = root / path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"<project><modelVersion>4.0.0</modelVersion>{body}</project>")


def mybatis_pom(root, version, extra=""):
    write_pom(
        root,
        "<dependencies>"
        + dependency("org.mybatis.spring.boot", "mybatis-spring-boot-starter", version)
        + "</dependencies>"
        + extra,
    )


def candidates():
    versions = Mock()
    versions.candidates.return_value = [Mock(version="3.0.5")]
    return versions


@pytest.mark.parametrize("current", ["3.0.5", "3.0.6", "3.0.99"])
def test_compatible_mybatis_is_preserved_without_metadata(tmp_path, current):
    from refinery_ai.modernization.boot_companions import companion_options

    mybatis_pom(tmp_path, current)
    versions = candidates()
    versions.candidates.side_effect = AssertionError("Compatible owners need no metadata")
    assert companion_options(discover(tmp_path), "3.5.16", versions) == {}


@pytest.mark.parametrize(
    "current", ["4.0.0", "1.3.2", "3.1.0", "3.0.6-SNAPSHOT", "${missing}", None]
)
def test_unknown_mybatis_source_does_not_produce_a_compatible_plan(tmp_path, current):
    from refinery_ai.modernization.boot_companions import companion_options

    mybatis_pom(tmp_path, current)
    with pytest.raises(ValueError, match=r"MyBatis|companion"):
        companion_options(discover(tmp_path), "3.5.16", candidates())


@pytest.mark.parametrize("current", ["2.2.2", "2.3.2", "3.0.4"])
def test_older_supported_mybatis_gets_a_compatible_target(tmp_path, current):
    from refinery_ai.modernization.boot_companions import companion_options

    mybatis_pom(tmp_path, current)
    assert companion_options(discover(tmp_path), "3.5.16", candidates()) == {
        "mybatisVersion": "3.0.5"
    }


def reactor(root, child_version="${mybatis.version}", extra="", child_extra=""):
    write_pom(
        root,
        """<groupId>example</groupId><artifactId>parent</artifactId><version>1</version>
    <packaging>pom</packaging><modules><module>middle</module></modules>
    <properties><mybatis.version>${db.version}</mybatis.version><db.version>2.3.2</db.version></properties>
    """
        + extra,
    )
    write_pom(
        root,
        """<parent><groupId>example</groupId><artifactId>parent</artifactId><version>1</version></parent>
    <artifactId>middle</artifactId><modules><module>app</module></modules>""",
        "middle/pom.xml",
    )
    write_pom(
        root,
        """<parent><groupId>example</groupId><artifactId>middle</artifactId><version>1</version></parent>
    <artifactId>app</artifactId><dependencies>"""
        + dependency("org.mybatis.spring.boot", "mybatis-spring-boot-starter", child_version)
        + "</dependencies>"
        + child_extra,
        "middle/app/pom.xml",
    )


def test_xxl_shape_inherits_chained_version_through_local_parents_and_allows_release_profile(
    tmp_path,
):
    from refinery_ai.modernization.boot_companions import companion_options

    reactor(
        tmp_path,
        extra="""<profiles><profile><id>release</id><modules><module>middle</module></modules>
    <properties><maven.deploy.skip>false</maven.deploy.skip></properties></profile></profiles>""",
    )
    assert companion_options(discover(tmp_path), "3.5.16", candidates()) == {
        "mybatisVersion": "3.0.5"
    }


@pytest.mark.parametrize(
    "extra",
    [
        "<profiles><profile><id>different</id><properties><db.version>4.0.0</db.version></properties></profile></profiles>",
        "<profiles><profile><id>different</id><dependencies>"
        + dependency("org.mybatis.spring.boot", "mybatis-spring-boot-starter", "2.3.2")
        + "</dependencies></profile></profiles>",
    ],
)
def test_relevant_profile_overrides_block_companion_planning(tmp_path, extra):
    from refinery_ai.modernization.boot_companions import companion_options

    reactor(tmp_path, extra=extra)
    with pytest.raises(ValueError, match="companion"):
        companion_options(discover(tmp_path), "3.5.16", candidates())


def test_child_profile_override_of_inherited_version_is_ambiguous(tmp_path):
    from refinery_ai.modernization.boot_companions import companion_options

    reactor(
        tmp_path,
        child_extra="<profiles><profile><properties><db.version>4.0.0</db.version></properties></profile></profiles>",
    )
    with pytest.raises(ValueError, match="companion"):
        companion_options(discover(tmp_path), "3.5.16", candidates())


@pytest.mark.parametrize("other", ["2.3.2", "3.0.6"])
def test_duplicate_matching_declarations_are_not_silently_collapsed(tmp_path, other):
    from refinery_ai.modernization.boot_companions import companion_options

    mybatis_pom(tmp_path, "2.3.2")
    text = (
        (tmp_path / "pom.xml")
        .read_text()
        .replace(
            "</dependencies>",
            dependency("org.mybatis.spring.boot", "mybatis-spring-boot-starter", other)
            + "</dependencies>",
        )
    )
    (tmp_path / "pom.xml").write_text(text)
    with pytest.raises(ValueError, match="companion"):
        companion_options(discover(tmp_path), "3.5.16", candidates())


def test_conflicting_module_versions_are_rejected(tmp_path):
    from refinery_ai.modernization.boot_companions import companion_options

    reactor(tmp_path)
    write_pom(
        tmp_path,
        "<dependencies>"
        + dependency("org.mybatis.spring.boot", "mybatis-spring-boot-starter", "3.0.6")
        + "</dependencies>",
        "other/pom.xml",
    )
    with pytest.raises(ValueError, match="companion"):
        companion_options(discover(tmp_path), "3.5.16", candidates())


def test_both_thymeleaf_generations_are_rejected(tmp_path):
    from refinery_ai.modernization.boot_companions import companion_options

    write_pom(
        tmp_path,
        "<dependencies>"
        + dependency("org.thymeleaf", "thymeleaf-spring5", "3.0.15.RELEASE")
        + dependency("org.thymeleaf", "thymeleaf-spring6", "3.1.5.RELEASE")
        + "</dependencies>",
    )
    versions = candidates()
    versions.managed_versions.return_value = {
        ("org.thymeleaf", "thymeleaf-spring6"): "3.1.5.RELEASE"
    }
    with pytest.raises(ValueError, match="companion"):
        companion_options(discover(tmp_path), "3.5.16", versions)


def test_matching_dependency_in_profile_alone_is_rejected(tmp_path):
    from refinery_ai.modernization.boot_companions import companion_options

    write_pom(
        tmp_path,
        "<profiles><profile><dependencies>"
        + dependency("org.mybatis.spring.boot", "mybatis-spring-boot-starter", "2.3.2")
        + "</dependencies></profile></profiles>",
    )
    with pytest.raises(ValueError, match="companion"):
        companion_options(discover(tmp_path), "3.5.16", candidates())


def azure_pom(root, consumer="", extra=""):
    write_pom(
        root,
        """<properties><azure.version>2.1.2</azure.version></properties>
    <dependencyManagement><dependencies><dependency><groupId>com.microsoft.azure</groupId>
    <artifactId>azure-spring-boot-bom</artifactId><version>${azure.version}</version>
    <type>pom</type><scope>import</scope></dependency></dependencies></dependencyManagement>
    <dependencies>"""
        + consumer
        + "</dependencies>"
        + extra,
    )


def azure_versions(root, *, unavailable=None, unresolved=False, boot_owned=True):
    from refinery_ai.modernization.versions import VersionCandidateProvider

    old = (
        """<project><groupId>com.microsoft.azure</groupId><artifactId>azure-spring-boot-bom</artifactId><version>2.1.2</version>
    <properties><starter.version>${project.version}</starter.version></properties>
    <dependencyManagement><dependencies><dependency><groupId>com.microsoft.azure</groupId><artifactId>azure-dependencies-bom</artifactId><version>2.1.0.M2</version><type>pom</type><scope>import</scope></dependency>"""
        + dependency("com.microsoft.azure", "azure-spring-boot-starter", "${starter.version}")
        + "</dependencies></dependencyManagement></project>"
    )
    nested = (
        """<project><groupId>com.microsoft.azure</groupId><artifactId>azure-dependencies-bom</artifactId><version>2.1.0.M2</version><dependencyManagement><dependencies>"""
        + dependency(
            "com.microsoft.rest", "client-runtime", "${unknown}" if unresolved else "1.6.0"
        )
        + dependency("io.micrometer", "micrometer-core", "1.1.1")
        + "</dependencies></dependencyManagement></project>"
    )
    boot = (
        "<project><dependencyManagement><dependencies>"
        + dependency("org.springframework", "spring-core", "6.2.19")
        + (dependency("io.micrometer", "micrometer-core", "1.15.12") if boot_owned else "")
        + "</dependencies></dependencyManagement></project>"
    )
    contents = {
        "azure-spring-boot-bom-2.1.2.pom": old,
        "azure-dependencies-bom-2.1.0.M2.pom": nested,
        "spring-boot-dependencies-3.5.16.pom": boot,
    }

    def fetch(url):
        name = url.rsplit("/", 1)[1]
        if name == unavailable:
            raise OSError("Fixture metadata unavailable")
        return contents[name]

    return VersionCandidateProvider(root / "metadata", fetch=fetch)


@pytest.mark.parametrize(
    "group,artifact",
    [("com.microsoft.rest", "client-runtime"), ("io.micrometer", "micrometer-core")],
)
def test_azure_removal_rejects_non_azure_named_consumers_without_boot_ownership(
    tmp_path, group, artifact
):
    from refinery_ai.modernization.boot_companions import companion_options

    azure_pom(tmp_path, dependency(group, artifact))
    with pytest.raises(ValueError, match="Azure"):
        companion_options(discover(tmp_path), "3.5.16", azure_versions(tmp_path, boot_owned=False))


def test_azure_removal_allows_consumer_owned_by_destination_boot(tmp_path):
    from refinery_ai.modernization.boot_companions import companion_options

    azure_pom(tmp_path, dependency("io.micrometer", "micrometer-core"))
    assert companion_options(discover(tmp_path), "3.5.16", azure_versions(tmp_path)) == {
        "removeLegacyAzureBom": True
    }


@pytest.mark.parametrize(
    "unavailable",
    [
        "azure-spring-boot-bom-2.1.2.pom",
        "azure-dependencies-bom-2.1.0.M2.pom",
        "spring-boot-dependencies-3.5.16.pom",
    ],
)
def test_azure_removal_requires_complete_source_and_destination_metadata(tmp_path, unavailable):
    from refinery_ai.modernization.boot_companions import companion_options

    azure_pom(tmp_path)
    with pytest.raises(ValueError, match="Azure"):
        companion_options(
            discover(tmp_path), "3.5.16", azure_versions(tmp_path, unavailable=unavailable)
        )


def test_azure_removal_rejects_unresolved_nested_managed_version(tmp_path):
    from refinery_ai.modernization.boot_companions import companion_options

    azure_pom(tmp_path)
    with pytest.raises(ValueError, match="Azure"):
        companion_options(discover(tmp_path), "3.5.16", azure_versions(tmp_path, unresolved=True))


def test_azure_removal_allows_unrelated_release_profile(tmp_path):
    from refinery_ai.modernization.boot_companions import companion_options

    azure_pom(
        tmp_path,
        extra="<profiles><profile><id>release</id><properties><skip.deploy>false</skip.deploy></properties></profile></profiles>",
    )
    assert companion_options(discover(tmp_path), "3.5.16", azure_versions(tmp_path)) == {
        "removeLegacyAzureBom": True
    }


def test_unrelated_module_with_external_parent_does_not_block_companions(tmp_path):
    from refinery_ai.modernization.boot_companions import companion_options

    mybatis_pom(tmp_path, "2.3.2", "<modules><module>other</module></modules>")
    write_pom(
        tmp_path,
        """<parent><groupId>org.springframework.boot</groupId>
        <artifactId>spring-boot-starter-parent</artifactId><version>2.7.18</version></parent>
        <artifactId>other</artifactId>""",
        "other/pom.xml",
    )
    assert companion_options(discover(tmp_path), "3.5.16", candidates()) == {
        "mybatisVersion": "3.0.5"
    }


def test_azure_removal_rejects_unresolved_consumer_coordinates(tmp_path):
    from refinery_ai.modernization.boot_companions import companion_options

    azure_pom(tmp_path, dependency("${client.group}", "client-runtime"))
    with pytest.raises(ValueError, match="Azure"):
        companion_options(discover(tmp_path), "3.5.16", azure_versions(tmp_path))


@pytest.mark.parametrize("existing_jaxb", ["", dependency("javax.xml.bind", "jaxb-api")])
def test_legacy_jjwt_restores_javax_jaxb_after_boot_migration(tmp_path, existing_jaxb):
    from refinery_ai.modernization.boot_companions import companion_options

    write_pom(
        tmp_path,
        "<dependencies>"
        + dependency("io.jsonwebtoken", "jjwt", "0.9.1")
        + existing_jaxb
        + "</dependencies>",
    )
    versions = Mock()
    versions.candidates.return_value = [Mock(version=v) for v in ["2.3.0", "2.3.1", "4.0.0"]]
    result = companion_options(discover(tmp_path), "3.5.16", versions)
    assert result == {"legacyJaxbVersion": "2.3.1"}
    versions.candidates.assert_called_once_with("javax.xml.bind", "jaxb-api")
    entries = recipe_entries(
        "refinery.UpgradeSpringBoot",
        {
            "groupId": "org.springframework.boot",
            "artifactId": "spring-boot-starter-parent",
            "newVersion": "3.5.16",
            "migrateJakarta": True,
            **result,
        },
    )
    assert entries[-1] == {
        "org.openrewrite.maven.AddDependency": {
            "groupId": "javax.xml.bind",
            "artifactId": "jaxb-api",
            "version": "2.3.1",
            "onlyIfUsing": "io.jsonwebtoken..*",
            "acceptTransitive": False,
        }
    }


@pytest.mark.parametrize("version", ["0.9.0", "0.11.5", "0.12.6"])
def test_other_jjwt_versions_do_not_get_guessed_legacy_companion(tmp_path, version):
    from refinery_ai.modernization.boot_companions import companion_options

    write_pom(
        tmp_path,
        "<dependencies>" + dependency("io.jsonwebtoken", "jjwt", version) + "</dependencies>",
    )
    versions = Mock()
    assert companion_options(discover(tmp_path), "3.5.16", versions) == {}
    versions.candidates.assert_not_called()


def test_legacy_jjwt_requires_verified_jaxb_metadata(tmp_path):
    from refinery_ai.modernization.boot_companions import companion_options

    write_pom(
        tmp_path,
        "<dependencies>" + dependency("io.jsonwebtoken", "jjwt", "0.9.1") + "</dependencies>",
    )
    versions = Mock()
    versions.candidates.return_value = [Mock(version="4.0.0")]
    with pytest.raises(ValueError, match="JAXB"):
        companion_options(discover(tmp_path), "3.5.16", versions)
    assert companion_options(discover(tmp_path), "2.7.18", versions) == {}


def test_legacy_jjwt_rejects_ambiguous_profile_owner(tmp_path):
    from refinery_ai.modernization.boot_companions import companion_options

    write_pom(
        tmp_path,
        "<properties><jwt.version>0.9.1</jwt.version></properties>"
        "<dependencies>"
        + dependency("io.jsonwebtoken", "jjwt", "${jwt.version}")
        + "</dependencies><profiles><profile><id>other</id><properties>"
        "<jwt.version>0.12.6</jwt.version></properties></profile></profiles>",
    )
    with pytest.raises(ValueError, match="companion"):
        companion_options(discover(tmp_path), "3.5.16", Mock())


@pytest.mark.parametrize("version", ["2.3.0", "4.0.0", "2.3.x"])
def test_saved_legacy_jaxb_option_rejects_unverified_versions(version):
    with pytest.raises(ValueError, match=r"JAXB|version"):
        recipe_entries(
            "refinery.UpgradeSpringBoot",
            {
                "groupId": "org.springframework.boot",
                "artifactId": "spring-boot-starter-parent",
                "newVersion": "3.5.16",
                "migrateJakarta": True,
                "legacyJaxbVersion": version,
            },
        )


@pytest.mark.parametrize(
    "jaxb",
    [
        dependency("javax.xml.bind", "jaxb-api", "2.2.12"),
        dependency("javax.xml.bind", "jaxb-api", "2.3.1").replace(
            "</dependency>", "<scope>test</scope></dependency>"
        ),
        dependency("javax.xml.bind", "jaxb-api", "2.3.1").replace(
            "</dependency>", "<scope>provided</scope></dependency>"
        ),
        dependency("javax.xml.bind", "jaxb-api", "2.3.1").replace(
            "</dependency>", "<type>pom</type></dependency>"
        ),
    ],
)
def test_legacy_jjwt_rejects_conflicting_existing_jaxb(tmp_path, jaxb):
    from refinery_ai.modernization.boot_companions import companion_options

    write_pom(
        tmp_path,
        "<dependencies>"
        + dependency("io.jsonwebtoken", "jjwt", "0.9.1")
        + jaxb
        + "</dependencies>",
    )
    versions = Mock()
    versions.candidates.return_value = [Mock(version="2.3.1")]
    with pytest.raises(ValueError, match="JAXB"):
        companion_options(discover(tmp_path), "3.5.16", versions)
