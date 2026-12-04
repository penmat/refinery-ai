"""Preserve the three observed DAV extension verbs under the verified SaToken firewall.

Source fingerprints cover the actual Zfile 3.2.5 routing and admin policy; token
comparison ignores comments/formatting and only normalizes Resource's Jakarta move.
Unknown policy customizations require review. No application source is written here.
"""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from refinery_ai.documentation_java import code_only, tokens

BASE = Path("src/main/java/im/zhaojun/zfile")
CONFIG = BASE / "config/SaTokenConfigure.java"
OLD_STARTER = "sa-token-spring-boot-starter"
NEW_STARTER = "sa-token-spring-boot3-starter"

_FINGERPRINTS = {
    "SaTokenConfigure.java": "bc42e96c3bdb033a7d1cbb2a3f33bdeb7d2fbff9ef6f4e62ef75b60ffb263965",
    "SaTokenConfigure.legacy.java": (
        "43ba097edff2b117cc6a0f5d26477eb8ccdc2c1b09f9356339ab89e44dff3827"
    ),
    "SaTokenConfigure.target.java": (
        "c539c594acbca63c659325b17df0831947e173f3cfd03b25e1c6e0f037130ea6"
    ),
    "WebDavConfiguration.java": "84c1e479f6f2c568bb504719dfbd210d55edf2721860122db43542922b3cb18e",
    "MiltonConfiguration.pattern.java": (
        "73ea0a892dee470449c24bcb16b4fe67b515bb82153931df6c444ab7a75ab670"
    ),
    "MiltonConfiguration.java": "ac5bd91e2defb2b7ce04256b9eac2e856f856534ffb7feea56d1746c76f8ac64",
    "ZFileConstant.java": "b8c7c8aefb5f08a2ae88852a8d9edd74e82e52669522b342ec8387721b57957d",
}

_BODY = """    private static final Set<String> WEB_DAV_METHODS =
            Set.of("PROPFIND", "PROPPATCH", "REPORT");
    private final SaFirewallCheckHook defaultMethodPolicy =
            SaFirewallCheckHookForHttpMethod.instance;
    private final SaFirewallCheckHook webDavMethodPolicy = (request, response, argument) -> {
        String path = request.getRequestPath();
        String prefix = ZFileConstant.WEB_DAV_PREFIX;
        if (WEB_DAV_METHODS.contains(request.getMethod())
                && (path.equals(prefix) || path.startsWith(prefix + "/"))) {
            return;
        }
        defaultMethodPolicy.execute(request, response, argument);
    };

    @PostConstruct
    public void registerWebDavMethods() {
        List<SaFirewallCheckHook> hooks = SaFirewallStrategy.instance.checkHooks;
        int index = hooks.indexOf(defaultMethodPolicy);
        if (index >= 0) {
            hooks.set(index, webDavMethodPolicy);
        }
    }

    @PreDestroy
    public void restoreDefaultMethodPolicy() {
        List<SaFirewallCheckHook> hooks = SaFirewallStrategy.instance.checkHooks;
        int index = hooks.indexOf(webDavMethodPolicy);
        if (index >= 0) {
            hooks.set(index, defaultMethodPolicy);
        }
    }

"""


def _unsupported(reason: str) -> ValueError:
    return ValueError(f"Unsupported legacy WebDAV compatibility: {reason}")


def _read(root: Path, relative: Path) -> str:
    path = root / relative
    if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise _unsupported(f"missing or unsafe owner: {relative}")
    return path.read_text()


def _fingerprint(source: str) -> str:
    normalized = source.replace("javax.annotation.Resource", "jakarta.annotation.Resource")
    return hashlib.sha256("\0".join(tokens(normalized)).encode()).hexdigest()


