"""Deterministic rules must prove behavior without application-name guesses."""

from pathlib import Path

import pytest
import yaml

from refinery_ai.migrations.deterministic_repair import (
    DeterministicMigrationRepairer,
    configure_boot3_test_compatibility,
)
from refinery_ai.models import RecipeRecommendation, VerificationResult


def failure(diagnostic: str) -> VerificationResult:
    return VerificationResult(
        command=["mvn", "test"], exit_code=1, stdout=diagnostic, duration_seconds=0
    )


def step(
    recipe: str = "org.openrewrite.java.spring.boot3.UpgradeSpringBoot_3_0",
) -> RecipeRecommendation:
    return RecipeRecommendation(
        recipe=recipe,
        reason="Upgrade",
        evidence=["dependency"],
        expected_benefit="Supported APIs",
        priority="high",
        confidence=1,
    )


@pytest.mark.parametrize(
    ("path", "source", "diagnostic", "recipe"),
    [
        (
            "src/main/java/inventory/jpa/StockRepositoryImpl.java",
            'query("SELECT inventory FROM Stock inventory WHERE pet_id=:id");\n',
            "InvalidDataAccessApiUsage",
            "org.openrewrite.java.spring.boot3.UpgradeSpringBoot_3_0",
        ),
        (
            "src/main/java/inventory/jdbc/StockRepositoryImpl.java",
            'query("SELECT * FROM inventory WHERE visit.pet.id=:id");\n',
            "BadSqlGrammar",
            "org.openrewrite.java.spring.boot3.UpgradeSpringBoot_3_0",
        ),
        (
            "src/main/resources/fixtures/catalog.sql",
            "INSERT INTO COMMENT (post_id, user_id, body, create_date)\n"
            "VALUES (90, 80, 'reserved identity', CURRENT_TIMESTAMP());\n",
            'NULL not allowed for column "COMMENT_ID"',
            "org.openrewrite.java.spring.boot2.UpgradeSpringBoot_2_0",
        ),
        (
            "src/main/java/inventory/InventorySwaggerConfig.java",
            "import springfox.documentation.spring.web.plugins.Docket;\n"
            "@Configuration class InventorySwaggerConfig {\n"
            "  Docket privateRoutes() { return customPolicy(); }\n}\n",
            "package springfox.documentation.spring.web.plugins does not exist",
            "org.openrewrite.java.springdoc.SpringFoxToSpringDoc",
        ),
        (
            "src/main/java/inventory/InventoryController.java",
            'class InventoryController {\n @GetMapping(value = "")\n void list() {}\n}\n',
            "Status expected:<200> but was:<400>",
            "org.openrewrite.java.spring.boot3.UpgradeSpringBoot_3_0",
        ),
        (
            "src/test/java/inventory/CatalogTest.java",
            "import static org.mockito.Mockito.*;\n"
            "class CatalogTest { void arrange() { lookup(anyString()); } }\n",
            "Tests run: 1\njava.lang.NullPointerException\n"
            " at inventory.CatalogTest.lookup(CatalogTest.java:2)",
            "org.openrewrite.java.spring.boot2.UpgradeSpringBoot_2_0",
        ),
        (
            "src/main/java/inventory/Inventory.java",
            "class Inventory { Object findByLabels(List labels, Object order) { return null; } }",
            "Operator SIMPLE_PROPERTY on labels requires a scalar argument, found interface "
            "java.util.List\nFailed to create query for method "
            "inventory.InventoryRepository.findByLabels(java.util.List,java.lang.Object)",
            "org.openrewrite.java.spring.boot2.UpgradeSpringBoot_2_0",
        ),
        (
            "src/test/resources/application.properties",
            "inventory.strict=true\n",
            "BeanCurrentlyInCreationException: unresolvable circular reference",
            "org.openrewrite.java.spring.boot2.UpgradeSpringBoot_2_6",
        ),
        (
            "src/main/java/inventory/Config.java",
            "import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;\n"
            "class Config {\n @Bean\n public BCryptPasswordEncoder bcryptEncoder() {\n"
            " return this.configuredEncoder;\n }\n}\n",
            "BeanCurrentlyInCreationException: webSecurityConfig",
            "org.openrewrite.java.spring.boot2.UpgradeSpringBoot_2_6",
        ),
        (
            "src/main/java/inventory/Registry.java",
            "import springfox.documentation.spring.web.plugins.WebMvcRequestHandlerProvider;\n"
            "class Registry {\n @Bean\n"
            " public static BeanPostProcessor springfoxHandlerProviderBeanPostProcessor() {\n"
            "   auditCustomRequests(); return new CustomProcessor();\n }\n}\n",
            "package springfox.documentation.spring.web.plugins does not exist",
            "org.openrewrite.java.springdoc.SpringFoxToSpringDoc",
        ),
    ],
)
def test_semantic_failures_defer_without_changing_sources(
    tmp_path: Path,
    path: str,
    source: str,
    diagnostic: str,
    recipe: str,
) -> None:
    file = tmp_path / path
    file.parent.mkdir(parents=True)
    file.write_text(source)

    result = DeterministicMigrationRepairer().repair(tmp_path, step(recipe), failure(diagnostic))

    assert not result.green
    assert "No deterministic migration repair matched" in result.stderr
    assert file.read_text() == source


