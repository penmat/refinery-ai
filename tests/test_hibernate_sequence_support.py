from pathlib import Path

import pytest
import yaml

from refinery_ai import hibernate_sequence_support


def project(root: Path) -> tuple[Path, Path, Path]:
    (root / "pom.xml").write_text("""<project><dependencies>
      <dependency><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-data-jpa</artifactId></dependency>
      <dependency><groupId>org.flywaydb</groupId><artifactId>flyway-core</artifactId></dependency>
    </dependencies></project>""")
    java = root / "src/main/java/Profile.java"
    java.parent.mkdir(parents=True)
    java.write_text("""import javax.persistence.*;
@Entity @Table(name = "profiles")
class Profile {
    @Id @GeneratedValue(strategy = GenerationType.AUTO) private Long id;
}
""")
    resources = root / "src/main/resources"
    sql = resources / "db/migration/V1__init.sql"
    sql.parent.mkdir(parents=True)
    sql.write_text(
        "CREATE SEQUENCE hibernate_sequence;\n"
        "CREATE TABLE profiles (id BIGINT NOT NULL PRIMARY KEY);"
    )
    config = resources / "application.yml"
    config.write_text(
        "# application settings\nspring:\n  jpa:\n    hibernate:\n      ddl-auto: validate\n"
    )
    return java, sql, config


def test_preserves_shared_flyway_sequence_for_numeric_implicit_ids(tmp_path: Path):
    _, sql, config = project(tmp_path)
    before = sql.read_bytes()
    changes = hibernate_sequence_support.prepare_hibernate_sequence_edits(tmp_path)
    assert set(changes) == {config}
    jpa = yaml.safe_load(changes[config])["spring"]["jpa"]
    assert jpa["properties"]["hibernate.id.db_structure_naming_strategy"] == "single"
    assert jpa["hibernate"]["ddl-auto"] == "validate"
    assert "# application settings" in changes[config]
    assert sql.read_bytes() == before
    config.write_text(changes[config])
    assert hibernate_sequence_support.prepare_hibernate_sequence_edits(tmp_path) == {}


@pytest.mark.parametrize(
    "extra",
    [
        "CREATE SEQUENCE profiles_seq;",
        "ALTER SEQUENCE hibernate_sequence INCREMENT BY 50;",
        "DROP SEQUENCE hibernate_sequence;",
    ],
)
def test_ambiguous_migration_history_never_changes_config(tmp_path: Path, extra: str):
    _, sql, config = project(tmp_path)
    before = config.read_text()
    sql.write_text(sql.read_text() + extra)
    with pytest.raises(ValueError, match="Hibernate sequence"):
        hibernate_sequence_support.prepare_hibernate_sequence_edits(tmp_path)
    assert config.read_text() == before


def test_explicit_entity_generator_requires_review(tmp_path: Path):
    java, _, _ = project(tmp_path)
    java.write_text(
        java.read_text().replace(
            "GenerationType.AUTO", 'GenerationType.SEQUENCE, generator="custom"'
        )
    )
    with pytest.raises(ValueError, match="Hibernate sequence"):
        hibernate_sequence_support.prepare_hibernate_sequence_edits(tmp_path)


def test_conflicting_profile_naming_strategy_requires_review(tmp_path: Path):
    _, _, config = project(tmp_path)
    config.with_name("application-prod.properties").write_text(
        "spring.jpa.properties.hibernate.id.db_structure_naming_strategy=standard\n"
    )
    with pytest.raises(ValueError, match="Hibernate sequence"):
        hibernate_sequence_support.prepare_hibernate_sequence_edits(tmp_path)


def test_sequence_mention_in_application_strings_or_sql_comments_is_not_a_migration(tmp_path: Path):
    _, sql, _ = project(tmp_path)
    sql.write_text(
        "-- CREATE SEQUENCE hibernate_sequence;\nSELECT 'CREATE SEQUENCE hibernate_sequence;';"
    )
    assert hibernate_sequence_support.prepare_hibernate_sequence_edits(tmp_path) == {}


def test_custom_identifier_type_whose_name_begins_with_long_is_rejected(tmp_path: Path):
    java, _, _ = project(tmp_path)
    java.write_text(java.read_text().replace("private Long id", "private LongIdentifier id"))
    with pytest.raises(ValueError, match="Hibernate sequence"):
        hibernate_sequence_support.prepare_hibernate_sequence_edits(tmp_path)


def test_malformed_profile_is_reported_as_unsupported_without_exposing_values(tmp_path: Path):
    _, _, config = project(tmp_path)
    config.with_name("application-prod.yml").write_text("private: [synthetic-example\n")
    with pytest.raises(ValueError, match="Unsupported Hibernate sequence") as failure:
        hibernate_sequence_support.prepare_hibernate_sequence_edits(tmp_path)
    assert "synthetic-example" not in str(failure.value)


@pytest.mark.parametrize(
    "override",
    [
        "spring.jpa.properties.hibernate.id.db_structure_naming_strategy standard",
        "spring.jpa.hibernate.ddl-auto update",
        "spring.jpa.properties[hibernate.id.db_structure_naming_strategy]=standard",
        r"spring.jpa.properties.hibernate.id.db\u005fstructure\u005fnaming\u005fstrategy=standard",
        "spring.config.import=optional:file:/tmp/other.properties",
        "spring.profiles.include other",
    ],
)
def test_effective_profile_schema_overrides_block(tmp_path: Path, override: str):
    _, _, config = project(tmp_path)
    config.with_name("application-test.properties").write_text(override + "\n")
    with pytest.raises(ValueError, match="Unsupported Hibernate sequence"):
        hibernate_sequence_support.prepare_hibernate_sequence_edits(tmp_path)
