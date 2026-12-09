import pytest

from refinery_ai.migrations.deterministic_repair import configure_boot3_test_compatibility
from refinery_ai.models import VerificationResult


def write(root, name, source):
    path = root / "src/main/java" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)
    return path


def repair(root, diagnostic):
    return configure_boot3_test_compatibility(
        root,
        VerificationResult(
            command=["mvn", "test"],
            exit_code=1,
            stdout=diagnostic,
            duration_seconds=0,
        ),
    )


def mapping(root, namespace="jakarta"):
    prefix = f"package sample; import {namespace}.persistence.*; "
    write(root, "Root.java", prefix + "@MappedSuperclass class Root { @Id Long key; }")
    write(root, "Customer.java", prefix + "@Entity class Customer extends Root {}")
    write(
        root,
        "Shipment.java",
        prefix
        + """@Entity(name="Parcel") class Shipment extends Root {
        @ManyToOne @JoinColumn(name="receiver_fk") Customer receiver;
        @Column(name="tracking_code") String tracking;
    }""",
    )
    return write(
        root,
        "Storage.java",
        prefix
        + """class Storage {
        @PersistenceContext EntityManager manager;
        void purge(Long id) {
            manager.createQuery("DELETE FROM Parcel s WHERE receiver_fk=" + id).executeUpdate();
        manager.createNativeQuery("DELETE FROM parcels WHERE receiver_fk=" + id).executeUpdate();
        }
    }""",
    )


@pytest.mark.parametrize("namespace", ["javax", "jakarta"])
def test_query_repair_derives_entity_alias_relationship_and_inherited_id(tmp_path, namespace):
    path = mapping(tmp_path, namespace)
    assert repair(tmp_path, "Could not interpret path expression 'receiver_fk'")
    assert "DELETE FROM Parcel s WHERE s.receiver.key=" in path.read_text()
    assert 'createNativeQuery("DELETE FROM parcels WHERE receiver_fk=' in path.read_text()
    assert not repair(tmp_path, "Could not interpret path expression 'receiver_fk'")


def test_basic_column_and_parameter_are_not_confused(tmp_path):
    path = mapping(tmp_path)
    path.write_text(
        path.read_text().replace(
            "DELETE FROM Parcel s WHERE receiver_fk=",
            "SELECT s FROM Parcel s WHERE tracking_code=:tracking_code",
        )
    )
    repair(tmp_path, "Could not interpret path expression 'tracking_code'")
    assert "WHERE s.tracking=:tracking_code" in path.read_text()


@pytest.mark.parametrize(
    "mutation",
    [
        "unknown_target",
        "ambiguous_column",
        "custom_access",
        "xml",
        "fake_entity",
        "not_entity_manager",
        "subquery",
        "comment",
        "wrong_diagnostic",
        "referenced_non_id",
    ],
)
def test_query_repair_declines_unproved_semantics(tmp_path, mutation):
    path = mapping(tmp_path)
    entity = tmp_path / "src/main/java/Shipment.java"
    source = entity.read_text()
    diagnostic = "Could not interpret path expression 'receiver_fk'"
    if mutation == "unknown_target":
        source = source.replace("Customer receiver", "Unknown receiver")
    elif mutation == "ambiguous_column":
        source = source.replace(
            "String tracking;", 'String tracking; @Column(name="receiver_fk") Long duplicate;'
        )
    elif mutation == "custom_access":
        source = source.replace("@Entity(", "@Access(AccessType.PROPERTY) @Entity(")
    elif mutation == "xml":
        (tmp_path / "orm.xml").write_text("<entity-mappings/>")
    elif mutation == "fake_entity":
        source = source.replace(
            "import jakarta.persistence.*;", "import jakarta.persistence.*; import other.Entity;"
        )
    elif mutation == "not_entity_manager":
        path.write_text(path.read_text().replace("EntityManager manager", "Other manager"))
    elif mutation == "subquery":
        path.write_text(
            path.read_text().replace(
                "WHERE receiver_fk=", "WHERE key IN (SELECT key FROM Parcel WHERE receiver_fk="
            )
        )
    elif mutation == "comment":
        path.write_text(path.read_text().replace("manager.createQuery", "//manager.createQuery"))
    elif mutation == "wrong_diagnostic":
        diagnostic = "Could not interpret path expression 'unrelated'"
    elif mutation == "referenced_non_id":
        source = source.replace(
            'name="receiver_fk"', 'name="receiver_fk", referencedColumnName="external_key"'
        )
    entity.write_text(source)
    before = path.read_text()
    repair(tmp_path, diagnostic)
    assert path.read_text() == before


