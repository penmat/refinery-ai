"""Observed per-module platform versions shared by analysis workflows."""

from refinery_ai.models import DiscoverySnapshot


def observed_module_versions(snapshot: DiscoverySnapshot) -> dict[str, dict[str, str | None]]:
    if snapshot.build_system.value != "maven":
        return {".": {"java": snapshot.java_version, "spring_boot": snapshot.spring_boot_version}}
    from refinery_ai.discovery import _maven_details, _spring_boot_parent_version
    from refinery_ai.modernization.owners import pom_owners

    versions: dict[str, dict[str, str | None]] = {}
    for build_file in snapshot.build_files:
        if build_file.name != "pom.xml":
            continue
        pom = snapshot.repository / build_file
        _, java = _maven_details(pom)
        owners = pom_owners(pom.read_text())
        boot = _spring_boot_parent_version(pom) or owners.get(
            ("org.springframework.boot", "spring-boot-dependencies"), {}
        ).get("version")
        versions[str(build_file.parent)] = {"java": java, "spring_boot": boot}
    return versions
