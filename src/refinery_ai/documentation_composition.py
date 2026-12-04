"""Recognize only the bounded Boot wrapper's Java namespace changes."""

import re

from refinery_ai.documentation_java import LEX, code_only, tokens


def matches_rewritten_source(original: str, current: str, *, migrate_jakarta: bool) -> bool:
    projected = original
    if migrate_jakarta:
        # Keep aligned with the bounded ChangePackage entries in transformations.py.
        recursive = ("persistence", "servlet", "validation", "inject", "activation", "xml.bind")
        pattern = r"(?<![\w.$])javax\.(?:" + "|".join(re.escape(p) for p in recursive) + r")(?=\.)"
        matches = list(re.finditer(pattern, code_only(projected)))
        # annotation and transaction intentionally exclude their subpackages.
        for match in re.finditer(
            r"(?<![\w.$])javax\.(?:annotation|transaction)(?=\.)", code_only(projected)
        ):
            suffix = projected[match.end() + 1 :]
            member = re.match(r"([A-Za-z_$][\w$]*|\*)", suffix)
            if member and (member[1] == "*" or member[1][0].isupper()):
                matches.append(match)
        for match in sorted(matches, key=lambda m: m.start(), reverse=True):
            projected = projected[: match.start()] + "jakarta" + projected[match.start() + 5 :]

    def signature(source: str) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
        comments = tuple(m[0] for m in LEX.finditer(source) if m[0].startswith(("//", "/*")))
        masked = code_only(source)
        imports = list(re.finditer(r"\bimport\s+(?:static\s+)?[\w.*]+\s*;", masked))
        declarations = tuple(sorted("".join(tokens(source[m.start() : m.end()])) for m in imports))
        for match in reversed(imports):
            source = source[: match.start()] + source[match.end() :]
        return declarations, tuple(tokens(source)), comments

    return signature(projected) == signature(current)
