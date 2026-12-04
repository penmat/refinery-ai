"""Bounded Springfox configuration conversion for the version-two migration.

This deliberately recognizes complete method bodies, not arbitrary Java DSL fragments.
Generated APIs target Springdoc 2.8 and configure the default documentation endpoint.
"""

from __future__ import annotations

import re
from pathlib import Path

_TOKEN = re.compile(
    r'"""(?:\\[\s\S]|(?!""")[^\\])*"""|'
    r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[A-Za-z_$][\w$]*|\d+|[^\s]'
)
_STRING = r'"(?:\\.|[^"\\])*"'
_IDENTIFIER = r"[A-Za-z_$][\w$]*"
_MODELS = "io.swagger.v3.oas.models"
_SELECTION = "refineryDocumentationSelection"
_PARAMETERS = "refineryDocumentationParameters"
_IMPORTS = {
    "springfox.documentation.builders.ApiInfoBuilder",
    "springfox.documentation.builders.PathSelectors",
    "springfox.documentation.builders.RequestHandlerSelectors",
    "springfox.documentation.builders.RequestParameterBuilder",
    "springfox.documentation.oas.annotations.EnableOpenApi",
    "springfox.documentation.schema.ScalarType",
    "springfox.documentation.service.ApiInfo",
    "springfox.documentation.service.Contact",
    "springfox.documentation.service.ParameterType",
    "springfox.documentation.service.RequestParameter",
    "springfox.documentation.spi.DocumentationType",
    "springfox.documentation.spring.web.plugins.Docket",
    "springfox.documentation.spring.web.plugins.WebFluxRequestHandlerProvider",
    "springfox.documentation.spring.web.plugins.WebMvcRequestHandlerProvider",
    "springfox.documentation.swagger2.annotations.EnableSwagger2",
}

_WORKAROUND_IMPORTS = {
    "org.springframework.beans.BeansException",
    "org.springframework.beans.factory.config.BeanPostProcessor",
    "org.springframework.util.ReflectionUtils",
    "org.springframework.web.servlet.mvc.method.RequestMappingInfoHandlerMapping",
    "java.lang.reflect.Field",
    "java.util.Collections",
    "java.util.List",
    "java.util.stream.Collectors",
}


def _code(source: str) -> str:
    return _TOKEN.sub(
        lambda m: " " * len(m[0]) if m[0].startswith(("//", "/*", '"', "'")) else m[0],
        source,
    )


def _compact(source: str) -> str:
    return "".join(m[0] for m in _TOKEN.finditer(source) if not m[0].startswith(("//", "/*")))


def _comments(source: str) -> str:
    return "".join(
        m[0] + "\n    " for m in _TOKEN.finditer(source) if m[0].startswith(("//", "/*"))
    )


def _method(source: str, signature: str) -> tuple[int, int, str]:
    matches = list(re.finditer(signature, _code(source)))
    if len(matches) != 1:
        raise ValueError("Unsupported documentation method shape")
    match = matches[0]
    opening = _code(source).find("{", match.end())
    if opening == -1:
        raise ValueError("Documentation method has no body")
    depth = 0
    for token in _TOKEN.finditer(source, opening):
        if token[0] == "{":
            depth += 1
        elif token[0] == "}":
            depth -= 1
            if depth == 0:
                return match.start(), token.end(), source[match.start() : token.end()]
    raise ValueError("Unclosed documentation method")


def _workaround_edit(source: str) -> tuple[int, int, str] | None:
    """Remove only the established obsolete provider workaround, retaining comments."""
    name = "springfoxHandlerProviderBeanPostProcessor"
    masked = _code(source)
    references = re.findall(rf"\b{name}\b", masked)
    if not references:
        return None
    if len(references) != 1:
        raise ValueError("Springfox workaround is referenced outside its declaration")
    try:
        start, end, method = _method(
            source, rf"public\s+static\s+BeanPostProcessor\s+{name}\s*\(\s*\)"
        )
    except ValueError as error:
        raise ValueError("Unsupported Springfox workaround method shape") from error
    known = (Path(__file__).parent / "data/springfox-handler-workaround.java").read_text()
    if _compact(method) != _compact(known):
        raise ValueError("Unsupported modified Springfox workaround; refusing to remove it")
    boundary = max(
        masked.rfind("{", 0, start), masked.rfind("}", 0, start), masked.rfind(";", 0, start)
    )
    prefix = source[boundary + 1 : start]
    if _compact(prefix) not in {"@Bean", "@Bean()"}:
        raise ValueError("Unsupported Springfox workaround annotations")
    annotation = re.search(r"@Bean\b", _code(prefix))
    assert annotation is not None
    start = boundary + 1 + annotation.start()
    return start, end, _comments(source[start:end])


