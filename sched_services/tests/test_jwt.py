import json
import time

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sched_services.jwt import CurrentClaims, TokenInvalid, TokenVerifier, UpstreamUnavailable

pytestmark = pytest.mark.unit

ISSUER = "https://kc.example/realms/shifts"
AUDIENCE = "shifts-api"


class Jwks:
    def __init__(self) -> None:
        self.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = "key-1"
        self.calls = 0
        self.status = 200

    def document(self) -> dict:
        public = self.private.public_key()
        numbers = public.public_numbers()
        import base64

        def b64(n: int) -> str:
            raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
            return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

        key = {"kty": "RSA", "kid": self.kid, "alg": "RS256", "use": "sig", "n": b64(numbers.n), "e": b64(numbers.e)}
        # ключ с недопустимым алгоритмом и запись без kid игнорируются верификатором
        return {"keys": [key, {"kty": "oct", "kid": "hs", "alg": "HS256"}, {"kty": "RSA"}]}

    def token(self, **overrides) -> str:
        now = int(time.time())
        payload = {
            "sub": "u1",
            "iss": ISSUER,
            "aud": AUDIENCE,
            "exp": now + 300,
            "iat": now,
            "preferred_username": "org.ivanov",
        }
        payload.update(overrides)
        pem = self.private.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        return jwt.encode(payload, pem, algorithm="RS256", headers={"kid": overrides.pop("_kid", self.kid)})

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            self.calls += 1
            return httpx.Response(self.status, content=json.dumps(self.document()))

        return httpx.MockTransport(handler)


@pytest.fixture
def jwks() -> Jwks:
    return Jwks()


@pytest.fixture
def verifier(jwks: Jwks) -> TokenVerifier:
    client = httpx.AsyncClient(transport=jwks.transport())
    return TokenVerifier(jwks_url="https://kc.example/certs", issuer=ISSUER, audience=AUDIENCE, http=client)


async def test_valid_token(verifier, jwks):
    claims = await verifier.verify(jwks.token())
    assert claims.sub == "u1" and claims.preferred_username == "org.ivanov"
    await verifier.verify(jwks.token())
    assert jwks.calls == 1  # кэш JWKS


async def test_wrong_algorithm_rejected_before_jwks(verifier, jwks):
    hs_token = jwt.encode({"sub": "u1"}, "secret", algorithm="HS256", headers={"kid": jwks.kid})
    with pytest.raises(TokenInvalid, match="algorithm"):
        await verifier.verify(hs_token)
    assert jwks.calls == 0
    with pytest.raises(TokenInvalid, match="decodable"):
        await verifier.verify("not-a-token")


@pytest.mark.parametrize("bad", [{"exp": int(time.time()) - 600}, {"aud": "other"}, {"iss": "https://evil"}])
async def test_claims_rejected(verifier, jwks, bad):
    with pytest.raises(TokenInvalid):
        await verifier.verify(jwks.token(**bad))


async def test_unknown_kid_triggers_single_refetch(verifier, jwks):
    await verifier.verify(jwks.token())
    with pytest.raises(TokenInvalid, match="unknown key id"):
        await verifier.verify(jwks.token(_kid="rotated"))
    assert jwks.calls == 2
    with pytest.raises(TokenInvalid, match="unknown key id"):
        await verifier.verify(jwks.token(_kid="rotated"))
    assert jwks.calls == 2  # защита от штормов рефетча


async def test_missing_kid(verifier, jwks):
    pem = jwks.private.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    token = jwt.encode({"sub": "u1"}, pem, algorithm="RS256")
    with pytest.raises(TokenInvalid, match="kid"):
        await verifier.verify(token)


async def test_jwks_unavailable(jwks):
    jwks.status = 503
    client = httpx.AsyncClient(transport=jwks.transport())
    verifier = TokenVerifier(jwks_url="https://kc.example/certs", issuer=ISSUER, audience=AUDIENCE, http=client)
    with pytest.raises(UpstreamUnavailable):
        await verifier.verify(jwks.token())


def test_require_claims_dependency(verifier, jwks):
    app = FastAPI()

    @app.get("/me")
    async def me(claims: CurrentClaims) -> dict[str, str]:
        return {"sub": claims.sub}

    @app.exception_handler(TokenInvalid)
    async def invalid(_request, exc):
        from fastapi.responses import JSONResponse

        return JSONResponse({"error": {"code": "TOKEN_INVALID"}}, status_code=401)

    app.state.token_verifier = verifier
    client = TestClient(app)
    assert client.get("/me", headers={"Authorization": f"Bearer {jwks.token()}"}).json() == {"sub": "u1"}
    assert client.get("/me").status_code == 401
    assert client.get("/me", headers={"Authorization": "Basic abc"}).status_code == 401

    bare = FastAPI()

    @bare.get("/me")
    async def me2(claims: CurrentClaims) -> dict[str, str]:
        return {"sub": claims.sub}

    with pytest.raises(RuntimeError, match="TokenVerifier"):
        TestClient(bare).get("/me", headers={"Authorization": "Bearer x"})
