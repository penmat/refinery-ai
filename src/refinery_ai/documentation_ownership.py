"""Project-wide ownership checks for the single-Docket converter."""

import re

from refinery_ai.documentation_java import code_only, tokens

GENERATED = frozenset({"refineryDocumentationSelection", "refineryDocumentationParameters"})


def validate_documentation_ownership(
    sources: dict[str, str], *, converted_paths: set[str] | None = None
) -> None:
    dockets = {
        path: len(re.findall(r"\bpublic\s+Docket\s+\w+\s*\(", code_only(source)))
        for path, source in sources.items()
    }
    if sum(dockets.values()) > 1:
        raise ValueError("Documentation migration requires a single recognized Docket")
    owners = {path for path, count in dockets.items() if count}
    owners |= converted_paths or set()
    if not owners:
        return
    for path, source in sources.items():
        if path in owners:
            continue
        if any(re.search(rf"\b{name}\s*\(", code_only(source)) for name in GENERATED):
            raise ValueError(f"Generated documentation bean collision: {path}")
        # Tokenizing retains literal aliases but excludes comment/string lookalikes
        # outside the actual annotation's argument list.
        stream = tokens(source)
        for index, token in enumerate(stream):
            if token != "@":
                continue
            cursor = index + 1
            name = []
            while cursor < len(stream) and stream[cursor] not in {"(", "@", "{", ";"}:
                name.append(stream[cursor])
                cursor += 1
            if "".join(name) not in {"Bean", "org.springframework.context.annotation.Bean"}:
                continue
            depth = 0
            while cursor < len(stream):
                value = stream[cursor]
                depth += value == "("
                depth -= value == ")"
                if value.startswith('"') and value[1:-1] in GENERATED:
                    raise ValueError(f"Generated documentation bean alias collision: {path}")
                if depth == 0:
                    break
                cursor += 1
