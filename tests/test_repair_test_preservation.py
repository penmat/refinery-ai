import pytest

from refinery_ai.migrations.test_preservation import capture_test_contract, changed_test_contract


def test_existing_disabled_test_does_not_allow_disabling_another(tmp_path):
    source = tmp_path / "src/test/java/ExampleTest.java"
    source.parent.mkdir(parents=True)
    source.write_text("class ExampleTest { @Disabled @Test void old() {} @Test void active() {} }")
    original = capture_test_contract(tmp_path)
    source.write_text(
        source.read_text().replace("@Test void active", "@Disabled @Test void active")
    )
    assert changed_test_contract(tmp_path, original)


@pytest.mark.parametrize(
    "filename,before,after",
    [
        (
            "pom.xml",
            "<project/>",
            "<project><build><plugins><plugin><artifactId>maven-surefire-plugin</artifactId>"
            "<configuration><excludes><exclude>**/*</exclude></excludes></configuration>"
            "</plugin></plugins></build></project>",
        ),
        (
            "pom.xml",
            "<project/>",
            "<project><properties><test>UnrelatedTest</test></properties></project>",
        ),
        (
            "build.gradle",
            "plugins { id 'java' }",
            "plugins { id 'java' }; test { enabled = false }",
        ),
        (
            "build.gradle.kts",
            "plugins { java }",
            'plugins { java }; tasks.test { exclude("**/*") }',
        ),
        (".mvn/maven.config", "", "-DskipTests"),
    ],
)
def test_repairs_cannot_change_test_execution_configuration(tmp_path, filename, before, after):
    source = tmp_path / filename
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(before)
    original = capture_test_contract(tmp_path)
    source.write_text(after)
    assert changed_test_contract(tmp_path, original)


def test_repair_cannot_move_assertions_into_unexecuted_method(tmp_path):
    source = tmp_path / "src/test/java/ExampleTest.java"
    source.parent.mkdir(parents=True)
    source.write_text(
        "class ExampleTest { @Test void active() { assertTrue(false); } void unused() {} }"
    )
    original = capture_test_contract(tmp_path)
    source.write_text(
        "class ExampleTest { @Test void active() {} void unused() { assertTrue(false); } }"
    )
    assert changed_test_contract(tmp_path, original)
