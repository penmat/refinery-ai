"""Bounded, reproducible MVC documentation migration data and source conversion."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

_TOKEN = re.compile(
    r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[A-Za-z_$][\w$]*|\d+|[^\s]'
)
_STRING = r'"(?:\\.|[^"\\])*"'


def tokens(source: str) -> list[str]:
    return [m.group() for m in _TOKEN.finditer(source) if not m.group().startswith(("//", "/*"))]


def method_span(source: str, signature: str) -> tuple[int, int]:
    matches = list(re.finditer(signature, source))
    if len(matches) != 1:
        raise ValueError("Unsupported documentation method shape")
    start = matches[0].start()
    opening = source.find("{", matches[0].end())
    if opening < 0:
        raise ValueError("Documentation method has no body")
    depth = 0
    for token in _TOKEN.finditer(source, opening):
        if token.group() == "{":
            depth += 1
        elif token.group() == "}":
            depth -= 1
            if depth == 0:
                return start, token.end()
    raise ValueError("Unclosed documentation method")


def code_only(source: str) -> str:
    return _TOKEN.sub(
        lambda m: (
            " " * len(m.group()) if m.group().startswith(("//", "/*", '"', "'")) else m.group()
        ),
        source,
    )


def convert_source(source: str, *, version: int = 1) -> str:
    """Dispatch saved conversion semantics; unversioned plans remain version one."""
    if version == 1:
        return _convert_source_v1(source)
    if version != 2:
        raise ValueError("Unknown documentation converter version")
    from refinery_ai.documentation_annotations import convert_annotations
    from refinery_ai.documentation_config import convert_configuration
    from refinery_ai.documentation_java import code_only as current_code

    result = source
    if "springfox." in current_code(source):
        result = convert_configuration(source)
    result = convert_annotations(result)
    return _convert_springdoc_references(
        result,
        additional=(
            "org.springdoc.core.properties.SpringDocConfigProperties",
            "org.springdoc.core.customizers.OperationCustomizer",
        ),
        version=2,
    )


def _convert_source_v1(source: str) -> str:
    """Only convert recognized MVC shapes; never delete an entire configuration."""
    result = source
    if "springfox." in code_only(result):
        start, end = method_span(result, r"public\s+Docket\s+\w+\s*\(\s*\)")
        method = "".join(tokens(result[start:end]))
        match = re.fullmatch(
            r"publicDocket(\w+)\(\)\{returnnewDocket\(DocumentationType\.SWAGGER_2\)"
            r"\.select\(\)\.apis\(RequestHandlerSelectors\.any\(\)\)"
            r"\.paths\(PathSelectors\.any\(\)\)\.build\(\)\.apiInfo\((\w+)\(\)\);\}",
            method,
        )
        if match is None:
            raise ValueError(
                "Unsupported Docket routes, grouping or security; manual conversion required"
            )
        docket_name, info_name = match.groups()
        result = (
            result[:start]
            + f"public OpenAPI {docket_name}() {{\n"
            + f"        return new OpenAPI().info({info_name}());\n    }}"
            + result[end:]
        )
        start, end = method_span(result, rf"private\s+ApiInfo\s+{re.escape(info_name)}\s*\(\s*\)")
        # Strip comments/whitespace between tokens, keeping literal string contents intact.
        method = "".join(tokens(result[start:end]))
        string = "(" + _STRING + ")"
        pattern = (
            rf"privateApiInfo{re.escape(info_name)}\(\)\{{returnnewApiInfo\("
            + ",".join([string] * 4)
            + r",newContact\("
            + ",".join([string] * 3)
            + r"\),"
            + ",".join([string] * 2)
            + r",Collections\.emptyList\(\)\);\}"
        )
        values = re.fullmatch(pattern, method)
        if values is None:
            raise ValueError(
                "Unsupported Swagger metadata; literal ApiInfo/Contact values required"
            )
        title, description, version, terms, name, url, email, license_name, license_url = (
            values.groups()
        )
        replacement = (
            f"private Info {info_name}() {{\n        return new Info()"
            f".title({title}).description({description}).version({version})"
            f".termsOfService({terms}).contact(new Contact()"
            f".name({name}).url({url}).email({email}))"
            f".license(new License().name({license_name}).url({license_url}));\n    }}"
        )
        result = result[:start] + replacement + result[end:]
        if "springfoxHandlerProviderBeanPostProcessor" in result:
            start, end = method_span(
                result,
                r"public\s+static\s+BeanPostProcessor\s+springfoxHandlerProviderBeanPostProcessor\s*\(\s*\)",
            )
            known = (Path(__file__).parent / "data/springfox-handler-workaround.java").read_text()
            if tokens(result[start:end]) != tokens(known):
                raise ValueError("Unsupported modified Springfox workaround; refusing to remove it")
            prefix = result[:start]
            annotation = re.search(r"@Bean\s*$", prefix)
            boundary = max(prefix.rfind("}"), prefix.rfind("{"))
            if annotation is None or tokens(prefix[boundary + 1 :]) != ["@", "Bean"]:
                raise ValueError("Unsupported workaround annotations")
            result = prefix[: annotation.start()] + result[end:]
        result = re.sub(r"(?m)^import\s+springfox\.[^;]+;[^\S\n]*\n", "", result)
        result = re.sub(r"(?m)^\s*@EnableSwagger2\s*\n", "\n", result)
        imports = "\n".join(
            "import " + name + ";"
            for name in (
                "io.swagger.v3.oas.models.OpenAPI",
                "io.swagger.v3.oas.models.info.Info",
                "io.swagger.v3.oas.models.info.Contact",
                "io.swagger.v3.oas.models.info.License",
            )
        )
        first = re.search(r"(?m)^import\s+", result)
        if first is None:
            raise ValueError("Unsupported Java imports")
        result = result[: first.start()] + imports + "\n" + result[first.start() :]
        for name in (
            "BeanPostProcessor",
            "BeansException",
            "ReflectionUtils",
            "Field",
            "List",
            "Collections",
            "RequestMappingInfoHandlerMapping",
        ):
            pattern = rf"(?m)^import\s+[\w.]+\.{name};[^\S\n]*\n"
            without = re.sub(pattern, "", result)
            if name not in tokens(without):
                result = without
        if any(
            word in tokens(result)
            for word in (
                "Docket",
                "ApiInfo",
                "RequestHandlerSelectors",
                "PathSelectors",
                "WebMvcRequestHandlerProvider",
                "WebFluxRequestHandlerProvider",
                "EnableSwagger2",
            )
        ):
            raise ValueError("Unsupported remaining Springfox configuration")
    return _convert_springdoc_references(result)


def _convert_springdoc_references(
    result: str, additional: tuple[str, ...] = (), *, version: int = 1
) -> str:
    mask = code_only
    if version == 2:
        from refinery_ai.documentation_java import code_only as mask
    replacements = {
        "org.springdoc.core.GroupedOpenApi": "org.springdoc.core.models.GroupedOpenApi",
        "org.springdoc.core.SpringDocUtils": "org.springdoc.core.utils.SpringDocUtils",
        "org.springdoc.api.annotations.ParameterObject": (
            "org.springdoc.core.annotations.ParameterObject"
        ),
    }
    masked = mask(result)
    pattern = r"org\.springdoc\.[\w.*]+"
    if version == 2:
        pattern = r"(?<![\w.$])" + pattern
    for match in reversed(list(re.finditer(pattern, masked))):
        reference = match.group()
        old = next(
            (
                name
                for name in replacements
                if reference == name or reference.startswith(name + ".")
            ),
            None,
        )
        if old:
            result = (
                result[: match.start()]
                + replacements[old]
                + reference[len(old) :]
                + result[match.end() :]
            )
        elif not any(
            reference == name or reference.startswith(name + ".")
            for name in (*replacements.values(), *additional)
        ):
            raise ValueError("Unsupported Springdoc API requires a separate migration")
    if "springfox." in mask(result) or "io.swagger.annotations." in mask(result):
        raise ValueError("Unsupported remaining legacy Swagger annotations")
    return result


class SourceEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    converter_version: Literal[1, 2] = 1
    path: str
    before: str
    after: str

    @model_validator(mode="after")
    def valid(self) -> Self:
        p = Path(self.path)
        if (
            p.is_absolute()
            or ".." in p.parts
            or not self.path.startswith("src/main/java/")
            or p.suffix != ".java"
        ):
            raise ValueError("Documentation source path must be within src/main/java")
        if (
            self.before == self.after
            or convert_source(self.before, version=self.converter_version) != self.after
        ):
            raise ValueError("Documentation source edit is not the bounded conversion")
        return self


class DocumentationPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1, 2] = 1
    stack: Literal["springfox", "springdoc1"]
    target_boot: str
    springdoc_version: str
    generator_version: Literal["6.6.0"] = "6.6.0"
    provenance: dict[str, Any]
    sources: list[SourceEdit] = Field(default_factory=list)

    @model_validator(mode="after")
    def valid(self) -> Self:
        if not re.fullmatch(r"3\.5\.\d+", self.target_boot) or not re.fullmatch(
            r"2\.8\.\d+", self.springdoc_version
        ):
            raise ValueError(
                "Documentation migration requires exact compatible Boot 3.5/Springdoc 2.8 versions"
            )
        if self.provenance.get("version") != self.springdoc_version:
            raise ValueError("Documentation version provenance does not match the selected release")
        if len({s.path for s in self.sources}) != len(self.sources):
            raise ValueError("Duplicate source edits")
        if any(s.converter_version != self.schema_version for s in self.sources):
            raise ValueError("Source converter version differs from documentation plan")
        return self


def prepare_documentation_edits(
    root: Path,
    payload: dict[str, Any],
    *,
    after_rewrite: bool = False,
    migrate_jakarta: bool = False,
) -> dict[Path, str]:
    """Validate every edit before writing; preserve Boot changes already made by OpenRewrite."""
    import xml.etree.ElementTree as ET

    from refinery_ai.discovery import discover

    plan = DocumentationPlan.model_validate(payload)
    changes: dict[Path, str] = {}
    for edit in plan.sources:
        path = root / edit.path
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("Documentation source path escapes the repository")
        current = path.read_text()
        if current not in {edit.before, edit.after}:
            from refinery_ai.documentation_composition import matches_rewritten_source

            if not (
                plan.schema_version == 2
                and after_rewrite
                and any(
                    matches_rewritten_source(saved, current, migrate_jakarta=migrate_jakarta)
                    for saved in (edit.before, edit.after)
                )
            ):
                raise ValueError(f"Documentation source changed since planning: {edit.path}")
            converted = convert_source(current, version=2)
            if not matches_rewritten_source(edit.after, converted, migrate_jakarta=migrate_jakarta):
                raise ValueError(f"Documentation rewrite composition differs: {edit.path}")
        else:
            converted = edit.after
        if current != converted:
            changes[path] = converted
    known = {edit.path for edit in plan.sources}
    if plan.schema_version == 2:
        from refinery_ai.documentation_ownership import validate_documentation_ownership

        validate_documentation_ownership(
            {
                path.relative_to(root).as_posix(): path.read_text()
                for path in (root / "src/main/java").rglob("*.java")
                if not path.is_symlink()
            },
            converted_paths={
                edit.path
                for edit in plan.sources
                if "refineryDocumentationSelection(" in edit.after
            },
        )
    for path in (root / "src/main/java").rglob("*.java"):
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("Documentation source path escapes the repository")
        current = path.read_text()
        if (
            convert_source(current, version=plan.schema_version) != current
            and path.relative_to(root).as_posix() not in known
        ):
            raise ValueError("Unplanned legacy documentation source")
    pom = root / "pom.xml"
    if pom.is_symlink():
        raise ValueError("Documentation POM cannot be a symlink")
    text = pom.read_text()
    tree = ET.fromstring(text, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
    if (
        tree.findall(".//{*}modules")
        or tree.findall(".//{*}profiles")
        or any(p.name == "pom.xml" and p != Path("pom.xml") for p in discover(root).build_files)
    ):
        raise ValueError("Documentation migration requires a single-module POM")
    ns = tree.tag.partition("}")[0] + "}" if tree.tag.startswith("{") else ""
    if ns:
        ET.register_namespace("", ns[1:-1])

    def set_text(parent: ET.Element, name: str, value: str) -> None:
        child = parent.find(ns + name)
        if child is None:
            child = ET.SubElement(parent, ns + name)
        child.text = value

    dependencies = tree.find(ns + "dependencies")
    if dependencies is None:
        raise ValueError("Documentation dependencies disappeared")
    changed = False
    starter = None
    legacy = False
    if plan.schema_version == 2:
        fox = [d for d in dependencies if d.findtext(ns + "groupId") == "io.springfox"]
        artifacts = [d.findtext(ns + "artifactId") for d in fox]
        allowed = [{"springfox-boot-starter"}, {"springfox-swagger2", "springfox-swagger-ui"}]
        if fox and (set(artifacts) not in allowed or len(set(artifacts)) != len(artifacts)):
            raise ValueError("Unsupported or mixed Springfox dependency ownership")
        properties = {
            c.tag.removeprefix(ns): c.text
            for c in tree.findall(ns + "properties/*")
            if isinstance(c.tag, str)
        }
        versions = set()
        for dependency in fox:
            value = dependency.findtext(ns + "version")
            seen = set()
            while value and value.startswith("${") and value.endswith("}") and value not in seen:
                seen.add(value)
                value = properties.get(value[2:-1])
            if value is None or not re.fullmatch(r"\d+\.\d+\.\d+", value):
                raise ValueError("Unresolved Springfox dependency version")
            versions.add(value)
        if len(versions) > 1:
            raise ValueError("Conflicting Springfox dependency versions")
    for dep in list(dependencies):
        group = dep.findtext(ns + "groupId")
        artifact = dep.findtext(ns + "artifactId", "")
        if group in {"io.springfox", "org.springdoc"} and (
            dep.findtext(ns + "scope", "compile") != "compile"
            or any(
                dep.find(ns + tag) is not None
                for tag in ("exclusions", "optional", "classifier", "type")
            )
        ):
            raise ValueError("Unsupported documentation dependency customization")
        if (
            group == "io.springfox"
            and artifact != "springfox-boot-starter"
            and plan.schema_version == 1
        ):
            raise ValueError("Unsupported Springfox dependency")
        if group == "org.springdoc" and artifact == "springdoc-openapi-starter-webmvc-ui":
            if starter is not None:
                raise ValueError("Duplicate documentation starter")
            starter = dep
        elif group == "io.springfox" or (
            group == "org.springdoc" and artifact == "springdoc-openapi-ui"
        ):
            if (
                dep.findtext(ns + "scope", "compile") != "compile"
                or dep.find(ns + "exclusions") is not None
                or dep.find(ns + "optional") is not None
            ):
                raise ValueError("Unsupported documentation dependency customization")
            observed_stack = "springfox" if group == "io.springfox" else "springdoc1"
            if plan.stack != observed_stack:
                raise ValueError("Documentation stack changed since planning")
            dependencies.remove(dep)
            changed = legacy = True
        elif group in {"io.swagger", "io.swagger.core.v3"}:
            raise ValueError("Explicit Swagger ownership requires a separate compatibility plan")
        elif group == "org.springdoc":
            raise ValueError("Unsupported mixed documentation dependencies")
    if starter is not None and legacy:
        raise ValueError("Mixed legacy and current documentation dependencies")
    if starter is None:
        if not legacy:
            raise ValueError("Expected documentation dependency disappeared")
        starter = ET.SubElement(dependencies, ns + "dependency")
        set_text(starter, "groupId", "org.springdoc")
        set_text(starter, "artifactId", "springdoc-openapi-starter-webmvc-ui")
    if starter.findtext(ns + "version") != plan.springdoc_version:
        set_text(starter, "version", plan.springdoc_version)
        changed = True
    direct_plugins = tree.findall(ns + "build/" + ns + "plugins/" + ns + "plugin")
    plugins = [
        p
        for p in tree.findall(".//" + ns + "plugin")
        if p.findtext(ns + "artifactId") == "openapi-generator-maven-plugin"
    ]
    if len(plugins) > 1 or any(p not in direct_plugins for p in plugins):
        raise ValueError("Unsupported OpenAPI generator plugin ownership")
    properties = {
        c.tag.removeprefix(ns): c.text or ""
        for c in tree.findall(ns + "properties/*")
        if isinstance(c.tag, str)
    }

    def resolve(value: str | None) -> str | None:
        seen = set()
        while value and value.startswith("${") and value.endswith("}") and value not in seen:
            seen.add(value)
            value = properties.get(value[2:-1])
        return value

    for plugin in plugins:
        if plugin.findtext(ns + "groupId") != "org.openapitools":
            raise ValueError("Unsupported OpenAPI generator plugin owner")
        base = plugin.find(ns + "configuration")
        inherited = base.findtext(ns + "generatorName") if base is not None else None
        executions = plugin.findall(ns + "executions/" + ns + "execution")
        configs = []
        if base is not None:
            configs.append(base)
        for execution in executions:
            config = execution.find(ns + "configuration")
            effective = (
                config.findtext(ns + "generatorName", inherited)
                if config is not None
                else inherited
            )
            if resolve(effective) != "spring":
                raise ValueError("Unsupported OpenAPI generator configuration")
            if config is not None:
                configs.append(config)
        if (
            not configs
            or (not executions and resolve(inherited) != "spring")
            or (inherited is not None and resolve(inherited) != "spring")
        ):
            raise ValueError("Unsupported OpenAPI generator configuration")
        if plugin.findtext(ns + "version") != plan.generator_version:
            set_text(plugin, "version", plan.generator_version)
            changed = True
        for config in configs:
            options = config.find(ns + "configOptions")
            if options is None:
                options = ET.SubElement(config, ns + "configOptions")
            if options.findtext(ns + "useSpringBoot3") != "true":
                set_text(options, "useSpringBoot3", "true")
                changed = True
    if changed:
        changes[pom] = ET.tostring(tree, encoding="unicode") + "\n"
    return changes
