#!/usr/bin/env python3
"""Run the real Zfile entry point twice against a new private H2 database."""

import argparse
import base64
import contextlib
import hashlib
import http.client
import http.cookiejar
import json
import os
import re
import secrets
import signal
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--jdk", required=True, type=Path)
    parser.add_argument("--maven", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--expect", type=Path)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    repo = out / "repository"
    home = out / "private-home"
    home.mkdir(mode=0o700)
    files = home / "files"
    files.mkdir()
    marker = b"Zfile disposable local drive marker\n"
    (files / "probe.txt").write_bytes(marker)
    user, password = "probe-admin", secrets.token_hex(20)
    observed = {}
    expected = json.loads(args.expect.read_text())["observations"] if args.expect else None
    result = {
        "source": str(args.source.resolve()),
        "revision": args.revision,
        "jdk": str(args.jdk),
        "probeSha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "expect": str(args.expect) if args.expect else None,
        "commands": [],
        "observations": observed,
        "network": (
            "Maven offline; application macOS profile denies non-loopback outbound connections"
        ),
        "fixtures": (
            "new private H2 file, original ddl-auto and seed SQL, "
            "local file drive; generated credentials; no cloud drives"
        ),
    }

    def persist():
        (out / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")

    def observe(name, value):
        observed[name] = value
        persist()
        if expected is not None and expected.get(name) != value:
            raise AssertionError(f"Observation changed: {name} (see result.json)")

    env = {
        "HOME": os.environ["HOME"],
        "PATH": str(args.jdk / "bin") + ":/usr/bin:/bin:/usr/sbin:/sbin",
        "JAVA_HOME": str(args.jdk),
        "LANG": "en_US.UTF-8",
        "GIT_TERMINAL_PROMPT": "0",
    }

    def run(name, argv, cwd, timeout):
        argv = list(map(str, argv))
        log = out / (name + ".log")
        with log.open("w") as fh:
            status = subprocess.run(
                argv, cwd=cwd, env=env, stdout=fh, stderr=subprocess.STDOUT, timeout=timeout
            ).returncode
        result["commands"].append(
            {"name": name, "args": argv, "cwd": str(cwd), "exit": status, "log": str(log)}
        )
        persist()
        if status:
            raise RuntimeError(f"{name} exited {status}")

    @contextlib.contextmanager
    def server(round_no, webdav):
        process_env = {**env, "HOME": str(home)}
        cp = str(repo / "target/classes") + ":" + (out / "classpath.txt").read_text().strip()
        argv = [
            "/usr/bin/sandbox-exec",
            "-p",
            "(version 1)(allow default)(deny network-outbound)"
            '(allow network-outbound (remote ip "localhost:*"))',
            str(args.jdk / "bin/java"),
            "-Duser.home=" + str(home),
            "-Djava.awt.headless=true",
            "-cp",
            cp,
            "im.zhaojun.zfile.ZfileApplication",
            "--server.address=127.0.0.1",
            "--server.port=0",
            "--webdav.enable=" + str(webdav).lower(),
        ]
        log = out / f"boot-{round_no}.log"
        command = {
            "name": f"boot-{round_no}",
            "args": [*argv[:7], "<see classpath.txt>", *argv[8:]],
            "cwd": str(repo),
            "log": str(log),
            "webDavEnabled": webdav,
        }
        result["commands"].append(command)
        persist()
        with log.open("w") as fh:
            proc = subprocess.Popen(
                argv,
                cwd=repo,
                env=process_env,
                stdout=fh,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            try:
                deadline = time.monotonic() + 90
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        raise RuntimeError(
                            f"boot-{round_no} exited {proc.returncode} before readiness"
                        )
                    logs = log.read_text(errors="replace")
                    match = re.search(r"Tomcat started on port(?:\(s\))?[: ]+(\d+)", logs)
                    if match and re.search(r"Started ZfileApplication in", logs):
                        yield "http://127.0.0.1:" + match[1]
                        break
                    time.sleep(0.3)
                else:
                    raise RuntimeError(f"boot-{round_no} timed out before readiness")
            finally:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGTERM)
                    try:
                        proc.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        os.killpg(proc.pid, signal.SIGKILL)
                        proc.wait()
                command["processExit"] = proc.returncode
                persist()

    def client():
        jar = http.cookiejar.CookieJar()

        class LoopbackRedirects(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                before = urllib.parse.urlsplit(req.full_url)
                after = urllib.parse.urlsplit(newurl)
                if (before.scheme, before.netloc) != (after.scheme, after.netloc):
                    raise RuntimeError("External redirect forbidden by probe")
                return super().redirect_request(req, fp, code, msg, headers, newurl)

        return urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            LoopbackRedirects(),
            urllib.request.HTTPCookieProcessor(jar),
        ), jar

    def request(opener, base, path, method="GET", form=None, body=None, headers=None):
        if not base.startswith("http://127.0.0.1:") or not path.startswith("/"):
            raise AssertionError("loopback only")
        payload = None
        headers = dict(headers or {})
        if form is not None:
            payload = urllib.parse.urlencode(form).encode()
        if body is not None:
            headers["Content-Type"] = "application/json"
            payload = json.dumps(body).encode()
        req = urllib.request.Request(base + path, data=payload, method=method, headers=headers)
        try:
            res = opener.open(req, timeout=10)
        except urllib.error.HTTPError as ex:
            res = ex
        with res:
            return res.status, res.headers, res.read(2_000_000)

    def endpoint(name, opener, base, path, code, **kw):
        status, headers, body = request(opener, base, path, **kw)
        payload = json.loads(body)
        observe(
            name,
            {
                "status": status,
                "code": payload.get("code"),
                "json": headers.get_content_type() == "application/json",
            },
        )
        assert payload.get("code") == code, (name, status, payload.get("code"))
        return payload.get("data")

    def propfind(opener, base, path, auth=None):
        headers = {"Depth": "1"}
        if auth:
            headers["Authorization"] = (
                "Basic " + base64.b64encode((user + ":" + auth).encode()).decode()
            )
        status, response_headers, body = request(
            opener, base, path, method="PROPFIND", headers=headers
        )
        names = []
        if status == 207:
            names = [
                urllib.parse.unquote(item.text or "").split("/")[-1]
                for item in ET.fromstring(body).findall(".//{DAV:}href")
            ]
        return {
            "status": status,
            "challenge": bool(response_headers.get("WWW-Authenticate")),
            "containsMarker": "probe.txt" in names,
        }

    try:
        run(
            "clone",
            ["git", "clone", "--no-local", "--quiet", "--no-checkout", args.source.resolve(), repo],
            out,
            70,
        )
        run("checkout", ["git", "checkout", "--quiet", "--detach", args.revision], repo, 20)
        assert (
            subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
            == args.revision
        )
        run("maven-version", [args.maven, "-version"], repo, 15)
        run(
            "classpath",
            [
                args.maven,
                "-o",
                "-B",
                "-ntp",
                "compile",
                "org.apache.maven.plugins:maven-dependency-plugin:3.8.1:build-classpath",
                "-DincludeScope=runtime",
                "-Dmdep.outputFile=" + str(out / "classpath.txt"),
            ],
            repo,
            180,
        )
        with server(1, False) as base:
            app, jar = client()
            status, headers, body = request(app, base, "/index.html")
            observe(
                "index",
                {
                    "status": status,
                    "html": headers.get_content_type() == "text/html",
                    "sha256": hashlib.sha256(body).hexdigest(),
                },
            )
            assert status == 200 and b"<html" in body.lower()
            drives = endpoint("public-list-before", app, base, "/api/drive/list", 0)
            observe(
                "initial-drive-state",
                {"count": len(drives["driveList"]), "installed": drives["isInstall"]},
            )
            assert not drives["driveList"] and not drives["isInstall"]
            endpoint("installation-open", app, base, "/is-installed", 0)
            vals = {
                "username": user,
                "password": password,
                "siteName": "Probe Shelf",
                "domain": base,
            }
            endpoint("install", app, base, "/doInstall", 0, method="POST", form=vals)
            endpoint("installation-closed", app, base, "/is-installed", -1)
            endpoint(
                "double-install-rejected", app, base, "/doInstall", -1, method="POST", form=vals
            )
            endpoint("anonymous-denied", app, base, "/admin/config", -1)
            endpoint(
                "bad-login",
                app,
                base,
                "/doLogin",
                -1,
                method="POST",
                form={"username": user, "password": "deliberately-wrong"},
            )
            endpoint("bad-login-still-denied", app, base, "/admin/config", -1)
            endpoint(
                "login",
                app,
                base,
                "/doLogin",
                0,
                method="POST",
                form={"username": user, "password": password},
            )
            observe("session-cookie", sorted(c.name for c in jar))
            assert list(jar)
            config = endpoint("admin-access", app, base, "/admin/config", 0)
            seed = {
                k: config.get(k)
                for k in ("siteName", "tableSize", "showOperator", "layout", "username")
            }
            observe("installed-and-seeded-config", seed)
            assert (
                seed["siteName"] == "Probe Shelf"
                and seed["username"] == user
                and seed["showOperator"] is True
                and seed["layout"] == "full"
                and seed["tableSize"]
            )
            endpoint(
                "local-drive-create",
                app,
                base,
                "/admin/drive",
                0,
                method="POST",
                body={
                    "name": "Probe Local",
                    "type": "local",
                    "enable": True,
                    "orderNum": 1,
                    "storageStrategyConfig": {"filePath": str(files)},
                },
            )
            drives = endpoint("public-list-after", app, base, "/api/drive/list", 0)
            local = next(d for d in drives["driveList"] if d["name"] == "Probe Local")
            did = local["id"]
            observe(
                "drive-visible",
                {"id": did, "installed": drives["isInstall"], "type": local["type"]},
            )
            status, _, body = request(app, base, f"/file/{did}/probe.txt")
            observe("download-local-marker", {"status": status, "contentMatches": body == marker})
            assert status == 200 and body == marker
            endpoint("logout", app, base, "/logout", 0)
            endpoint("logged-out-denied", app, base, "/admin/config", -1)
        with server(2, True) as base:
            app, _ = client()
            endpoint("restart-installation-closed", app, base, "/is-installed", -1)
            endpoint(
                "restart-login",
                app,
                base,
                "/doLogin",
                0,
                method="POST",
                form={"username": user, "password": password},
            )
            cfg = endpoint("restart-config", app, base, "/admin/config", 0)
            observe("restart-persisted-values", {k: cfg.get(k) for k in seed})
            assert {k: cfg.get(k) for k in seed} == seed
            raw, _ = client()
            davpath = f"/webdav/{did}/"
            basic = {
                "Authorization": "Basic "
                + base64.b64encode((user + ":" + password).encode()).decode()
            }
            meta = {}
            for label, uri in [("folder", davpath), ("file", davpath + "probe.txt")]:
                status, hdr, _ = request(raw, base, uri, method="OPTIONS", headers=basic)
                meta[label] = {
                    "status": status,
                    "allowedMethods": sorted(
                        set(v.strip() for v in (hdr.get("Allow") or "").split(",") if v.strip())
                    ),
                    "dav": hdr.get("DAV"),
                }
            if args.jdk.name == "21-tem":
                for name, path, method in [
                    ("outside", "/api/drive/list", "PROPFIND"),
                    ("near-prefix", "/webdav-elsewhere", "PROPFIND"),
                    ("unknown-in-dav", davpath, "ZFILEUNSUPPORTED"),
                ]:
                    status, hdr, body = request(raw, base, path, method=method, headers=basic)
                    meta[name] = {
                        "status": status,
                        "type": hdr.get_content_type(),
                        "rejectedByMethodPolicy": body.decode("utf-8", errors="replace")
                        == "非法请求 Method\uff1a" + method,
                    }
                    assert meta[name]["rejectedByMethodPolicy"], name
            (out / "webdav-policy.json").write_text(json.dumps(meta, indent=2) + "\n")
            evidence = propfind(raw, base, davpath, password)
            observe("webdav-correct", evidence)
            assert evidence["status"] == 207 and evidence["containsMarker"]
            result["webDavAuthorizedReadVerified"] = True
            result["webDavCredentialReadVerified"] = None
            result["webDavAuthorizationScope"] = (
                "Authorized WebDAV read only. Original negative checks are historical observations "
                "and are excluded from target acceptance."
            )
        run("source-diff", ["git", "diff", "--exit-code", "HEAD", "--"], repo, 15)
        if expected is not None:
            assert set(expected) - {"webdav-anonymous", "webdav-wrong"} == set(observed)
        result["status"] = "completed"
    except Exception as err:
        result["status"] = "failed"
        result["error"] = str(err)
    persist()
    print(result["status"], out / "result.json", result.get("error", ""))
    return int(result["status"] != "completed")


if __name__ == "__main__":
    raise SystemExit(main())
