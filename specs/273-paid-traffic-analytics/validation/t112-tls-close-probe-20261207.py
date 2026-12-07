"""Opt-in TLS variant of the existing same-pool PostgreSQL disposal scenario."""

import asyncio
import ssl
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address
from pathlib import Path
from tempfile import TemporaryDirectory

import asyncpg
import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from sqlalchemy.engine import make_url

from tests.conftest import _seed_database
from tests.contract.test_result_view_http_budget import _exercise_pool_generation_replacement
from tests.fixtures.postgres_test_database import isolated_postgres_cluster


def _certificate(subject, key, *, issuer, signing_key, is_ca):
    now = datetime.now(UTC)
    builder = (x509.CertificateBuilder()
               .subject_name(subject).issuer_name(issuer).public_key(key.public_key())
               .serial_number(x509.random_serial_number())
               .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(hours=1))
               .add_extension(x509.BasicConstraints(ca=is_ca, path_length=0 if is_ca else None), critical=True)
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
               .add_extension(x509.KeyUsage(
                   digital_signature=not is_ca, content_commitment=False, key_encipherment=False,
                   data_encipherment=False, key_agreement=False, key_cert_sign=is_ca, crl_sign=is_ca,
                   encipher_only=None, decipher_only=None,
               ), critical=True))
    if not is_ca:
        builder = (builder
                   .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signing_key.public_key()),
                                  critical=False)
                   .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                   .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))]),
                                  critical=False))
    return builder.sign(signing_key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)


def _test_certificates(directory):
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "GRAF local test CA")])
    server_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    ca_key, server_key, foreign_key = [ec.generate_private_key(ec.SECP256R1()) for _ in range(3)]
    ca_pem = _certificate(ca_name, ca_key, issuer=ca_name, signing_key=ca_key, is_ca=True)
    foreign_pem = _certificate(ca_name, foreign_key, issuer=ca_name, signing_key=foreign_key, is_ca=True)
    (directory / "ca.crt").write_bytes(ca_pem)
    (directory / "server.crt").write_bytes(
        _certificate(server_name, server_key, issuer=ca_name, signing_key=ca_key, is_ca=False)
    )
    key_file = directory / "server.key"
    key_file.touch(mode=0o600, exist_ok=False)
    key_file.write_bytes(server_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
    ))
    return ssl.create_default_context(cadata=ca_pem.decode("ascii")), ssl.create_default_context(
        cadata=foreign_pem.decode("ascii")
    )


@pytest.mark.postgres
@pytest.mark.parametrize("fault", [False, True], ids=["tls-control", "tls-target-eof-held"])
def test_tls_pool_generation_replacement_before_checkout(tmp_path, monkeypatch, fault):
    async def reject_external_http(_transport, _request):
        pytest.fail("unexpected external HTTP request in TLS disposal scenario")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", reject_external_http)

    async def prepare(url, trusted, untrusted):
        driver_url = make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)
        try:
            unexpected = await asyncpg.connect(driver_url, ssl=untrusted, timeout=3)
        except ssl.SSLCertVerificationError:
            pass
        else:
            await unexpected.close(timeout=2)
            pytest.fail("PostgreSQL certificate unexpectedly trusted by another CA")
        await _seed_database(url, connect_args={"ssl": trusted})

    with TemporaryDirectory(prefix="pg-tls-", dir=tmp_path) as path:
        directory = Path(path)
        trusted, untrusted = _test_certificates(directory)
        assert trusted.verify_mode == untrusted.verify_mode == ssl.CERT_REQUIRED
        assert trusted.check_hostname and untrusted.check_hostname
        with isolated_postgres_cluster(tls_directory=directory) as url:
            asyncio.run(prepare(url, trusted, untrusted))
            _exercise_pool_generation_replacement(url, fault, tls_context=trusted)