def generator_pom(spec: str, options: str = "") -> str:
    return f"""<project>
  <properties><openapi-generator-maven-plugin.version>5.2.1</openapi-generator-maven-plugin.version></properties>
  <build><plugins><plugin>
    <groupId>org.openapitools</groupId><artifactId>openapi-generator-maven-plugin</artifactId>
    <version>6.6.0</version><configuration>
      <inputSpec>{spec}</inputSpec><generatorName>spring</generatorName>
      {options}<configOptions><useSpringBoot3>true</useSpringBoot3>
        <useBeanValidation>true</useBeanValidation></configOptions>
    </configuration>
  </plugin></plugins></build>
</project>"""


SPEC = """openapi: 3.0.3
components:
  schemas:
    Shipment:
      required: [trackingCode, nullableCode]
      properties:
        trackingCode:
          type: string
          readOnly: true
        nullableCode:
          type: string
          readOnly: true
          nullable: true
        description:
          type: string
          minLength: 1
          readOnly: true
    Warehouse:
      required: [number]
      properties:
        number:
          type: integer
          readOnly: true
"""


@pytest.mark.parametrize(
    "spec_path", ["src/main/resources/catalog.yml", "contracts/v2/shipping.yaml"]
)
def test_generator_binding_restores_validation_without_controller_names(
    tmp_path: Path,
    spec_path: str,
) -> None:
    (tmp_path / "pom.xml").write_text(generator_pom("${project.basedir}/" + spec_path))
    file = tmp_path / spec_path
    file.parent.mkdir(parents=True)
    file.write_text(SPEC)
    diagnostic = failure("WarehouseEndpointContract: Status expected:<400> but was:<201>")

    assert configure_boot3_test_compatibility(tmp_path, diagnostic)

    schemas = yaml.safe_load(file.read_text())["components"]["schemas"]
    fields = schemas["Shipment"]["properties"]
    assert (
        fields["trackingCode"]["x-field-extra-annotation"]
        == "@jakarta.validation.constraints.NotNull"
    )
    assert "x-field-extra-annotation" not in fields["nullableCode"]
    assert "x-field-extra-annotation" not in fields["description"]
    assert schemas["Shipment"]["required"] == ["trackingCode", "nullableCode"]
    assert (
        schemas["Warehouse"]["properties"]["number"]["x-field-extra-annotation"]
        == "@jakarta.validation.constraints.NotNull"
    )
    assert configure_boot3_test_compatibility(tmp_path, diagnostic) == ()


@pytest.mark.parametrize(
    "options",
    [
        "<templateDirectory>custom/templates</templateDirectory>",
        "<schemaMappings>Shipment=external.Shipment</schemaMappings>",
    ],
)
def test_custom_generator_semantics_defer(tmp_path: Path, options: str) -> None:
    file = tmp_path / "src/main/resources/catalog.yml"
    file.parent.mkdir(parents=True)
    file.write_text(SPEC)
    (tmp_path / "pom.xml").write_text(
        generator_pom("${project.basedir}/src/main/resources/catalog.yml", options)
    )
    diagnostic = failure("ShipmentRestControllerTests Status expected:<400> but was:<201>")

    assert configure_boot3_test_compatibility(tmp_path, diagnostic) == ()
    assert file.read_text() == SPEC


