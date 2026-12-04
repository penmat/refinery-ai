"""Configuration conversion contract; generated Java is exercised by the runtime fixture."""

from importlib import import_module
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures/documentation"


def convert(source: str) -> str:
    try:
        module = import_module("refinery_ai.documentation_config")
    except ModuleNotFoundError:
        pytest.fail("Configuration converter has not been implemented")
    return module.convert_configuration(source)


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


def test_flight_configuration_preserves_metadata_and_default_endpoint_filters():
    result = convert(fixture("FlightBookingSwaggerConfig.java"))
    assert "OpenAPI bookingApi()" in result
    for value in [
        "Flight Booking REST API",
        "Flight Booking REST API Documentatoion",
        "API TOS",
        "Terms of service",
        "Shameer Kunjumohamed",
        "www.sameerean.com",
        "sameerean@gmail.com",
        "License of API",
        "API license URL",
    ]:
        assert '"' + value + '"' in result
    assert 'setPackagesToScan(java.util.List.of("com.dxbair.services.flightbooking"))' in result
    assert 'setPathsToMatch(java.util.List.of("/**"))' in result
    assert "GroupedOpenApi" not in result
    assert "springfox." not in result


def test_newbee_preserves_metadata_ignored_arguments_and_optional_header():
    source = fixture("NewbeeSwagger3Config.java")
    result = convert(source)
    assert result.startswith(source[: source.index("package ")])
    for value in ["新蜂商城接口文档", "swagger接口文档", "2.0", "登录认证token"]:
        assert '"' + value + '"' in result
    assert 'setPackagesToScan(java.util.List.of("ltd.newbee.mall.api"))' in result
    assert "addRequestWrapperToIgnore(MallUser.class, AdminUserToken.class)" in result
    assert '.name("token").in("header")' in result
    assert ".required(false)" in result
    assert "new io.swagger.v3.oas.models.media.StringSchema()" in result
    assert "OperationCustomizer" in result
    assert "springfox." not in result
    assert "// 非必传" in result


@pytest.mark.parametrize(
    "addition",
    [
        '.groupName("private")',
        ".securitySchemes(java.util.List.of())",
        ".enable(false)",
        '.pathMapping("/prefix")',
    ],
)
def test_unknown_docket_customizations_fail_closed(addition):
    source = fixture("FlightBookingSwaggerConfig.java").replace(
        ".build().apiInfo", ".build()" + addition + ".apiInfo"
    )
    with pytest.raises(ValueError):
        convert(source)


@pytest.mark.parametrize(
    "before,after",
    [
        ('PathSelectors.ant("/**")', 'PathSelectors.regex(".*")'),
        (
            'RequestHandlerSelectors.basePackage("com.dxbair.services.flightbooking")',
            "RequestHandlerSelectors.basePackage(PACKAGE)",
        ),
        ("Collections.emptyList()", "extensions()"),
        ("DocumentationType.SWAGGER_2", "DocumentationType.SWAGGER_12"),
    ],
)
def test_unknown_selection_or_metadata_fail_closed(before, after):
    with pytest.raises(ValueError):
        convert(fixture("FlightBookingSwaggerConfig.java").replace(before, after))


def test_unrelated_beans_and_comment_and_string_lookalikes_are_unchanged():
    extra = (
        '\n    @Bean public String note() { return "Docket @EnableSwagger2 springfox.fake"; }\n'
        "    // public Docket fake() { return null; }\n"
    )
    source = fixture("FlightBookingSwaggerConfig.java")
    source = source[: source.rindex("}")] + extra + source[source.rindex("}") :]
    assert extra in convert(source)


def test_all_routes_selection_is_supported():
    source = (
        fixture("FlightBookingSwaggerConfig.java")
        .replace(
            'RequestHandlerSelectors.basePackage("com.dxbair.services.flightbooking")',
            "RequestHandlerSelectors.any()",
        )
        .replace('PathSelectors.ant("/**")', "PathSelectors.any()")
    )
    result = convert(source)
    assert "setPackagesToScan(java.util.List.of())" in result
    assert "setPathsToMatch(java.util.List.of())" in result


@pytest.mark.parametrize(
    "name", ["refineryDocumentationSelection", "refineryDocumentationParameters"]
)
def test_generated_identifier_collisions_are_rejected(name):
    source = fixture("NewbeeSwagger3Config.java").replace(
        "public class Swagger3Config {", "public class Swagger3Config { String " + name + ";"
    )
    with pytest.raises(ValueError, match="collision"):
        convert(source)


@pytest.mark.parametrize(
    "before,after",
    [
        (".required(false)", ".required(true)"),
        ("ScalarType.STRING", "ScalarType.INTEGER"),
        ("ParameterType.HEADER", "ParameterType.QUERY"),
        ('.name("token")', '.name("authorization")'),
        ('.version("2.0")', '.version("2.0").termsOfService(terms())'),
    ],
)
def test_unknown_global_parameters_and_builder_metadata_fail_closed(before, after):
    with pytest.raises(ValueError):
        convert(fixture("NewbeeSwagger3Config.java").replace(before, after))


def test_non_configuration_source_is_unchanged():
    source = 'class Other { String value = "springfox.documentation.Docket"; }'
    assert convert(source) == source


def test_comment_braces_between_signature_and_body_do_not_change_parsing():
    source = fixture("FlightBookingSwaggerConfig.java").replace(
        "bookingApi() {", "bookingApi() /* { deliberately confusing } */ {"
    )
    result = convert(source)
    assert "/* { deliberately confusing } */" in result
    assert '.title("Flight Booking REST API")' in result


