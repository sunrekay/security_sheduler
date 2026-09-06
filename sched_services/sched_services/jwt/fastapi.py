"""FastAPI-гард: verifier в app.state (lifespan), claims-модель в роутер."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from sched_services.jwt.verifier import TokenClaims, TokenInvalid, TokenVerifier


async def require_claims(request: Request) -> TokenClaims:
    verifier: TokenVerifier | None = getattr(request.app.state, "token_verifier", None)
    if verifier is None:
        raise RuntimeError("TokenVerifier не сконфигурирован: ошибка сборки приложения")
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise TokenInvalid("missing bearer token")
    return await verifier.verify(token.strip())


CurrentClaims = Annotated[TokenClaims, Depends(require_claims)]