def _remove_unused_workaround_imports(source: str) -> str:
    masked = _code(source)
    for imported in reversed(list(re.finditer(r"\bimport\s+([\w.]+)\s*;", masked))):
        if imported[1] not in _WORKAROUND_IMPORTS:
            continue
        simple_name = imported[1].rsplit(".", 1)[1]
        other_code = masked[: imported.start()] + masked[imported.end() :]
        if not re.search(rf"\b{re.escape(simple_name)}\b", other_code):
            comments = _comments(source[imported.start() : imported.end()])
            source = source[: imported.start()] + comments + source[imported.end() :]
    return source


def _metadata(method: str, name: str) -> str:
    prefix = rf"privateApiInfo{re.escape(name)}\(\)\{{returnnew"
    literal = "(" + _STRING + ")"
    values = re.fullmatch(
        prefix
        + r"ApiInfo\("
        + ",".join([literal] * 4)
        + r",newContact\("
        + ",".join([literal] * 3)
        + r"\),"
        + ",".join([literal] * 2)
        + r",Collections\.emptyList\(\)\);\}",
        _compact(method),
    )
    if values:
        title, description, version, terms, contact, url, email, license_name, license_url = (
            values.groups()
        )
        info = (
            f"new {_MODELS}.info.Info().title({title}).description({description})"
            f".version({version}).termsOfService({terms})"
            f".contact(new {_MODELS}.info.Contact().name({contact}).url({url}).email({email}))"
            f".license(new {_MODELS}.info.License().name({license_name}).url({license_url}))"
        )
    else:
        builder = re.fullmatch(
            prefix
            + r"ApiInfoBuilder\(\)\.title\("
            + literal
            + r"\)\.description\("
            + literal
            + r"\)\.version\("
            + literal
            + r"\)\.build\(\);\}",
            _compact(method),
        )
        if builder is None:
            raise ValueError(
                "Unsupported Swagger metadata; literal ApiInfo/Contact values required"
            )
        title, description, version = builder.groups()
        info = (
            f"new {_MODELS}.info.Info().title({title})"
            f".description({description}).version({version})"
        )
    return f"private {_MODELS}.info.Info {name}() {{\n        return {info};\n    }}"


def _parameter_customizer(method: str, name: str) -> str:
    # Only the observed optional string token header has a proven equivalent here.
    match = re.fullmatch(
        rf"privateList<RequestParameter>{re.escape(name)}\(\)\{{"
        rf"List<RequestParameter>(?P<list>{_IDENTIFIER})=newArrayList<>\(\);"
        r"(?P=list)\.add\(newRequestParameterBuilder\(\)\.name\(\"token\"\)"
        rf"\.description\((?P<description>{_STRING})\)\.required\(false\)"
        r"\.in\(ParameterType\.HEADER\)"
        rf"\.query\((?P<q>{_IDENTIFIER})->(?P=q)\.model\((?P<m>{_IDENTIFIER})->"
        r"(?P=m)\.scalarModel\(ScalarType\.STRING\)\)\)\.build\(\)\);"
        r"return(?P=list);\}",
        _compact(method),
    )
    if match is None:
        raise ValueError(
            "Unsupported global request parameters; optional string token header required"
        )
    return (
        "@org.springframework.context.annotation.Bean\n    "
        f"public org.springdoc.core.customizers.OperationCustomizer {_PARAMETERS}() {{\n"
        "        return (operation, handlerMethod) -> {\n"
        "            if (operation.getParameters() == null || operation.getParameters().stream()\n"
        '                    .noneMatch(parameter -> "token".equals(parameter.getName())\n'
        '                            && "header".equals(parameter.getIn()))) {\n'
        f"                operation.addParametersItem(new {_MODELS}.parameters.Parameter()\n"
        '                        .name("token").in("header")\n'
        f"                        .description({match['description']}).required(false)\n"
        f"                        .schema(new {_MODELS}.media.StringSchema()));\n"
        "            }\n            return operation;\n        };\n    }"
    )


