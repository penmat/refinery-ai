"""Exercise a real Kid Bank Google SSO session with an ephemeral loopback provider."""

import argparse
import base64
import json
import re
import subprocess
import threading
import time
from http.cookiejar import CookieJar
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import (
    HTTPCookieProcessor,
    HTTPRedirectHandler,
    ProxyHandler,
    Request,
    build_opener,
)
from xml.etree import ElementTree as ET

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa


def encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def packed(data):
    return encode(json.dumps(data, separators=(",", ":")).encode())


class Provider(BaseHTTPRequestHandler):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    identity = "parent"
    auth: ClassVar[dict] = {}
    observations: ClassVar[list] = []

    def log_message(self, *args):
        pass

    def send_json(self, content):
        body = json.dumps(content).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path)
        if path.path == "/keys":
            n = self.key.public_key().public_numbers().n
            self.send_json(
                {
                    "keys": [
                        {
                            "kty": "RSA",
                            "e": "AQAB",
                            "n": encode(n.to_bytes(256, "big")),
                            "kid": "local",
                            "alg": "RS256",
                            "use": "sig",
                        }
                    ]
                }
            )
        elif path.path == "/userinfo":
            assert parse_qs(path.query) == {"oauth_token": ["local-access-token"]}
            assert self.headers.get("Authorization") is None
            type(self).observations.append(
                ("userinfo", list(parse_qs(path.query)), bool(self.headers.get("Authorization")))
            )
            self.send_json(
                {
                    "id": "local-" + self.identity,
                    "email": self.identity + "@example.invalid",
                    "name": "Provider name",
                }
            )
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != "/token":
            self.send_error(404)
            return
        body = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        assert body.get("client_secret") == ["fake-secret"]
        assert body.get("client_id") == ["fake-id"]
        assert body.get("code") == ["test-code"]
        assert body.get("redirect_uri") == self.auth["redirect_uri"]
        type(self).observations.append(("token", sorted(body)))
        now = int(time.time())
        claims = {
            "sub": "local-" + self.identity,
            "iat": now,
            "exp": now + 180,
            "iss": "https://accounts.google.com",
            "aud": "fake-id",
        }
        if self.auth.get("nonce"):
            claims["nonce"] = self.auth["nonce"][0]
        data = packed({"alg": "RS256", "kid": "local"}) + "." + packed(claims)
        sig = self.key.sign(data.encode(), padding.PKCS1v15(), hashes.SHA256())
        self.send_json(
            {
                "access_token": "local-access-token",
                "token_type": "Bearer",
                "expires_in": 180,
                "id_token": data + "." + encode(sig),
            }
        )


class StopRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def check_session(base, provider, identity, expected):
    Provider.identity = identity
    browser = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()), StopRedirect)

    def request(url, data=None):
        assert urlsplit(url).hostname in {"localhost", "127.0.0.1"}
        try:
            result = browser.open(Request(url, data=data), timeout=8)
        except HTTPError as e:
            result = e
        return result.status, result.headers, result.read()

    redirect = base + "/refinery/session"
    for _ in range(8):
        status, headers, _ = request(redirect)
        assert 300 <= status < 400, (redirect, status)
        redirect = urljoin(redirect, headers["Location"])
        if redirect.startswith(provider + "/authorize?"):
            break
    else:
        raise AssertionError("No provider redirect")
    auth = parse_qs(urlsplit(redirect).query)
    assert set(re.split("[, ]+", auth["scope"][0])) == {"openid", "profile", "email"}, auth.keys()
    assert auth["client_id"] == ["fake-id"]
    assert auth["redirect_uri"] == [base + "/login"], auth["redirect_uri"]
    Provider.auth = auth
    callback = (
        auth["redirect_uri"][0] + "?" + urlencode({"code": "test-code", "state": auth["state"][0]})
    )
    status, headers, _ = request(callback)
    assert 300 <= status < 400, ("callback", status)
    status, _, body = request(base + "/refinery/session")
    assert status == 200, ("session", status)
    seen = json.loads(body)
    csrf = seen.pop("csrf")
    assert seen == expected, (identity, seen, expected)
    status, _, _ = request(base + "/deposit")
    assert status == (200 if identity == "parent" else 403), (identity, "deposit", status)
    if identity == "parent":
        for form in ({"amount": "1"}, {"amount": "1", "_csrf": "invalid-test-token"}):
            status, _, _ = request(base + "/deposit", urlencode(form).encode())
            assert status == 403, ("parent application POST without valid CSRF", status)
    status, headers, _ = request(base + "/logout", urlencode({"_csrf": csrf}).encode())
    assert 300 <= status < 400 and urljoin(base, headers["Location"]) == base + "/", (
        "logout",
        status,
    )
    status, _, _ = request(base + "/refinery/session")
    assert 300 <= status < 400, ("after logout", status)
    print(identity, seen, "logout checked", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--isolated-schema",
        action="store_true",
        help="use an ephemeral generated schema instead of the project migrations",
    )
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("This verification requires enabled Python assertions")
    out = args.output.resolve()
    project = args.project.resolve()
    if out.is_relative_to(project):
        raise ValueError("Evidence directory must be outside the input checkout")
    out.mkdir(parents=True, exist_ok=False)
    suite = ET.parse(next((project / "target/surefire-reports").glob("TEST-*.xml")))
    props = {n.get("name"): n.get("value") for n in suite.findall(".//properties/property")}
    jdk = Path(props["java.home"])
    cp = props["java.class.path"]
    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    provider = f"http://127.0.0.1:{server.server_port}"
    subprocess.run(
        [
            str(jdk / "bin/javac"),
            "-cp",
            cp,
            "-d",
            str(out),
            str(Path(__file__).parent / "KidBankLoginProbe.java"),
        ],
        check=True,
        cwd=out,
    )
    flags = [
        "--twilio.account-sid=AC00000000000000000000000000000000",
        "--twilio.auth-token=synthetic",
        "--twilio.phone-number=+12025550100",
        "--feature.notify.balance.change=false",
        "--spring.datasource.url=jdbc:h2:mem:probe",
        "--server.address=127.0.0.1",
        "--server.port=0",
        "--com.google.clientId=fake-id",
        "--com.google.clientSecret=fake-secret",
        "--security.oauth2.client.user-authorization-uri=" + provider + "/authorize",
        "--security.oauth2.client.access-token-uri=" + provider + "/token",
        "--security.oauth2.resource.user-info-uri=" + provider + "/userinfo",
        "--spring.security.oauth2.client.provider.google.jwk-set-uri=" + provider + "/keys",
    ]
    if args.isolated_schema:
        flags.extend(
            ["--spring.jpa.hibernate.ddl-auto=create-drop", "--spring.flyway.enabled=false"]
        )
    log = out / "startup.log"
    with log.open("w") as output:
        proc = subprocess.Popen(
            [
                str(jdk / "bin/java"),
                "-Dspring.devtools.restart.enabled=false",
                "-cp",
                str(out) + ":" + cp,
                "refinery.probe.KidBankLoginProbe",
                *flags,
            ],
            cwd=out,
            env={"PATH": "/usr/bin:/bin", "HOME": str(out), "LANG": "en_US.UTF-8"},
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            for _ in range(200):
                match = re.search(r"REFINERY_PORT=(\d+)", log.read_text())
                if match:
                    break
                if proc.poll() is not None:
                    raise RuntimeError("Startup failed: " + str(log))
                time.sleep(0.2)
            else:
                raise RuntimeError("Startup timed out: " + str(log))
            base = "http://127.0.0.1:" + match[1]
            for identity, name, role, authority in [
                ("parent", "Test Parent", "PARENT", "ROLE_PARENT"),
                ("kid", "Test Kid", "KID", "ROLE_KID"),
                ("unknown", "Unknown", "UNKNOWN", "ROLE_USER"),
            ]:
                check_session(
                    base,
                    provider,
                    identity,
                    {"profile": name, "role": role, "authorities": "[" + authority + "]"},
                )
            receipt = {
                "passed": True,
                "java_version": props["java.version"],
                "project": str(project),
                "schema": "generated" if args.isolated_schema else "project",
                "verified_roles": ["ROLE_PARENT", "ROLE_KID", "ROLE_USER"],
                "provider_requests": Provider.observations,
            }
            (out / "result.json").write_text(json.dumps(receipt, indent=2) + "\n")
            print("Passed:", Provider.observations)
        finally:
            proc.terminate()
            proc.wait(timeout=15)
            server.shutdown()


if __name__ == "__main__":
    main()