CONTROLLER = """package web;
import org.springframework.web.bind.annotation.*;
import org.springframework.security.access.prepost.PreAuthorize;
@RestController @RequestMapping("/deliveries")
class Endpoint {
    @PreAuthorize("hasRole('ADMIN')")
    @RequestMapping(value="", method=RequestMethod.GET, produces="application/json")
    public Object list() { return null; }
    @PostMapping(value="") public void create() {}
    @GetMapping("/{key}") public void detail() {}
}
"""


def test_route_repair_requires_diagnosed_path_and_keeps_policy(tmp_path):
    path = write(tmp_path, "Endpoint.java", CONTROLLER)
    assert repair(tmp_path, "No mapping for GET /deliveries/")
    result = path.read_text()
    assert 'value={"", "/"}, method=RequestMethod.GET, produces="application/json"' in result
    assert "@PreAuthorize(\"hasRole('ADMIN')\")" in result
    assert '@PostMapping(value="")' in result
    assert '@GetMapping("/{key}")' in result
    assert not repair(tmp_path, "No mapping for GET /deliveries/")


@pytest.mark.parametrize(
    "mutation",
    [
        "wrong_route",
        "wrong_verb",
        "status_only",
        "custom_matcher",
        "fake_mapping",
        "array_prefix",
        "duplicate_route",
        "comment",
    ],
)
def test_route_repair_declines_ambiguous_or_unrelated_requests(tmp_path, mutation):
    path = write(tmp_path, "Endpoint.java", CONTROLLER)
    diagnostic = "No mapping for GET /deliveries/"
    if mutation == "wrong_route":
        diagnostic = "No mapping for GET /unknown/"
    if mutation == "wrong_verb":
        diagnostic = "No mapping for DELETE /deliveries/"
    if mutation == "status_only":
        diagnostic = "Status expected:<200> but was:<400>"
    if mutation == "custom_matcher":
        write(
            tmp_path,
            "Config.java",
            "class Config { void setup() { matcher.setUseTrailingSlashMatch(false); } }",
        )
    if mutation == "fake_mapping":
        path.write_text(
            CONTROLLER.replace("package web;", "package web; import fake.RequestMapping;")
        )
    if mutation == "array_prefix":
        path.write_text(
            CONTROLLER.replace(
                '@RequestMapping("/deliveries")', '@RequestMapping({"/deliveries", "/other"})'
            )
        )
    if mutation == "duplicate_route":
        write(tmp_path, "Other.java", CONTROLLER.replace("class Endpoint", "class Other"))
    if mutation == "comment":
        path.write_text("/*" + CONTROLLER + "*/")
    before = path.read_text()
    repair(tmp_path, diagnostic)
    assert path.read_text() == before


def test_runner_recognizes_source_supported_repairs_without_mutating(tmp_path):
    from refinery_ai.migrations.deterministic_repair import springdoc_repair_applicable

    path = mapping(tmp_path)
    before = path.read_bytes()
    failure = VerificationResult(
        command=["test"],
        exit_code=1,
        duration_seconds=0,
        stdout="Could not interpret path expression 'receiver_fk'",
    )
    assert springdoc_repair_applicable(tmp_path, failure)
    assert path.read_bytes() == before


def bulk_delete(root):
    path = mapping(root)
    base = root / "src/main/java/Root.java"
    base.write_text(
        base.read_text().replace(
            "@Id Long key;", "@Id Long key; public Long getKey() { return this.key; }"
        )
    )
    path.write_text("""package sample; import jakarta.persistence.*;
    class Storage { @PersistenceContext EntityManager manager;
      public void purge(Customer receiver) {
        manager.remove(manager.contains(receiver) ? receiver : manager.merge(receiver));
        Long key = receiver.getKey();
        manager.createQuery("DELETE FROM Parcel p WHERE p.receiver.key=" + key).executeUpdate();
        manager.createQuery("DELETE FROM Customer c WHERE key=" + key).executeUpdate();
      }
    }""")
    return path


