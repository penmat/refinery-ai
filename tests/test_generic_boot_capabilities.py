"""Independent library-shaped fixtures for migration planning and retirement."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from refinery_ai.discovery import discover
from refinery_ai.modernization.boot_companions import companion_options
from refinery_ai.modernization.transformations import recipe_entries


def application(root, dependencies="", source="", relative="src/main/java/example/Policy.java"):
    (root / "pom.xml").write_text(
        "<project><modelVersion>4.0.0</modelVersion><parent>"
        "<groupId>org.springframework.boot</groupId>"
        "<artifactId>spring-boot-starter-parent</artifactId><version>2.7.18</version>"
        "</parent><dependencies>" + dependencies + "</dependencies></project>"
    )
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)
    return path


def dependency(group, artifact, version):
    return (
        f"<dependency><groupId>{group}</groupId><artifactId>{artifact}</artifactId>"
        f"<version>{version}</version></dependency>"
    )


def options(**extras):
    return dict(
        groupId="org.springframework.boot",
        artifactId="spring-boot-starter-parent",
        newVersion="3.5.16",
        migrateJakarta=True,
        **extras,
    )


@pytest.mark.parametrize(
    "retired",
    [
        {"h2Version": "2.3.232", "preserveLegacyH2Keywords": True, "deferLegacyDriveContext": True},
        {"saTokenVersion": "1.46.0", "preserveLegacyWebDavMethods": True},
    ],
)
def test_retired_saved_options_require_explicit_replanning(retired, tmp_path):
    from refinery_ai.boot_source_support import prepare_boot_source_edits

    for invoke in (
        lambda: recipe_entries("refinery.UpgradeSpringBoot", options(**retired)),
        lambda: prepare_boot_source_edits(tmp_path, options(**retired)),
    ):
        with pytest.raises(ValueError, match=r"[Rr]eplan"):
            invoke()


@pytest.mark.parametrize(
    "relative",
    ["src/main/java/harbor/AccessGate.java", "services/archive/src/main/java/other/Routes.java"],
)
def test_custom_webdav_policy_becomes_a_gap_without_source_edits(tmp_path, relative):
    from refinery_ai.modernization.boot_capabilities import discover_boot_gaps

    path = application(
        tmp_path,
        dependency("cn.dev33", "sa-token-spring-boot-starter", "1.34.0"),
        "import cn.dev33.satoken.filter.SaServletFilter;\n"
        'class AccessGate { String route = "/archives/**"; }',
        relative,
    )
    before = path.read_bytes()
    gaps = discover_boot_gaps(discover(tmp_path), "3.5.16")
    assert any(g.capability == "webdav-policy" and relative in g.files for g in gaps)
    assert companion_options(discover(tmp_path), "3.5.16", Mock()) == {}
    assert path.read_bytes() == before


def test_unknown_h2_schema_remains_explicitly_unverified(tmp_path):
    from refinery_ai.modernization.boot_capabilities import discover_boot_gaps

    application(tmp_path, dependency("com.h2database", "h2", "1.4.200"))
    config = tmp_path / "src/main/resources/application.properties"
    config.parent.mkdir(parents=True)
    config.write_text("spring.datasource.url=${DATABASE_URL}\n")
    gaps = discover_boot_gaps(discover(tmp_path), "3.5.16")
    assert [g.capability for g in gaps] == ["h2-schema"]
    assert "src/main/resources/application.properties" in gaps[0].files
    assert not gaps[0].required_checks
    assert companion_options(discover(tmp_path), "3.5.16", Mock()) == {}
    assert config.read_text() == "spring.datasource.url=${DATABASE_URL}\n"


def test_custom_oauth_provider_is_a_typed_gap(tmp_path):
    from refinery_ai.oauth2_support import prepare_oauth2_edits

    application(
        tmp_path,
        dependency(
            "org.springframework.security.oauth.boot",
            "spring-security-oauth2-autoconfigure",
            "2.1.3.RELEASE",
        ),
    )
    config = tmp_path / "src/main/resources/application.yml"
    config.parent.mkdir(parents=True)
    config.write_text(
        "security:\n  oauth2:\n    client:\n      userAuthorizationUri: https://login.example/authorize\n"
    )
    with pytest.raises(ValueError) as raised:
        prepare_oauth2_edits(tmp_path)
    assert getattr(raised.value, "capability", None) == "oauth2-policy"


def test_custom_sequence_allocation_is_a_typed_gap(tmp_path):
    from test_hibernate_sequence_support import project

    from refinery_ai.hibernate_sequence_support import prepare_hibernate_sequence_edits

    _, sql, _ = project(tmp_path)
    sql.write_text(sql.read_text() + "ALTER SEQUENCE hibernate_sequence INCREMENT BY 17;")
    with pytest.raises(ValueError) as raised:
        prepare_hibernate_sequence_edits(tmp_path)
    assert getattr(raised.value, "capability", None) == "hibernate-identifiers"


def test_source_escape_is_not_a_capability_gap(tmp_path):
    from test_hibernate_sequence_support import project

    from refinery_ai.hibernate_sequence_support import prepare_hibernate_sequence_edits

    java, _, _ = project(tmp_path)
    java.unlink()
    java.symlink_to(Path(__file__))
    with pytest.raises(ValueError) as raised:
        prepare_hibernate_sequence_edits(tmp_path)
    assert getattr(raised.value, "capability", None) is None


def test_policy_gap_is_attached_to_framework_step_without_blocking_plan(tmp_path):
    from test_modernization_resolver import evidence

    from refinery_ai.config import Settings
    from refinery_ai.modernization.resolver import DestinationChoices, resolve_intent
    from refinery_ai.recipes.catalog import RecipeCatalogSession
    from refinery_ai.recipes.sources import RecipeSource

    application(
        tmp_path,
        dependency("cn.dev33", "sa-token-spring-boot-starter", "1.34.0"),
        "import cn.dev33.satoken.filter.SaServletFilter; class ArchivePolicy {}",
    )
    observed = evidence(tmp_path)
    observed.snapshot = discover(tmp_path)
    observed.snapshot.java_version = "17"
    observed.module_versions["."]["spring_boot"] = "2.7.18"
    observed.owners = {
        "org.springframework.boot:spring-boot-starter-parent": {
            "version": "2.7.18",
            "kind": "parent",
        }
    }
    planner = Mock()
    planner.resolve.return_value = DestinationChoices(
        spring_boot_version="3.5.16", rationale="Upgrade"
    )
    catalog = RecipeCatalogSession(
        [
            RecipeSource(
                recipe="refinery.UpgradeSpringBoot",
                display_name="Pinned Boot",
                description="Upgrade",
                repository="refinery",
                file_path="modernization/transformations.py",
                artifact="org.openrewrite.recipe:rewrite-migrate-java:3.42.1",
            )
        ]
    )
    result = resolve_intent(
        tmp_path, 17, "recommended", Settings(), planner=planner, evidence=observed, catalog=catalog
    )
    assert not result.blocked_reasons
    step = next(o for o in result.objectives if o.id == "spring-boot").transformations[0]
    assert step.migration_contract is not None
    assert any(g.capability == "webdav-policy" for g in step.migration_contract.gaps)


def test_custom_documentation_dsl_is_a_typed_gap(tmp_path):
    from test_modernization_documentation import plan, project

    observed = project(tmp_path)
    source = tmp_path / "src/main/java/catalog/ApiDescription.java"
    source.parent.mkdir(parents=True)
    source.write_text(
        "import springfox.documentation.spring.web.plugins.Docket;\n"
        "class ApiDescription { Docket configure() { return customPolicy(); } }"
    )
    with pytest.raises(ValueError) as raised:
        plan(tmp_path, observed)
    assert getattr(raised.value, "capability", None) == "api-documentation"


def test_unknown_identifier_mapping_is_not_silently_ignored(tmp_path):
    from refinery_ai.modernization.boot_capabilities import discover_boot_gaps

    application(
        tmp_path,
        dependency("org.springframework.boot", "spring-boot-starter-data-jpa", "2.7.18"),
        "import javax.persistence.*; @Entity class Shipment {"
        "@Id @GeneratedValue(strategy=GenerationType.AUTO) Long trackingId; }",
    )
    assert any(
        g.capability == "hibernate-identifiers"
        for g in discover_boot_gaps(discover(tmp_path), "3.5.16")
    )


def test_historical_retired_transformation_can_still_be_deserialized():
    from refinery_ai.modernization.models import TransformationSpec

    saved = {
        "recipe": "refinery.UpgradeSpringBoot",
        "artifact": "org.openrewrite.recipe:rewrite-migrate-java:3.42.1",
        "options": options(
            h2Version="2.3.232", preserveLegacyH2Keywords=True, deferLegacyDriveContext=True
        ),
    }
    assert TransformationSpec.model_validate(saved).model_dump(exclude_unset=True) == saved


def test_renamed_multiple_entities_preserve_the_shared_sequence_contract(tmp_path):
    from test_hibernate_sequence_support import project

    from refinery_ai.hibernate_sequence_support import prepare_hibernate_sequence_edits

    java, sql, config = project(tmp_path)
    java.unlink()
    for class_name, table, field in [
        ("Parcel", "parcels", "trackingId"),
        ("Container", "containers", "containerNumber"),
    ]:
        path = tmp_path / f"src/main/java/warehouse/domain/{class_name}.java"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "package warehouse.domain;\nimport javax.persistence.*;\n"
            f'@Entity @Table(name="{table}") class {class_name} {{\n'
            f"@Id @GeneratedValue(strategy=GenerationType.AUTO) private Long {field}; }}"
        )
    sql.write_text(
        "CREATE SEQUENCE hibernate_sequence;\n"
        "CREATE TABLE parcels (tracking_id BIGINT PRIMARY KEY);\n"
        "CREATE TABLE containers (container_number BIGINT PRIMARY KEY);"
    )
    edits = prepare_hibernate_sequence_edits(tmp_path)
    assert set(edits) == {config}
    assert "hibernate.id.db_structure_naming_strategy: single" in edits[config]


def test_independent_oauth_policy_and_extractors_are_preserved(tmp_path):
    from refinery_ai.oauth2_support import prepare_oauth2_edits

    security = application(
        tmp_path,
        dependency(
            "org.springframework.security.oauth.boot",
            "spring-security-oauth2-autoconfigure",
            "2.1.3.RELEASE",
        ),
        """package harbor.security;