def test_metadata_preserves_escaped_java_string_literals():
    source = fixture("NewbeeSwagger3Config.java").replace(
        '"swagger接口文档"', r'"swagger \"quote\" \n 文档"'
    )
    assert r'"swagger \"quote\" \n 文档"' in convert(source)


def test_non_bean_docket_is_rejected_instead_of_introducing_active_configuration():
    source = fixture("FlightBookingSwaggerConfig.java").replace("    @Bean\n", "")
    with pytest.raises(ValueError):
        convert(source)


def test_conditional_docket_is_rejected_instead_of_unconditionally_filtering_docs():
    source = fixture("FlightBookingSwaggerConfig.java").replace(
        "    @Bean\n", '    @Bean\n    @Profile("development")\n'
    )
    with pytest.raises(ValueError):
        convert(source)


def test_helper_used_outside_docket_is_rejected():
    source = fixture("NewbeeSwagger3Config.java").replace(
        "public class Swagger3Config {",
        "public class Swagger3Config { void other() { var value = getGlobalRequestParameters(); }",
    )
    with pytest.raises(ValueError):
        convert(source)


def test_explicit_bean_name_collision_is_rejected():
    source = fixture("FlightBookingSwaggerConfig.java").replace(
        "public class SwaggerConfig {",
        'public class SwaggerConfig { @Bean("refineryDocumentationSelection") '
        'public String existing() { return "unrelated"; }',
    )
    with pytest.raises(ValueError, match="collision"):
        convert(source)


@pytest.mark.parametrize(
    "body",
    [
        '"\n@EnableSwagger2\nimport springfox.sample.Example;',
        '@Bean("refineryDocumentationSelection")\npublic Docket fake() { return null; }',
        '\\"""\n"\n@EnableSwagger2\nimport springfox.sample.Example;',
    ],
)
def test_java_text_block_contents_are_preserved_as_literals(body):
    source = fixture("FlightBookingSwaggerConfig.java")
    extra = '\n    @Bean public String example() { return """\n' + body + '\n"""; }\n'
    source = source[: source.rindex("}")] + extra + source[source.rindex("}") :]
    result = convert(source)
    assert extra in result
    assert "io.swagger.v3.oas.models.OpenAPI bookingApi()" in result


def test_non_configuration_text_block_is_unchanged():
    source = 'class Example { String value = """\n"\nimport springfox.sample.Example;\n"""; }'
    assert convert(source) == source


def test_petclinic_known_workaround_is_removed_without_losing_comments_or_beans():
    source = fixture("ApplicationSwaggerConfig.java")
    source = source.replace(
        "field.setAccessible(true);",
        "// Preserve this explanatory workaround comment\n"
        "                    field.setAccessible(true);",
    )
    extra = '\n    @Bean public String health() { return "healthy"; }\n'
    source = source[: source.rindex("}")] + extra + source[source.rindex("}") :]
    result = convert(source)
    assert result.startswith(source[: source.index("package ")])
    assert extra in result
    assert "io.swagger.v3.oas.models.OpenAPI customDocket()" in result
    assert '.title("REST Petclinic backend Api Documentation")' in result
    assert "setPackagesToScan(java.util.List.of())" in result
    assert "setPathsToMatch(java.util.List.of())" in result
    assert "Springfox workaround required by Spring Boot 2.6" in result
    assert "// Preserve this explanatory workaround comment" in result
    assert "springfoxHandlerProviderBeanPostProcessor" not in result
    assert "import springfox." not in result
    assert "import org.springframework.beans.factory.config.BeanPostProcessor;" not in result
    assert "import org.springframework.util.ReflectionUtils;" not in result


def test_petclinic_text_block_containing_import_and_enable_annotation_is_unchanged():
    source = fixture("ApplicationSwaggerConfig.java")
    extra = (
        '\n    String example = """\n"\n@EnableSwagger2\nimport springfox.sample.Example;\n""";\n'
    )
    source = source[: source.rindex("}")] + extra + source[source.rindex("}") :]
    assert extra in convert(source)


@pytest.mark.parametrize(
    "before, after",
    [
        ("field.setAccessible(true)", "field.setAccessible(false)"),
        ("    @Bean\n    public static", '    @Bean\n    @Profile("dev")\n    public static'),
        ("    @Bean\n    public static", "    public static"),
    ],
)
def test_modified_petclinic_workaround_is_rejected(before, after):
    with pytest.raises(ValueError, match="workaround"):
        convert(fixture("ApplicationSwaggerConfig.java").replace(before, after))


def test_petclinic_workaround_called_by_another_bean_is_rejected():
    source = fixture("ApplicationSwaggerConfig.java").replace(
        "public class ApplicationSwaggerConfig {",
        "public class ApplicationSwaggerConfig { void extra() { "
        "springfoxHandlerProviderBeanPostProcessor(); }",
    )
    with pytest.raises(ValueError, match="workaround"):
        convert(source)


def test_petclinic_keeps_helper_imports_used_by_unrelated_beans():
    source = fixture("ApplicationSwaggerConfig.java")
    extra = "\n    @Bean public List<String> labels() { return Collections.emptyList(); }\n"
    source = source[: source.rindex("}")] + extra + source[source.rindex("}") :]
    result = convert(source)
    assert extra in result
    assert "import java.util.List;" in result
    assert "import java.util.Collections;" in result
