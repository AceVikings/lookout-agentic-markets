from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer = HTTPBearer(auto_error=False)


def require_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> str:
    if credentials is None:
        raise HTTPException(401, "Sign-in required", headers={"WWW-Authenticate": "Bearer"})
    jwks = request.app.state.privy_keys
    if jwks is None:
        raise HTTPException(503, "Sign-in is not configured")

    try:
        if jwt.get_unverified_header(credentials.credentials).get("alg") != "ES256":
            raise jwt.InvalidAlgorithmError("Expected ES256")
        key = jwks.get_signing_key_from_jwt(credentials.credentials).key
        claims = jwt.decode(
            credentials.credentials,
            key,
            algorithms=["ES256"],
            issuer="privy.io",
            audience=request.app.state.settings.privy_app_id,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
        subject = claims["sub"]
        if not subject.startswith("did:privy:") or len(subject) > 255:
            raise jwt.InvalidTokenError("Expected a Privy DID")
    except jwt.PyJWKClientConnectionError as error:
        raise HTTPException(503, "Sign-in verification is temporarily unavailable") from error
    except jwt.PyJWTError as error:
        raise HTTPException(401, "Invalid or expired session", headers={"WWW-Authenticate": "Bearer"}) from error

    return subject