def convert_configuration(source: str) -> str:
    """Convert one recognized configuration, otherwise return unchanged or fail closed."""
    masked = _code(source)
    if not re.search(r"\bspringfox\s*\.", masked):
        return source
    imports = list(re.finditer(r"\bimport\s+(springfox\.[\w.*]+)\s*;", masked))
    if not imports or any(match[1] not in _IMPORTS for match in imports):
        raise ValueError("Unsupported Springfox imports")
    start, end, docket = _method(source, rf"public\s+Docket\s+{_IDENTIFIER}\s*\(\s*\)")
    boundary = max(
        masked.rfind("{", 0, start), masked.rfind("}", 0, start), masked.rfind(";", 0, start)
    )
    if _compact(source[boundary + 1 : start]) not in {"@Bean", "@Bean()"}:
        raise ValueError("Unsupported Docket bean annotations or missing @Bean")
    match = re.fullmatch(
        rf"publicDocket(?P<name>{_IDENTIFIER})\(\)\{{"
        r"returnnewDocket\(DocumentationType\.(?:SWAGGER_2|OAS_30)\)"
        rf"(?:\.apiInfo\((?P<before>{_IDENTIFIER})\(\)\))?"
        rf"(?:\.ignoredParameterTypes\((?P<ignored>{_IDENTIFIER}\.class"
        rf"(?:,{_IDENTIFIER}\.class)*)\))?"
        r"\.select\(\)\.apis\(RequestHandlerSelectors\."
        rf"(?:any\(\)|basePackage\((?P<package>{_STRING})\))\)"
        rf"\.paths\(PathSelectors\.(?:any\(\)|ant\((?P<path>{_STRING})\))\)"
        r"\.build\(\)"
        rf"(?:\.apiInfo\((?P<after>{_IDENTIFIER})\(\)\))?"
        rf"(?:\.globalRequestParameters\((?P<parameters>{_IDENTIFIER})\(\)\))?;\}}",
        _compact(docket),
    )
    if match is None or bool(match["before"]) == bool(match["after"]):
        raise ValueError(
            "Unsupported Docket routes, grouping or security; manual conversion required"
        )
    generated = [_SELECTION] + ([_PARAMETERS] if match["parameters"] else [])
    bean_names = [
        source[annotation.start() : annotation.end()]
        for annotation in re.finditer(
            r"@(?:org\.springframework\.context\.annotation\.)?Bean\s*\([^)]*\)",
            masked,
        )
    ]
    if any(
        re.search(rf"\b{re.escape(name)}\b", masked)
        or any(f'"{name}"' in names for names in bean_names)
        for name in generated
    ):
        raise ValueError("Generated documentation identifier collision")
    name = match["name"]
    info_name = match["before"] or match["after"]
    info_start, info_end, info = _method(
        source, rf"private\s+ApiInfo\s+{re.escape(info_name)}\s*\(\s*\)"
    )
    selection = (
        "\n\n    @org.springframework.context.annotation.Bean\n"
        f"    public org.springframework.beans.factory.InitializingBean {_SELECTION}(\n"
        "            org.springdoc.core.properties.SpringDocConfigProperties properties) {\n"
        "        return () -> {\n"
        f"            properties.setPackagesToScan(java.util.List.of({match['package'] or ''}));\n"
        f"            properties.setPathsToMatch(java.util.List.of({match['path'] or ''}));\n"
    )
    if match["ignored"]:
        ignored = ", ".join(match["ignored"].split(","))
        selection += (
            "            org.springdoc.core.utils.SpringDocUtils.getConfig()\n"
            f"                    .addRequestWrapperToIgnore({ignored});\n"
        )
    selection += "        };\n    }"
    replacement = (
        f"public {_MODELS}.OpenAPI {name}() {{\n"
        f"        return new {_MODELS}.OpenAPI().info({info_name}());\n    }}" + selection
    )
    edits = [(start, end, _comments(docket) + replacement)]
    workaround = _workaround_edit(source)
    if workaround is not None:
        edits.append(workaround)
    edits.append((info_start, info_end, _comments(info) + _metadata(info, info_name)))
    if match["parameters"]:
        param_name = match["parameters"]
        if len(re.findall(rf"\b{re.escape(param_name)}\b", masked)) != 2:
            raise ValueError("Global parameter helper is used outside the Docket")
        param_start, param_end, param_method = _method(
            source,
            rf"private\s+List\s*<\s*RequestParameter\s*>\s+{re.escape(param_name)}\s*\(\s*\)",
        )
        edits.append(
            (
                param_start,
                param_end,
                _comments(param_method) + _parameter_customizer(param_method, param_name),
            )
        )
    for item in imports:
        edits.append((item.start(), item.end(), _comments(source[item.start() : item.end()])))
    for annotation in re.finditer(r"@(?:EnableSwagger2|EnableOpenApi)\b(?:\s*\(\s*\))?", masked):
        edits.append((annotation.start(), annotation.end(), ""))
    result = source
    for begin, finish, text in sorted(edits, reverse=True):
        result = result[:begin] + text + result[finish:]
    if workaround is not None:
        result = _remove_unused_workaround_imports(result)
    # The fully qualified OpenAPI Contact type legitimately shares a legacy simple name.
    remaining = _code(result).replace(f"{_MODELS}.info.Contact", "")
    legacy = {item.rsplit(".", 1)[1] for item in _IMPORTS}
    # Leftovers mean another bean, annotation or expression needs a separate plan.
    if re.search(r"\bspringfox\s*\.", remaining) or any(
        re.search(rf"\b{word}\b", remaining) for word in legacy
    ):
        raise ValueError("Unsupported remaining Springfox configuration")
    return result
