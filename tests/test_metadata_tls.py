import io
import ssl

from refinery_ai.modernization.versions import fetch_metadata


def test_maven_metadata_uses_explicit_verified_ca_context(monkeypatch):
    def open_url(url, *, timeout, context=None):
        assert context is not None
        assert context.verify_mode == ssl.CERT_REQUIRED
        assert context.check_hostname
        assert context.cert_store_stats()["x509_ca"] > 0
        return io.BytesIO(b"<metadata/>")

    monkeypatch.setattr("refinery_ai.modernization.versions.urlopen", open_url)
    assert fetch_metadata("https://repo.maven.apache.org/maven2/example.xml") == "<metadata/>"
