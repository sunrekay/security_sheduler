import ssl

import pytest
import trustme

from sched_services import ConfigError
from sched_services.tls import (
    TlsSettings,
    build_client_ssl_context,
    build_server_ssl_context,
    httpx_verify,
    pg_ssl_context,
    uvicorn_ssl_kwargs,
)

pytestmark = pytest.mark.unit


@pytest.fixture(scope="module")
def pki(tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
    base = tmp_path_factory.mktemp("pki")
    ca = trustme.CA()
    cert = ca.issue_cert("shifts-api", "localhost")
    ca_path = base / "ca.pem"
    ca.cert_pem.write_to_path(str(ca_path))
    cert_path = base / "cert.pem"
    key_path = base / "key.pem"
    cert.cert_chain_pems[0].write_to_path(str(cert_path))
    cert.private_key_pem.write_to_path(str(key_path))
    return {"ca": str(ca_path), "cert": str(cert_path), "key": str(key_path)}


def test_client_context_keeps_chain_verify_even_without_hostname(pki):
    ctx = build_client_ssl_context(pki["ca"], pki["cert"], pki["key"], check_hostname=False)
    assert ctx.verify_mode is ssl.CERT_REQUIRED
    assert ctx.check_hostname is False


def test_client_context_cert_without_key_fails(pki):
    with pytest.raises(ConfigError):
        build_client_ssl_context(pki["ca"], client_cert=pki["cert"])


def test_settings_validate_pairs_and_ca(pki):
    with pytest.raises(ConfigError):
        TlsSettings(enabled=False, cert_path=pki["cert"]).validate()
    with pytest.raises(ConfigError):
        TlsSettings(enabled=True, cert_path=pki["cert"], key_path=pki["key"]).validate()
    TlsSettings(enabled=True, ca_path=pki["ca"], cert_path=pki["cert"], key_path=pki["key"]).validate()


def test_server_context_modes(pki):
    strict = TlsSettings(True, pki["ca"], pki["cert"], pki["key"], require_client_cert=True)
    lax = TlsSettings(True, pki["ca"], pki["cert"], pki["key"], require_client_cert=False)
    assert build_server_ssl_context(strict).verify_mode is ssl.CERT_REQUIRED
    assert build_server_ssl_context(lax).verify_mode is ssl.CERT_NONE
    with pytest.raises(ConfigError):
        build_server_ssl_context(TlsSettings(enabled=False))


def test_uvicorn_and_httpx_helpers(pki):
    disabled = TlsSettings()
    assert uvicorn_ssl_kwargs(disabled) == {}
    assert httpx_verify(disabled) is True
    enabled = TlsSettings(True, pki["ca"], pki["cert"], pki["key"])
    kwargs = uvicorn_ssl_kwargs(enabled)
    assert kwargs["ssl_cert_reqs"] is ssl.CERT_REQUIRED
    assert isinstance(httpx_verify(enabled), ssl.SSLContext)


def test_pg_ssl_context(pki):
    assert pg_ssl_context(TlsSettings(), use_ssl=False) is None
    with pytest.raises(ConfigError):
        pg_ssl_context(TlsSettings(), use_ssl=True)
    assert isinstance(pg_ssl_context(TlsSettings(ca_path=pki["ca"]), use_ssl=True), ssl.SSLContext)