TRANSIENT = (
    "TransientObjectException: persistent instance references an unsaved transient "
    "instance of 'sample.Customer'"
)


def test_redundant_entity_remove_is_replaced_by_identity_scoped_eviction(tmp_path):
    path = bulk_delete(tmp_path)
    assert repair(tmp_path, TRANSIENT)
    source = path.read_text()
    assert "manager.remove(" not in source
    assert "manager.detach(manager.getReference(Customer.class, key));" in source
    assert "manager.clear(" not in source
    assert source.index("DELETE FROM Parcel") < source.index("DELETE FROM Customer")
    assert not repair(tmp_path, TRANSIENT)


@pytest.mark.parametrize(
    "unsafe",
    [
        "cascade",
        "callback",
        "version",
        "wrong_identity",
        "no_bulk",
        "reassigned_id",
        "wrong_entity",
        "computed_getter",
    ],
)
def test_bulk_delete_refuses_behavior_it_cannot_preserve(tmp_path, unsafe):
    path = bulk_delete(tmp_path)
    entity = tmp_path / "src/main/java/Customer.java"
    if unsafe == "cascade":
        entity.write_text(
            entity.read_text().replace(
                "{}",
                "{ @OneToMany(cascade=CascadeType.REMOVE) java.util.List<Shipment> shipments; }",
            )
        )
    elif unsafe == "callback":
        entity.write_text(entity.read_text().replace("{}", "{ @PreRemove void audit() {} }"))
    elif unsafe == "version":
        entity.write_text(entity.read_text().replace("{}", "{ @Version int version; }"))
    elif unsafe == "wrong_identity":
        path.write_text(
            path.read_text().replace("Customer c WHERE key=", "Customer c WHERE other=")
        )
    elif unsafe == "no_bulk":
        path.write_text(path.read_text().replace("DELETE FROM Customer", "SELECT c FROM Customer"))
    elif unsafe == "reassigned_id":
        path.write_text(
            path.read_text().replace(
                "key = receiver.getKey();", "key = receiver.getKey(); key = 99L;"
            )
        )
    elif unsafe == "wrong_entity":
        path.write_text(
            path.read_text().replace("purge(Customer receiver)", "purge(Shipment receiver)")
        )
    elif unsafe == "computed_getter":
        base = tmp_path / "src/main/java/Root.java"
        base.write_text(base.read_text().replace("return this.key;", "return this.key + 1;"))
    before = path.read_text()
    repair(tmp_path, TRANSIENT)
    assert path.read_text() == before


def test_nonliteral_reference_column_cannot_be_treated_as_default(tmp_path):
    path = mapping(tmp_path)
    entity = tmp_path / "src/main/java/Shipment.java"
    entity.write_text(
        entity.read_text().replace(
            'name="receiver_fk"', 'name="receiver_fk", referencedColumnName=EXTERNAL_COLUMN'
        )
    )
    before = path.read_text()
    repair(tmp_path, "Could not interpret path expression 'receiver_fk'")
    assert path.read_text() == before


def test_bulk_delete_does_not_evict_a_computed_identity(tmp_path):
    path = bulk_delete(tmp_path)
    path.write_text(
        path.read_text().replace("key = receiver.getKey();", "key = receiver.getKey(); key *= 2;")
    )
    before = path.read_text()
    repair(tmp_path, TRANSIENT)
    assert path.read_text() == before