def test_security_manager_repair_preserves_custom_authentication_policy(tmp_path: Path) -> None:
    file = tmp_path / "src/main/java/inventory/AccessPolicy.java"
    file.parent.mkdir(parents=True)
    source = (
        """import org.springframework.context.annotation.Bean;
import org.springframework.security.config.BeanIds;
"""
        "import org.springframework.security.config.annotation.authentication.builders."
        """AuthenticationManagerBuilder;
class AccessPolicy {
    SecurityFilterChain filters;
    public void configure(AuthenticationManagerBuilder auth) throws Exception {
        auth.authenticationProvider(customProvider);
    }
    @Bean(BeanIds.AUTHENTICATION_MANAGER)
    public AuthenticationManager authenticationManagerBean() throws Exception {
        return super.authenticationManagerBean();
    }
}
"""
    )
    file.write_text(source)

    result = DeterministicMigrationRepairer().repair(
        tmp_path, step(), failure("symbol:   class AuthenticationManagerBuilder")
    )

    assert not result.green
    assert file.read_text() == source


@pytest.mark.parametrize("mode", ["managed-only", "execution-override", "plugin-template"])
def test_generator_configuration_requires_unambiguous_active_binding(
    tmp_path: Path,
    mode: str,
) -> None:
    file = tmp_path / "contracts/shipping.yml"
    file.parent.mkdir(parents=True)
    file.write_text(SPEC)
    pom = generator_pom("${project.basedir}/contracts/shipping.yml")
    if mode == "managed-only":
        pom = pom.replace("<plugins>", "<pluginManagement><plugins>").replace(
            "</plugins>", "</plugins></pluginManagement>"
        )
    elif mode == "execution-override":
        pom = pom.replace(
            "</plugin>",
            """<executions><execution><configuration>
          <inputSpec>${project.basedir}/contracts/shipping.yml</inputSpec>
          <templateDirectory>custom</templateDirectory>
        </configuration></execution></executions></plugin>""",
        )
    else:
        pom = pom.replace(
            "<configOptions>", "<configOptions><templateDirectory>custom</templateDirectory>"
        )
    (tmp_path / "pom.xml").write_text(pom)

    assert (
        configure_boot3_test_compatibility(tmp_path, failure("Status expected:<400> but was:<201>"))
        == ()
    )
    assert file.read_text() == SPEC


@pytest.mark.parametrize("library_import", [True, False])
def test_fastjson_repair_uses_library_binding_in_arbitrarily_named_source(
    tmp_path: Path,
    library_import: bool,
) -> None:
    file = tmp_path / (
        "src/main/java/inventory/Serialization.java"
        if library_import
        else "src/main/java/inventory/CacheConfig.java"
    )
    file.parent.mkdir(parents=True)
    serializer = (
        "com.alibaba.fastjson.support.spring.FastJsonRedisSerializer"
        if library_import
        else "inventory.FastJsonRedisSerializer"
    )
    source = (
        f"import {serializer};\n"
        "import com.alibaba.fastjson2.reader.ObjectReaderProvider;\n"
        "class Serialization { Object configure() {\n"
        "ObjectReaderProvider globalInstance = ObjectReaderProvider.getGlobalInstance();\n"
        "return Feature.WriteClassName;\n}}\n"
    )
    file.write_text(source)
    result = DeterministicMigrationRepairer().repair(
        tmp_path, step(), failure("ObjectReaderProvider cannot be converted to ParserConfig")
    )

    assert result.green is library_import
    if library_import:
        assert "ParserConfig globalInstance = ParserConfig.getGlobalInstance();" in file.read_text()
        assert "return SerializerFeature.WriteClassName;" in file.read_text()
    else:
        assert file.read_text() == source