import org.springframework.boot.autoconfigure.security.oauth2.client.EnableOAuth2Sso;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.web.SecurityFilterChain;
@EnableOAuth2Sso
public class HarborAccess {
 public SecurityFilterChain securityFilterChain(HttpSecurity http) throws Exception {
   http.authorizeRequests().antMatchers("/welcome", "/health").permitAll()
       .antMatchers("/manifest/**").hasRole("OPERATOR").anyRequest().authenticated()
       .and().logout().logoutSuccessUrl("/welcome");
   return http.build();
 }
}
""",
        "src/main/java/harbor/security/HarborAccess.java",
    )
    config = tmp_path / "src/main/resources/application.yml"
    config.parent.mkdir(parents=True)
    config.write_text("""security:
  oauth2:
    client:
      clientId: ${HARBOR_CLIENT}
      clientSecret: ${HARBOR_SECRET}
      userAuthorizationUri: https://accounts.google.com/o/oauth2/auth
      accessTokenUri: https://www.googleapis.com/oauth2/v3/token
      scope: openid,profile,email
      tokenName: oauth_token
      authenticationScheme: query
      clientAuthenticationScheme: form
    resource:
      userInfoUri: https://www.googleapis.com/userinfo/v2/me
      preferTokenInfo: false
""")
    extractors = []
    for cls, interface, method, typ, body in [
        (
            "PortIdentity",
            "PrincipalExtractor",
            "extractPrincipal",
            "Object",
            'return input.get("sub");',
        ),
        (
            "PortRoles",
            "AuthoritiesExtractor",
            "extractAuthorities",
            "List",
            'return rolesFor(input.get("email"));',
        ),
    ]:
        path = tmp_path / f"src/main/java/harbor/adapters/{cls}.java"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"""package harbor.adapters;