@pytest.mark.parametrize(
    "case",
    ["conditional", "reassigned_argument", "string_decoy", "modifier_version", "subtype_callback"],
)
def test_bulk_review_refusals(tmp_path, case):
    path = bulk_delete(tmp_path)
    if case == "conditional":
        path.write_text(
            path.read_text().replace(
                'manager.createQuery("DELETE FROM Customer',
                'if (allowBulk()) manager.createQuery("DELETE FROM Customer',
            )
        )
    elif case == "reassigned_argument":
        path.write_text(
            path.read_text().replace(
                "Long key = receiver.getKey();",
                "receiver = another(); Long key = receiver.getKey();",
            )
        )
    elif case == "string_decoy":
        path.write_text(
            path.read_text().replace(
                "Long key = receiver.getKey();",
                'Long key = 99L; String trace = "Longkey=receiver.getKey();";',
            )
        )
    elif case == "modifier_version":
        entity = tmp_path / "src/main/java/Customer.java"
        entity.write_text(entity.read_text().replace("{}", "{private @Version Long revision;}"))
    else:
        write(
            tmp_path,
            "Vip.java",
            "package sample; import jakarta.persistence.*; "
            "@Entity class Vip extends Customer { @PreRemove void audit() {} }",
        )
    before = path.read_bytes()
    repair(tmp_path, TRANSIENT)
    assert path.read_bytes() == before


@pytest.mark.parametrize("case", ["security", "dotted_request", "method_only", "array_alias"])
def test_route_review_refusals(tmp_path, case):
    path = write(tmp_path, "Endpoint.java", CONTROLLER)
    diagnostic = "No mapping for GET /deliveries/"
    if case == "security":
        write(
            tmp_path,
            "Security.java",
            """class Security { void configure() { http.authorizeHttpRequests(
                a -> a.requestMatchers("/deliveries").hasRole("ADMIN")
                .anyRequest().permitAll()); } }""",
        )
    elif case == "dotted_request":
        diagnostic = "No mapping for GET /deliveries/.well-known"
    elif case == "method_only":
        write(
            tmp_path,
            "Other.java",
            "import org.springframework.web.bind.annotation.*; "
            '@RestController class Other { @GetMapping("/deliveries/") void handle(){} }',
        )
    else:
        write(
            tmp_path,
            "Other.java",
            "import org.springframework.web.bind.annotation.*; "
            '@RestController class Other { @GetMapping({"/other", "/deliveries/"})'
            " void handle(){} }",
        )
    before = path.read_bytes()
    repair(tmp_path, diagnostic)
    assert path.read_bytes() == before


@pytest.mark.parametrize("case", ["shadow_annotation", "loop_receiver", "constant_id_column"])
def test_query_review_refusals(tmp_path, case):
    path = mapping(tmp_path)
    if case == "shadow_annotation":
        write(
            tmp_path,
            "JoinColumn.java",
            "package sample; public @interface JoinColumn { String name(); }",
        )
    elif case == "loop_receiver":
        path.write_text(
            path.read_text().replace(
                "manager.createQuery(", "for (Other manager : managers) manager.createQuery("
            )
        )
    else:
        base = tmp_path / "src/main/java/Root.java"
        base.write_text(
            base.read_text().replace("@Id Long key;", "@Id @Column(name=ACTUAL_COLUMN) Long key;")
        )
        entity = tmp_path / "src/main/java/Shipment.java"
        entity.write_text(
            entity.read_text().replace(
                'name="receiver_fk"', 'name="receiver_fk", referencedColumnName="key"'
            )
        )
    before = path.read_bytes()
    repair(tmp_path, "Could not interpret path expression 'receiver_fk'")
    assert path.read_bytes() == before


def test_unresolved_entity_name_is_not_assumed_to_be_class_name(tmp_path):
    path = mapping(tmp_path)
    path.write_text(path.read_text().replace("FROM Parcel", "FROM Shipment"))
    entity = tmp_path / "src/main/java/Shipment.java"
    entity.write_text(
        entity.read_text().replace('@Entity(name="Parcel")', "@Entity(name=ENTITY_NAME)")
    )
    before = path.read_bytes()
    repair(tmp_path, "Could not interpret path expression 'receiver_fk'")
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "pattern,should_change", [("/archive/*/name/{name}", True), ("/*/", False)]
)
def test_wildcard_routes_participate_in_collision_checks(tmp_path, pattern, should_change):
    path = write(tmp_path, "Endpoint.java", CONTROLLER)
    write(
        tmp_path,
        "Wildcard.java",
        "import org.springframework.web.bind.annotation.*; "
        '@RestController class Wildcard { @GetMapping("' + pattern + '") void handle(){} }',
    )
    before = path.read_bytes()
    repair(tmp_path, "No mapping for GET /deliveries/")
    assert (path.read_bytes() != before) is should_change