def _dependency(root: Path, after_rewrite: bool) -> None:
    pom = ET.fromstring(_read(root, Path("pom.xml")))
    owners = [d for d in pom.findall(".//{*}dependency") if d.findtext("{*}groupId") == "cn.dev33"]
    if (
        len(owners) != 1
        or owners[0] not in pom.findall("./{*}dependencies/{*}dependency")
        or pom.findall(".//{*}profiles")
        or pom.findall(".//{*}modules")
    ):
        raise _unsupported("ambiguous SaToken dependency owner")
    owner = owners[0]
    if {n.tag.rsplit("}", 1)[-1] for n in owner} != {"groupId", "artifactId", "version"}:
        raise _unsupported("custom SaToken dependency declaration")
    coordinate = (owner.findtext("{*}artifactId"), owner.findtext("{*}version"))
    allowed = {(NEW_STARTER, "1.46.0")}
    if not after_rewrite:
        allowed.add((OLD_STARTER, "1.26.0"))
    if coordinate not in allowed:
        raise _unsupported("unverified SaToken typed API version")


def _replace(source: str, pattern: str, replacement: str) -> str:
    matches = list(re.finditer(pattern, code_only(source)))
    if len(matches) != 1:
        raise _unsupported("ambiguous source span")
    match = matches[0]
    return source[: match.start()] + replacement + source[match.end() :]


def prepare_legacy_webdav_edits(root: Path, *, after_rewrite: bool = False) -> dict[Path, str]:
    _dependency(root, after_rewrite)
    source = _read(root, CONFIG)
    fingerprint = _fingerprint(source)
    if fingerprint not in {
        _FINGERPRINTS[name]
        for name in (
            "SaTokenConfigure.java",
            "SaTokenConfigure.legacy.java",
            "SaTokenConfigure.target.java",
        )
    }:
        raise _unsupported("admin interceptor or existing firewall policy differs")
    for name, relative in (
        ("WebDavConfiguration.java", "config/webdav/WebDavConfiguration.java"),
        ("MiltonConfiguration.java", "config/webdav/MiltonConfiguration.java"),
        ("ZFileConstant.java", "model/constant/ZFileConstant.java"),
    ):
        accepted = {_FINGERPRINTS[name]}
        if name == "MiltonConfiguration.java":
            # Exact full-mode Java prerequisite output: pattern binding instead of a cast.
            accepted.add(_FINGERPRINTS["MiltonConfiguration.pattern.java"])
        if _fingerprint(_read(root, BASE / relative)) not in accepted:
            raise _unsupported("WebDAV route registration or authentication owner differs")
    for path in (root / "src/main/java").rglob("*.java"):
        if path == root / CONFIG:
            continue
        masked = code_only(_read(root, path.relative_to(root)))
        if re.search(r"\b(?:SaFirewall\w*|checkHooks|isCheckHttpMethod)\b", masked) or (
            path != root / BASE / "model/constant/ZFileConstant.java"
            and re.search(r"\bWEB_DAV_PREFIX\s*=", masked)
        ):
            raise _unsupported("additional firewall or route policy owner")
    if fingerprint == _FINGERPRINTS["SaTokenConfigure.target.java"]:
        return {}
    if fingerprint == _FINGERPRINTS["SaTokenConfigure.legacy.java"]:
        source = _replace(source, r"(?<=interceptor\.)SaRouteInterceptor", "SaInterceptor")
        source = _replace(
            source,
            r"new\s+SaRouteInterceptor\s*\(\s*\(\s*req\s*,\s*res\s*,\s*handler\s*\)\s*->",
            "new SaInterceptor(handler ->",
        )
    imports = "\n".join(
        "import " + value + ";"
        for value in (
            "cn.dev33.satoken.strategy.SaFirewallStrategy",
            "cn.dev33.satoken.strategy.hooks.SaFirewallCheckHook",
            "cn.dev33.satoken.strategy.hooks.SaFirewallCheckHookForHttpMethod",
            "im.zhaojun.zfile.model.constant.ZFileConstant",
            "jakarta.annotation.PostConstruct",
            "jakarta.annotation.PreDestroy",
        )
    )
    source = _replace(
        source,
        r"import\s+cn\.dev33\.satoken\.stp\.StpUtil\s*;",
        "import cn.dev33.satoken.stp.StpUtil;\n" + imports,
    )
    source = _replace(
        source,
        r"import\s+java\.util\.Objects\s*;",
        "import java.util.List;\nimport java.util.Objects;\nimport java.util.Set;",
    )
    source = _replace(source, r"@Override", _BODY + "    @Override")
    if _fingerprint(source) != _FINGERPRINTS["SaTokenConfigure.target.java"]:
        raise _unsupported("generated policy differs from verified target")
    return {root / CONFIG: source}
