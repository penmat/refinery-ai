from pathlib import Path

import pytest

from refinery_ai import oauth2_support


def test_unrecognized_legacy_provider_blocks_before_publishing(tmp_path: Path):
    (tmp_path / "pom.xml").write_text(
        "<project><dependencies><dependency><groupId>org.springframework.security.oauth.boot</groupId>"
        "<artifactId>spring-security-oauth2-autoconfigure</artifactId><version>2.1.3.RELEASE</version>"
        "</dependency></dependencies></project>"
    )
    with pytest.raises(ValueError, match="legacy OAuth2"):
        oauth2_support.prepare_oauth2_edits(tmp_path)


def test_current_authentication_configuration_is_unchanged(tmp_path: Path):
    (tmp_path / "pom.xml").write_text("<project><dependencies/></project>")
    assert oauth2_support.prepare_oauth2_edits(tmp_path) == {}


def test_explicit_security_and_business_extractors_survive_conversion(tmp_path: Path):
    fixture = Path(__file__).parent / "fixtures/oauth2/project"
    import shutil

    shutil.copytree(fixture, tmp_path, dirs_exist_ok=True)
    edits = oauth2_support.prepare_oauth2_edits(tmp_path)
    security = edits[next(tmp_path.rglob("Oauth2SecurityConfig.java"))]
    assert '.requestMatchers("/deposit", "/spend", "/import", "/users/**")' in security
    assert '.hasRole("PARENT")' in security
    assert 'web.ignoring().requestMatchers("/api/sms")' in security
    assert '.logoutSuccessUrl("/")' in security
    assert "login.configure(http, registrations)" in security
    for name, lookup in [
        ("Principal", "extractPrincipal"),
        ("Authorities", "extractAuthorities"),
    ]:
        path = next(tmp_path.rglob("*" + name + "Extractor.java"))
        assert edits[path].split(lookup, 1)[1] == path.read_text().split(lookup, 1)[1]
    existing = next(tmp_path.rglob("IntegrationTestConfiguration.java"))
    assert "transactionRepository()" in edits[existing]
    assert "interestStrategy()" in edits[existing]
    for path, content in edits.items():
        path.write_text(content)
    assert oauth2_support.prepare_oauth2_edits(tmp_path) == {}


@pytest.mark.parametrize(
    "old,new",
    [
        ("authenticationScheme: query", "authenticationScheme: header"),
        ("clientAuthenticationScheme: form", "clientAuthenticationScheme: header"),
        ("scope: openid,profile,email", "scope: profile,email"),
    ],
)
def test_unknown_provider_forms_fail_without_writing(tmp_path: Path, old: str, new: str):
    import shutil

    shutil.copytree(Path(__file__).parent / "fixtures/oauth2/project", tmp_path, dirs_exist_ok=True)
    path = tmp_path / "src/main/resources/application.yml"
    path.write_text(path.read_text().replace(old, new))
    with pytest.raises(ValueError, match="legacy OAuth2"):
        oauth2_support.prepare_oauth2_edits(tmp_path)
    assert "spring-security-oauth2-autoconfigure" in (tmp_path / "pom.xml").read_text()


def test_other_legacy_oauth_api_use_rejects_combined_migration(tmp_path: Path):
    import shutil

    shutil.copytree(Path(__file__).parent / "fixtures/oauth2/project", tmp_path, dirs_exist_ok=True)
    path = tmp_path / "src/main/java/Service.java"
    path.write_text(
        "import org.springframework.security.oauth2.client.OAuth2RestTemplate; class Service {}"
    )
    with pytest.raises(ValueError, match="legacy OAuth2"):
        oauth2_support.prepare_oauth2_edits(tmp_path)


def test_an_additional_security_filter_chain_requires_manual_review(tmp_path: Path):
    import shutil

    shutil.copytree(Path(__file__).parent / "fixtures/oauth2/project", tmp_path, dirs_exist_ok=True)
    p = tmp_path / "src/main/java/Other.java"
    p.write_text(
        "import org.springframework.security.web.SecurityFilterChain; "
        "class Other { @Bean SecurityFilterChain otherChain(HttpSecurity http) { return null; } }"
    )
    with pytest.raises(ValueError, match="legacy OAuth2"):
        oauth2_support.prepare_oauth2_edits(tmp_path)


def test_only_positive_authenticated_mockmvc_requests_receive_csrf(tmp_path: Path):
    import shutil

    shutil.copytree(Path(__file__).parent / "fixtures/oauth2/project", tmp_path, dirs_exist_ok=True)
    folder = tmp_path / "src/integrationTest/java/example"
    folder.mkdir(parents=True)
    positive = folder / "ViewTest.java"
    positive.write_text("""@WithMockUser(roles="PARENT") @Import(IntegrationTestConfiguration.class)
class ViewTest {
    void accepted() { mockMvc.perform(post("/deposit")).andExpect(redirectedUrl("/account")); }
    void negative() { mockMvc.perform(post("/secret")).andExpect(status().isForbidden()); }
}""")
    before = positive.read_text()
    edits = oauth2_support.prepare_oauth2_edits(tmp_path)
    expected = before.replace(
        'post("/deposit")',
        'post("/deposit").with(org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.csrf())',
    )
    assert edits[positive] == expected


def test_multidocument_oauth_properties_explain_unsupported_shape(tmp_path: Path):
    import shutil

    shutil.copytree(Path(__file__).parent / "fixtures/oauth2/project", tmp_path, dirs_exist_ok=True)
    config = tmp_path / "src/main/resources/application.yml"
    config.write_text(config.read_text() + "\n---\nspring: {}\n")
    with pytest.raises(ValueError, match="Unsupported legacy OAuth2"):
        oauth2_support.prepare_oauth2_edits(tmp_path)


@pytest.mark.parametrize(
    "override",
    [
        "security.oauth2.client.authenticationScheme: header",
        "security.oauth2.client.authentication-scheme: header",
        "SECURITY_OAUTH2_CLIENT_AUTHENTICATIONSCHEME: header",
        "spring.config.import: optional:file:/tmp/other.yml",
        "spring.config.additional-location: classpath:/other/",
        "spring.profiles.group.custom: ['another']",
        "spring.config.activate.on-profile: other",
        "security.oauth2.extra-setting: ignored",
    ],
)
def test_unbounded_effective_oauth_or_config_owner_blocks(tmp_path: Path, override: str):
    import shutil

    shutil.copytree(Path(__file__).parent / "fixtures/oauth2/project", tmp_path, dirs_exist_ok=True)
    config = tmp_path / "src/main/resources/application.yml"
    config.write_text(config.read_text() + "\n" + override + "\n")
    with pytest.raises(ValueError, match="Unsupported legacy OAuth2"):
        oauth2_support.prepare_oauth2_edits(tmp_path)


def test_other_profile_can_own_a_flattened_oauth_client_setting(tmp_path: Path):
    import shutil

    shutil.copytree(Path(__file__).parent / "fixtures/oauth2/project", tmp_path, dirs_exist_ok=True)
    config = tmp_path / "src/main/resources/application-custom.properties"
    config.write_text("SECURITY_OAUTH2_CLIENT_AUTHENTICATION_SCHEME header\n")
    with pytest.raises(ValueError, match="Unsupported legacy OAuth2"):
        oauth2_support.prepare_oauth2_edits(tmp_path)
