"""Standard identity support is based on mappings, not application identities."""

import pytest

from refinery_ai.discovery import discover
from refinery_ai.modernization.boot_capabilities import discover_boot_gaps


def project(root, source, namespace="javax", filename="domain/Record.java"):
    (root / "pom.xml").write_text(
        "<project><modelVersion>4.0.0</modelVersion><parent>"
        "<groupId>org.springframework.boot</groupId>"
        "<artifactId>spring-boot-starter-parent</artifactId><version>2.7.18</version>"
        "</parent><dependencies><dependency><groupId>org.springframework.boot</groupId>"
        "<artifactId>spring-boot-starter-data-jpa</artifactId></dependency>"
        "</dependencies></project>"
    )
    path = root / "src/main/java" / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source.replace("PERSISTENCE", namespace + ".persistence"))
    return path


IDENTITY = """import PERSISTENCE.*;
@Entity class Record {
    @Id @GeneratedValue(strategy = GenerationType.IDENTITY) private Long key;
}
"""


@pytest.mark.parametrize("namespace", ["javax", "jakarta"])
@pytest.mark.parametrize(
    "source",
    [
        IDENTITY,
        IDENTITY.replace("@Entity class Record", "@MappedSuperclass abstract class Root")
        + "@Entity class Delivery extends Root {}",
        """import PERSISTENCE.*;
        @Entity class Item {
            private Integer id;
            @GeneratedValue(strategy=GenerationType.IDENTITY) @Id
            public Integer getId() { return id; }
        }""",
        """@PERSISTENCE.Entity class Asset {
            @PERSISTENCE.Id
            @PERSISTENCE.GeneratedValue(strategy=PERSISTENCE.GenerationType.IDENTITY)
            protected long identifier;
        }""",
        """import PERSISTENCE.Entity;
        import PERSISTENCE.Id;
        import PERSISTENCE.GeneratedValue;
        import static PERSISTENCE.GenerationType.IDENTITY;
        @Entity class Package {
            @Id @GeneratedValue(strategy=IDENTITY) @PERSISTENCE.Column(name="id") Long id;
        }""",
    ],
)
def test_standard_identity_needs_no_manual_manifest(tmp_path, source, namespace):
    path = project(tmp_path, source, namespace)
    before = path.read_bytes()
    assert discover_boot_gaps(discover(tmp_path), "3.5.16") == []
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "source",
    [
        IDENTITY.replace("GenerationType.IDENTITY", "GenerationType.AUTO"),
        IDENTITY.replace("strategy = GenerationType.IDENTITY", ""),
        IDENTITY.replace("GenerationType.IDENTITY", "GenerationType.SEQUENCE"),
        IDENTITY.replace("GenerationType.IDENTITY", 'GenerationType.IDENTITY, generator="named"'),
        IDENTITY + "@Entity class Other { @Id @GeneratedValue Long id; }",
        IDENTITY
        + '@org.hibernate.annotations.GenericGenerator(name="custom", strategy="custom")'
        + " class Custom {}",
        IDENTITY.replace("import PERSISTENCE.*;", "import other.*;"),
        IDENTITY + "class Other { @javax.persistence.custom.GeneratedValue Long id; }",
        IDENTITY + "@interface GeneratedValue { GenerationType strategy(); }",
        IDENTITY.replace("@Id @GeneratedValue", "@GeneratedValue"),
        IDENTITY.replace("@Id @GeneratedValue", "@EmbeddedId @GeneratedValue"),
        IDENTITY.replace("@Entity", "@Entity @IdClass(Key.class)"),
        IDENTITY.replace("@Id @GeneratedValue", "@Id Long other; @GeneratedValue"),
        IDENTITY.replace(
            "@Id @GeneratedValue",
            "@Id @org.hibernate.annotations.IdGeneratorType(Custom.class) @GeneratedValue",
        ),
        IDENTITY.replace("@Entity", "@interface Fake {} @Fake"),
        IDENTITY.replace("private Long key", "private String key"),
        IDENTITY.replace(
            "import PERSISTENCE.*;", "import PERSISTENCE.*; import other.GeneratedValue;"
        ),
    ],
)
def test_unknown_or_mixed_mapping_keeps_verification_gap(tmp_path, source):
    project(tmp_path, source)
    assert any(
        gap.capability == "hibernate-identifiers"
        for gap in discover_boot_gaps(discover(tmp_path), "3.5.16")
    )


@pytest.mark.parametrize("filename", ["orm.xml", "persistence.xml", "mapping.hbm.xml"])
def test_xml_mapping_cannot_be_overridden_by_java_identity(tmp_path, filename):
    project(tmp_path, IDENTITY)
    mapping = tmp_path / "src/main/resources/META-INF" / filename
    mapping.parent.mkdir(parents=True)
    mapping.write_text("<mapping/>")
    assert any(
        gap.capability == "hibernate-identifiers"
        for gap in discover_boot_gaps(discover(tmp_path), "3.5.16")
    )


def test_identity_decoy_does_not_hide_auto_mapping(tmp_path):
    source = IDENTITY.replace("GenerationType.IDENTITY", "GenerationType.AUTO")
    source += "\n// @GeneratedValue(strategy=GenerationType.IDENTITY)\n"
    source += 'class Text { String example = "@GeneratedValue(strategy=GenerationType.IDENTITY)"; }'
    project(tmp_path, source)
    assert any(
        g.capability == "hibernate-identifiers"
        for g in discover_boot_gaps(discover(tmp_path), "3.5.16")
    )


def test_identity_mapping_does_not_hide_source_escape(tmp_path):
    path = project(tmp_path, IDENTITY)
    path.unlink()
    path.symlink_to(__file__)
    with pytest.raises(ValueError, match="symlinked"):
        discover_boot_gaps(discover(tmp_path), "3.5.16")


def test_nonstandard_xml_filename_still_requires_verification(tmp_path):
    project(tmp_path, IDENTITY)
    mapping = tmp_path / "src/main/resources/identifiers.xml"
    mapping.parent.mkdir(parents=True)
    mapping.write_text('<entity-mappings xmlns="https://jakarta.ee/xml/ns/persistence/orm"/>')
    assert any(
        g.capability == "hibernate-identifiers"
        for g in discover_boot_gaps(discover(tmp_path), "3.5.16")
    )


def test_configured_external_mapping_still_requires_verification(tmp_path):
    project(tmp_path, IDENTITY)
    config = tmp_path / "src/main/resources/application.properties"
    config.parent.mkdir(parents=True)
    config.write_text("spring.jpa.mapping-resources=${CUSTOM_MAPPING}\n")
    assert any(
        g.capability == "hibernate-identifiers"
        for g in discover_boot_gaps(discover(tmp_path), "3.5.16")
    )
