"""Checking a handler's sign-in.

The dashboard signs in through Supabase Auth and sends the session's access
token with each action. Supabase signs tokens with a private key and publishes
the public keys under VITE_SUPABASE_URL, so the backend checks a token with no
secret, then finds the handler by the token's email.
"""

import os
from collections.abc import Callable
from functools import cache
from typing import Annotated, Any

import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select

from backend.connection import Database, dollars
from backend.database import handlers
from backend.models import Handler, SignedInHandler
from backend.settings import approval_limit

AUDIENCE = "authenticated"
SIGN_IN = "Sign in to do this"

bearer = HTTPBearer(auto_error=False)
router = APIRouter(prefix="/api")


@cache
def jwks_client() -> jwt.PyJWKClient:
    """Return the client for Supabase's public keys, read once from the environment."""
    url = os.getenv("VITE_SUPABASE_URL", "").rstrip("/")
    return jwt.PyJWKClient(f"{url}/auth/v1/.well-known/jwks.json")


def signing_key(token: str) -> Any:
    """Return the public key a token was signed with; the tests replace this."""
    return jwks_client().get_signing_key_from_jwt(token).key


def email_of(token: str) -> str:
    """Check a token and return the email it was issued to, or raise a 401."""
    try:
        claims = jwt.decode(
            token,
            signing_key(token),
            algorithms=["ES256", "RS256"],
            audience=AUDIENCE,
        )
    except jwt.PyJWTError as error:
        raise HTTPException(401, SIGN_IN) from error
    return str(claims.get("email", ""))


def signed_in_handler(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Database,
) -> Handler:
    """Return the signed-in handler, or refuse with a 401 or a 403."""
    if credentials is None:
        raise HTTPException(401, SIGN_IN)
    email = email_of(credentials.credentials)
    row = (
        db.execute(select(handlers).where(handlers.c.email == email))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(403, "This account isn't one of UnderCover's handlers")
    return Handler(**row)


SignedIn = Annotated[Handler, Depends(signed_in_handler)]


def senior_handler(action: str = "") -> Callable[..., Handler]:
    """Return a dependency that allows only a handler who signs off over the limit.

    Anyone else is refused with a 403 that says why, and what they can't do.
    """

    def senior(handler: SignedIn, db: Database) -> Handler:
        if not handler.can_approve_over_limit:
            reason = (
                f"{handler.name} can't sign off payouts over"
                f" {dollars(approval_limit(db))}"
            )
            raise HTTPException(
                403, f"{reason}, so can't {action}" if action else reason
            )
        return handler

    return senior


Senior = Annotated[Handler, Depends(senior_handler())]


@router.get("/me", operation_id="get_signed_in_handler")
def get_signed_in_handler(handler: SignedIn, db: Database) -> SignedInHandler:
    """Get the signed-in handler and the approval limit they work to."""
    return SignedInHandler(handler=handler, approval_limit=approval_limit(db))