import org.springframework.boot.autoconfigure.security.oauth2.resource.{interface};
import org.springframework.stereotype.Component;
import java.util.*;
@Component public class {cls} implements {interface} {{
 @Override public {typ} {method}(Map input) {{ {body} }}
}}
""")
        extractors.append((path, body))
    changes = prepare_oauth2_edits(tmp_path)
    assert '.requestMatchers("/manifest/**").hasRole("OPERATOR")' in changes[security]
    assert '.logoutSuccessUrl("/welcome")' in changes[security]
    assert config not in changes
    for path, body in extractors:
        assert body in changes[path]
        assert "implements " not in changes[path]
    helper = changes[security.with_name("MigratedGoogleUserInfoLogin.java")]
    assert "harbor.adapters.PortIdentity" in helper and "harbor.adapters.PortRoles" in helper


def test_duplicate_oauth_dependency_ownership_is_terminal(tmp_path):
    from refinery_ai.oauth2_support import prepare_oauth2_edits

    dep = dependency(
        "org.springframework.security.oauth.boot",
        "spring-security-oauth2-autoconfigure",
        "2.1.3.RELEASE",
    )
    application(tmp_path, dep + dep)
    with pytest.raises(ValueError) as raised:
        prepare_oauth2_edits(tmp_path)
    assert getattr(raised.value, "capability", None) is None


def test_unsupported_mybatis_api_version_is_a_capability_gap(tmp_path):
    application(
        tmp_path, dependency("org.mybatis.spring.boot", "mybatis-spring-boot-starter", "1.3.2")
    )
    with pytest.raises(ValueError) as raised:
        companion_options(discover(tmp_path), "3.5.16", Mock())
    assert getattr(raised.value, "capability", None) == "mybatis-api"


def test_duplicate_h2_owner_is_terminal(tmp_path):
    from refinery_ai.modernization.boot_capabilities import discover_boot_gaps

    dep = dependency("com.h2database", "h2", "1.4.200")
    application(tmp_path, dep + dep)
    with pytest.raises(ValueError) as raised:
        discover_boot_gaps(discover(tmp_path), "3.5.16")
    assert getattr(raised.value, "capability", None) is None


def test_legacy_oauth_in_nested_module_does_not_disappear_as_a_noop(tmp_path):
    from refinery_ai.modernization.boot_capabilities import discover_boot_gaps

    application(tmp_path)
    module = tmp_path / "apps/portal"
    module.mkdir(parents=True)
    source = application(
        module,
        dependency(
            "org.springframework.security.oauth.boot",
            "spring-security-oauth2-autoconfigure",
            "2.1.3.RELEASE",
        ),
        "import org.springframework.boot.autoconfigure.security.oauth2.client.EnableOAuth2Sso;\n"
        "@EnableOAuth2Sso class PortalAuthentication {}",
    )
    gaps = discover_boot_gaps(discover(tmp_path), "3.5.16")
    assert any(
        g.capability == "oauth2-policy" and str(source.relative_to(tmp_path)) in g.files
        for g in gaps
    )


def resolve_framework(root):
    from test_modernization_resolver import evidence

    from refinery_ai.config import Settings
    from refinery_ai.modernization.resolver import DestinationChoices, resolve_intent
    from refinery_ai.recipes.catalog import RecipeCatalogSession
    from refinery_ai.recipes.sources import RecipeSource

    observed = evidence(root)
    observed.snapshot = discover(root)
    observed.snapshot.java_version = "17"
    observed.module_versions["."]["spring_boot"] = "2.7.18"
    observed.owners = {
        "org.springframework.boot:spring-boot-starter-parent": {
            "version": "2.7.18",
            "kind": "parent",
        }
    }
    planner = Mock()
    planner.resolve.return_value = DestinationChoices(
        spring_boot_version="3.5.16", rationale="Upgrade"
    )
    catalog = RecipeCatalogSession(
        [
            RecipeSource(
                recipe="refinery.UpgradeSpringBoot",
                display_name="Pinned Boot",
                description="Upgrade",
                repository="refinery",
                file_path="modernization/transformations.py",
                artifact="org.openrewrite.recipe:rewrite-migrate-java:3.42.1",
            )
        ]
    )
    return resolve_intent(
        root, 17, "recommended", Settings(), planner=planner, evidence=observed, catalog=catalog
    )


def test_unsupported_companion_retains_independent_proven_options(tmp_path, monkeypatch):
    from refinery_ai.modernization.versions import VersionCandidateProvider

    application(
        tmp_path,
        dependency("org.mybatis.spring.boot", "mybatis-spring-boot-starter", "1.3.2")
        + dependency("org.thymeleaf", "thymeleaf-spring5", "3.0.15.RELEASE")
        + dependency("io.jsonwebtoken", "jjwt", "0.9.1"),
    )
    monkeypatch.setattr(
        VersionCandidateProvider,
        "managed_versions",
        lambda *a: {("org.thymeleaf", "thymeleaf-spring6"): "3.1.5.RELEASE"},
    )
    monkeypatch.setattr(VersionCandidateProvider, "candidates", lambda *a: [Mock(version="2.3.1")])
    plan = resolve_framework(tmp_path)
    assert not plan.blocked_reasons
    step = next(o for o in plan.objectives if o.id == "spring-boot").transformations[0]
    assert step.options["thymeleafVersion"] == "3.1.5.RELEASE"
    assert step.options["legacyJaxbVersion"] == "2.3.1"
    assert [g.capability for g in step.migration_contract.gaps] == ["mybatis-api"]


def test_unsupported_companion_cannot_hide_later_invalid_ownership(tmp_path):
    jaxb = dependency("javax.xml.bind", "jaxb-api", "2.3.1")
    application(
        tmp_path,
        dependency("org.mybatis.spring.boot", "mybatis-spring-boot-starter", "1.3.2")
        + dependency("io.jsonwebtoken", "jjwt", "0.9.1")
        + jaxb
        + jaxb,
    )
    plan = resolve_framework(tmp_path)
    assert any("Duplicate companion declaration" in reason for reason in plan.blocked_reasons)


def test_verified_sequence_noop_does_not_create_an_unknown_identifier_gap(tmp_path):
    from test_hibernate_sequence_support import project

    from refinery_ai.hibernate_sequence_support import prepare_hibernate_sequence_edits
    from refinery_ai.modernization.boot_capabilities import discover_boot_gaps

    _, _, config = project(tmp_path)
    config.write_text(prepare_hibernate_sequence_edits(tmp_path)[config])
    assert prepare_hibernate_sequence_edits(tmp_path) == {}
    assert discover_boot_gaps(discover(tmp_path), "3.5.16") == []


def test_sequence_noop_still_validates_schema_and_source_boundaries(tmp_path):
    from test_hibernate_sequence_support import project

    from refinery_ai.hibernate_sequence_support import prepare_hibernate_sequence_edits
    from refinery_ai.modernization.boot_capabilities import discover_boot_gaps

    java, sql, config = project(tmp_path)
    config.write_text(prepare_hibernate_sequence_edits(tmp_path)[config])
    sql.write_text(sql.read_text() + "ALTER SEQUENCE hibernate_sequence INCREMENT BY 12;")
    assert any(
        g.capability == "hibernate-identifiers"
        for g in discover_boot_gaps(discover(tmp_path), "3.5.16")
    )
    java.unlink()
    java.symlink_to(Path(__file__))
    with pytest.raises(ValueError) as error:
        discover_boot_gaps(discover(tmp_path), "3.5.16")
    assert getattr(error.value, "capability", None) is None
