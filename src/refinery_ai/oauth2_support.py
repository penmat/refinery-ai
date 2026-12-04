"""Bounded migration of the legacy Google UserInfo SSO client to Spring Security 6."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml  # type: ignore[import-untyped]

from refinery_ai.documentation_java import code_only, tokens
from refinery_ai.migration_contracts import MigrationCapabilityError
from refinery_ai.migration_sources import validate_source_paths
from refinery_ai.spring_property_sources import application_sources, property_key

_LEGACY_GROUP = "org.springframework.security.oauth.boot"
_LEGACY_ARTIFACT = "spring-security-oauth2-autoconfigure"
_LEGACY_PACKAGE = "org.springframework.boot.autoconfigure.security.oauth2."
_HELPER = "MigratedGoogleUserInfoLogin"
_REGISTRATIONS = (
    "org.springframework.security.oauth2.client.registration.ClientRegistrationRepository"
)


def _unsupported(reason: str) -> MigrationCapabilityError:
    return MigrationCapabilityError(
        "oauth2-policy", f"Unsupported legacy OAuth2 SSO configuration: {reason}"
    )


def _maven_dependency(pom: str) -> str | None:
    root = ET.fromstring(pom)
    dependencies = [
        d
        for d in root.findall(".//{*}dependency")
        if d.findtext("{*}groupId") == _LEGACY_GROUP
        and d.findtext("{*}artifactId") == _LEGACY_ARTIFACT
    ]
    if not dependencies:
        return None
    direct = root.findall("./{*}dependencies/{*}dependency")
    if (
        len(dependencies) != 1
        or dependencies[0] not in direct
        or root.findall(".//{*}modules")
        or root.findall(".//{*}profiles")
        or any(
            d.findtext("{*}artifactId")
            in {"spring-boot-starter-oauth2-client", "spring-security-oauth2-client"}
            for d in direct
        )
    ):
        raise ValueError("Unsupported legacy OAuth2 dependency ownership")
    if {c.tag.rsplit("}", 1)[-1] for c in dependencies[0]} != {
        "groupId",
        "artifactId",
        "version",
    } or dependencies[0].findtext("{*}version") != "2.1.3.RELEASE":
        raise _unsupported("requires a single directly owned, uncustomized legacy client")
    dependency = re.compile(
        r"<dependency>\s*<groupId>"
        + re.escape(_LEGACY_GROUP)
        + r"</groupId>\s*<artifactId>"
        + _LEGACY_ARTIFACT
        + r"</artifactId>\s*<version>2\.1\.3\.RELEASE</version>\s*</dependency>"
    )
    masked = re.sub(r"<!--.*?-->|<!\[CDATA\[.*?\]\]>", lambda m: " " * len(m[0]), pom, flags=re.S)
    matches = list(dependency.finditer(masked))
    if len(matches) != 1:
        raise _unsupported("ambiguous dependency declaration")
    m = matches[0]
    replacement = (
        m[0]
        .replace(_LEGACY_GROUP, "org.springframework.boot")
        .replace(_LEGACY_ARTIFACT, "spring-boot-starter-oauth2-client")
    )
    return (
        pom[: m.start()]
        + re.sub(r"\s*<version>2\.1\.3\.RELEASE</version>", "", replacement)
        + pom[m.end() :]
    )


def _verify_properties(root: Path) -> None:
    config = root / "src/main/resources/application.yml"
    if (
        config.is_symlink()
        or not config.resolve().is_relative_to(root.resolve())
        or not config.is_file()
    ):
        raise _unsupported("requires explicit Google OAuth2 properties in application.yml")
    data = yaml.safe_load(config.read_text())
    security = data.get("security", {}) if isinstance(data, dict) else {}
    oauth = security.get("oauth2", {}) if isinstance(security, dict) else {}
    client = oauth.get("client", {}) if isinstance(oauth, dict) else {}
    resource = oauth.get("resource", {}) if isinstance(oauth, dict) else {}
    expected = {
        "userAuthorizationUri": "https://accounts.google.com/o/oauth2/auth",
        "accessTokenUri": "https://www.googleapis.com/oauth2/v3/token",
        "scope": "openid,profile,email",
        "tokenName": "oauth_token",
        "authenticationScheme": "query",
        "clientAuthenticationScheme": "form",
    }
    if (
        not isinstance(oauth, dict)
        or set(oauth) != {"client", "resource"}
        or not isinstance(client, dict)
        or set(client) != set(expected) | {"clientId", "clientSecret"}
        or any(client[key] != value for key, value in expected.items())
        or any(
            not isinstance(client[key], str) or not re.fullmatch(r"\$\{[\w.-]+}", client[key])
            for key in ("clientId", "clientSecret")
        )
        or resource
        != {
            "userInfoUri": "https://www.googleapis.com/userinfo/v2/me",
            "preferTokenInfo": False,
        }
    ):
        raise _unsupported("provider, client authentication, scopes or user-info settings differ")
    owned = {property_key("security.oauth2.client." + k) for k in client}
    owned.update(property_key("security.oauth2.resource." + k) for k in resource)
    try:
        sources = application_sources(root)
    except ValueError as error:
        raise _unsupported(str(error)) from None
    for owner, properties in sources.items():
        for key in properties:
            if key.startswith("springsecurity") or (
                key.startswith("securityoauth2") and (owner != config or key not in owned)
            ):
                raise _unsupported("another OAuth2 property or Spring Security owner exists")


def _replace_code(source: str, pattern: str, replacement: str) -> str:
    matches = list(re.finditer(pattern, code_only(source), flags=re.M))
    if len(matches) != 1:
        raise _unsupported("ambiguous or unrecognized Java declaration")
    m = matches[0]
    return source[: m.start()] + replacement + source[m.end() :]


def _extractor(source: str, interface: str) -> tuple[str, str]:
    qualified = _LEGACY_PACKAGE + "resource." + interface
    source = _replace_code(source, rf"^import\s+{re.escape(qualified)}\s*;[ \t]*\n", "")
    source = _replace_code(source, rf"\s+implements\s+{interface}(?=\s*\{{)", "")
    method = "extractPrincipal" if interface == "PrincipalExtractor" else "extractAuthorities"
    source = _replace_code(source, rf"@Override\s*(?=public\s+[\w<>]+\s+{method}\s*\()", "")
    masked = code_only(source)
    package = re.search(r"\bpackage\s+([\w.]+)\s*;", masked)
    cls = re.search(r"\bpublic\s+class\s+(\w+)", masked)
    if (
        package is None
        or cls is None
        or "@Component" not in masked
        or len(re.findall(r"\bclass\s+" + cls[1] + r"\b", masked)) != 1
    ):
        raise _unsupported("requires an unambiguous component for each extractor")
    return source, package[1] + "." + cls[1]


def _security(source: str) -> tuple[str, str]:
    """Preserve an explicitly complete access policy, existing roles, and logout destination."""
    masked = code_only(source)
    package = re.search(r"\bpackage\s+([\w.]+)\s*;", masked)
    if not package or _HELPER in masked or _REGISTRATIONS.split(".")[-1] in masked:
        raise _unsupported("ambiguous security configuration or generated identifier collision")
    source = _replace_code(
        source,
        rf"^import\s+{re.escape(_LEGACY_PACKAGE)}client\.EnableOAuth2Sso\s*;",
        "import org.springframework.context.annotation.Import;\nimport " + _REGISTRATIONS + ";",
    )
    source = _replace_code(source, r"@EnableOAuth2Sso\b", "@Import(" + _HELPER + ".class)")
    if "extends WebSecurityConfigurerAdapter" in code_only(source):
        source = _replace_code(
            source,
            r"import\s+org\.springframework\.security\.config"
            r"\.annotation\.web\.configuration\.WebSecurityConfigurerAdapter\s*;",
            "import org.springframework.context.annotation"
            ".Bean;\nimport org.springframework.security.web.SecurityFilterChain;",
        )
        source = _replace_code(source, r"\s+extends\s+WebSecurityConfigurerAdapter\b", "")
        source = _replace_code(
            source,
            r"import\s+org\.springframework\.security\.config"
            r"\.annotation\.web\.builders\.WebSecurity\s*;",
            "import org.springframework.security.config.annotation"
            ".web.configuration.WebSecurityCustomizer;",
        )
        source = _replace_code(
            source,
            r"@Override\s+public\s+void\s+configure\(WebSecurity"
            r" web\)\s+throws Exception\s*\{\s*web\.ignoring\(\)\.mvcMatchers\(",
            "@Bean\n  public WebSecurityCustomizer"
            " webSecurityCustomizer() {\n    return web -> web.ignoring().requestMatchers(",
        )
        source = _replace_code(
            source,
            r"@Override\s+protected\s+void\s+configure\(HttpSecurity"
            r" http\)\s+throws Exception\s*\{",
            "@Bean\n  public SecurityFilterChain"
            " securityFilterChain(HttpSecurity http) throws Exception {",
        )
    start = re.search(
        r"public\s+SecurityFilterChain\s+securityFilterChain"
        r"\(HttpSecurity http\)\s+throws Exception\s*\{",
        code_only(source),
    )
    if not start:
        raise _unsupported("unrecognized security filter chain")
    end = code_only(source).find("}", start.end())
    if end < 0:
        raise _unsupported("unclosed filter chain")
    body = source[start.end() : end]
    compact = "".join(tokens(body))
    # Restrict the legacy matcher dialect to simple paths with an explicit fallback.
    path = r'"/[\w./*-]*"'
    paths = path + "(?:," + path + ")*"
    policy = (
        r"http\.authorize(?:Http)?Requests\(\)"
        rf"(?:\.(?:antMatchers|requestMatchers)\({paths}\)\.(?:permitAll\(\)|hasRole\(\"\w+\"\)))+"
        r"\.anyRequest\(\)\.authenticated\(\)\.and\(\)\.logout\(\)\.logoutSuccessUrl\("
        + path
        + r"\);(?:returnhttp\.build\(\);)?"
    )
    if not re.fullmatch(policy, compact):
        raise _unsupported("custom access, logout or existing authentication configuration")
    # Filter registration and the original application rules stay in their original order.
    body = _replace_code(body, r"\.authorize(?:Http)?Requests\(\)", ".authorizeHttpRequests()")
    matcher = list(re.finditer(r"\.antMatchers\(", code_only(body)))
    for m in reversed(matcher):
        body = body[: m.start()] + ".requestMatchers(" + body[m.end() :]
    body = re.sub(r"\s*return\s+http\.build\(\);\s*$", "", body)
    new = (
        "public SecurityFilterChain securityFilterChain(HttpSecurity http, "
        + _HELPER
        + " login, ClientRegistrationRepository registrations) throws Exception {"
        + body.rstrip()
        + "\n    login.configure(http, registrations);\n    return http.build();\n  "
    )
    return source[: start.start()] + new + source[end:], package[1]


def _integration_test_config(source: str) -> str:
    """Replace only the obsolete test-only stateful resource-server shim."""
    if "@TestConfiguration" not in code_only(source):
        raise _unsupported("resource server is outside the supported OAuth2 login client")
    obsolete = {
        "org.springframework.security.oauth2.config.annotation"
        ".web.configuration.EnableResourceServer",
        "org.springframework.security.oauth2.config.annotation"
        ".web.configuration.ResourceServerConfigurerAdapter",
        "org.springframework.security.oauth2.config.annotation"
        ".web.configurers.ResourceServerSecurityConfigurer",
    }
    for name in sorted(obsolete):
        source = _replace_code(source, rf"^import\s+{re.escape(name)};[ \t]*\n", "")
    source = _replace_code(source, r"@EnableResourceServer\b", "")
    source = _replace_code(source, r"\s+extends ResourceServerConfigurerAdapter\b", "")
    return _replace_code(
        source,
        r"@Override\s+public void configure"
        r"\(ResourceServerSecurityConfigurer security\) throws Exception\s*\{\s*"
        r"security\.stateless\(false\);\s*\}",
        "// OAuth2 login uses the application's session-backed security context.",
    )


def _authenticated_test_requests(source: str, configuration: str) -> str:
    """Supply real CSRF tokens to positive MockMvc actions using the old test overlay."""
    masked = code_only(source)
    if (
        "@WithMockUser" not in masked
        or "@Ignore" in masked
        or "@Disabled" in masked
        or not re.search(r"@Import\s*\(\s*" + re.escape(configuration) + r"\.class\s*\)", masked)
    ):
        return source
    pattern = r"\bmockMvc\s*\.\s*perform\s*\(\s*(?:post|put|patch|delete)\s*\("
    edits = []
    for match in re.finditer(pattern, masked):
        path = re.match(r'\s*"/[\w./{}-]*"\s*\)', source[match.end() :])
        if path is None:
            continue
        after = match.end() + path.end()
        end = masked.find(";", after)
        if end < 0:
            raise _unsupported("unclosed test request")
        expectation = "".join(tokens(source[after:end]))
        if (
            "csrf" in expectation.lower()
            or "isForbidden" in expectation
            or "isUnauthorized" in expectation
            or "is4xxClientError" in expectation
        ):
            continue
        if any(
            assertion in expectation
            for assertion in (
                ".andExpect(redirectedUrl(",
                ".andExpect(status().is3xxRedirection())",
                ".andExpect(model().hasErrors())",
            )
        ):
            edits.append(after)
    for at in reversed(edits):
        source = (
            source[:at]
            + ".with(org.springframework.security.test.web.servlet.request."
            + "SecurityMockMvcRequestPostProcessors.csrf())"
            + source[at:]
        )
    return source


def prepare_oauth2_edits(root: Path) -> dict[Path, str]:
    """Validate the observed single-provider setup and return all changes atomically."""
    validate_source_paths(root)
    pom = root / "pom.xml"
    if not pom.is_file():
        return {}
    if pom.is_symlink():
        raise ValueError("symlinked Maven owner")
    updated = _maven_dependency(pom.read_text())
    if updated is None:
        return {}
    try:
        _verify_properties(root)
    except yaml.YAMLError:
        raise _unsupported("invalid or multi-document application YAML") from None
    changes = {pom: updated}
    implementations: dict[str, str] = {}
    package = ""
    security_file = None
    test_overlay = None
    for path in sorted((root / "src").rglob("*.java")):
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("source path escapes repository")
        source = path.read_text()
        masked = code_only(source)
        if re.search(r"@(?:[\w.]+\.)?PropertySources?\b", masked):
            raise _unsupported("additional Java configuration property source")
        if (
            re.search(r"\b(?:class|interface|record)\s+" + _HELPER + r"\b", masked)
            or path.name == _HELPER + ".java"
        ):
            raise _unsupported("generated OAuth2 configuration name collision")
        if (
            _LEGACY_PACKAGE not in masked
            and "org.springframework.security.oauth2.config.annotation." not in masked
        ):
            if "org.springframework.security.oauth2." in masked:
                raise _unsupported("another OAuth2 API is in use in " + path.name)
            if path.is_relative_to(root / "src/main/java") and re.search(
                r"\b(?:SecurityFilterChain|WebSecurityConfigurerAdapter)\b", masked
            ):
                raise _unsupported("additional web security owner in " + path.name)
            continue
        if _LEGACY_PACKAGE + "client.EnableOAuth2Sso" in masked:
            if security_file is not None:
                raise _unsupported("multiple legacy security configurations")
            security_file = path
            changes[path], package = _security(source)
        elif (
            "org.springframework.security.oauth2.config.annotation." in masked
            and "integrationTest" in path.parts
        ):
            if test_overlay is not None:
                raise _unsupported("multiple legacy resource-server test overlays")
            changes[path] = _integration_test_config(source)
            test_overlay = path.stem
        else:
            for interface in ("AuthoritiesExtractor", "PrincipalExtractor"):
                if _LEGACY_PACKAGE + "resource." + interface in masked:
                    if interface in implementations:
                        raise _unsupported("multiple legacy extractors")
                    changes[path], implementations[interface] = _extractor(source, interface)
                    break
            else:
                raise _unsupported("unknown legacy OAuth2 API in " + path.name)
        if _LEGACY_PACKAGE in code_only(
            changes[path]
        ) or "org.springframework.security.oauth2.config.annotation." in code_only(changes[path]):
            raise _unsupported("unconverted legacy OAuth2 API in " + path.name)
    if not security_file or len(implementations) != 2:
        raise _unsupported("requires a security configuration and both existing extractors")
    if test_overlay:
        for path in (root / "src/integrationTest/java").rglob("*.java"):
            if path in changes:
                continue
            source = path.read_text()
            converted = _authenticated_test_requests(source, test_overlay)
            if source != converted:
                changes[path] = converted
    helper = security_file.with_name(_HELPER + ".java")
    if helper.exists() or helper.is_symlink():
        raise _unsupported("generated configuration would overwrite an existing file")
    template = (Path(__file__).parent / "data/google-userinfo-sso.java").read_text()
    template = template.replace("PACKAGE_NAME", package)
    for marker, interface in (
        ("PRINCIPAL_EXTRACTOR", "PrincipalExtractor"),
        ("AUTHORITIES_EXTRACTOR", "AuthoritiesExtractor"),
    ):
        fqn = implementations[interface]
        template = template.replace(marker + "_IMPORT", fqn).replace(marker, fqn.rsplit(".", 1)[1])
    changes[helper] = template
    return changes
