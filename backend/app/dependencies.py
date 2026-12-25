import json
import uuid
from dataclasses import dataclass
from typing import Callable

import jwt
from fastapi import Depends, HTTPException, Path, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.database import get_db, set_rls_user_context
from app.models.member import StockMember
from app.models.revoked_token import RevokedToken
from app.models.store import Store
from app.models.user import User
from app.security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "owner": {
        "store:manage",
        "staff:invite",
        "staff:manage",
        "product:read",
        "product:write",
        "pos:checkout",
        "orders:manage",
        "payment:verify",
        "ai:propose",
        "ai:approve",
        "reports:read",
        "parties:read",
        "parties:write",
        "accounting:read",
        "accounting:write",
        "audit:read",
        "devices:manage",
    },
    "manager": {
        "product:read",
        "product:write",
        "pos:checkout",
        "orders:manage",
        "payment:verify",
        "ai:propose",
        "ai:approve",
        "reports:read",
        "parties:read",
        "parties:write",
        "accounting:read",
        "accounting:write",
        "audit:read",
    },
    "cashier": {
        "product:read",
        "pos:checkout",
        "payment:verify",
        "reports:read",
        "parties:read",
    },
}

OWNER_ONLY_PERMISSIONS: frozenset[str] = frozenset({
    "store:manage",
    "staff:invite",
    "staff:manage",
    "devices:manage",
})
ALL_PERMISSIONS: frozenset[str] = frozenset().union(*ROLE_PERMISSIONS.values())
STAFF_GRANTABLE_PERMISSIONS: frozenset[str] = ALL_PERMISSIONS - OWNER_ONLY_PERMISSIONS


def parse_custom_permissions_json(custom_permissions_json: str | None) -> list[str]:
    if not custom_permissions_json:
        return []
    try:
        custom = json.loads(custom_permissions_json)
        if isinstance(custom, list):
            return sorted({str(p) for p in custom})
    except ValueError:
        pass
    return []


def resolve_member_permissions(role: str, custom_permissions_json: str | None) -> set[str]:
    """Resolve effective permissions; strip owner-only/unknown keys from non-owners."""
    allowed = set(ROLE_PERMISSIONS.get(role, set()))
    if role != "owner":
        for perm in parse_custom_permissions_json(custom_permissions_json):
            if perm in STAFF_GRANTABLE_PERMISSIONS:
                allowed.add(perm)
    return allowed


@dataclass
class StoreContext:
    user: User
    store: Store
    membership: StockMember


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")

    try:
        payload = decode_access_token(credentials.credentials)
        if payload.get("type") is not None and payload.get("type") != "access":
            raise ValueError("Invalid token type")
        user_id = uuid.UUID(str(payload.get("sub")))
    except (jwt.PyJWTError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")

    set_rls_user_context(db, user_id)

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User account is inactive")

    token_version = payload.get("tv")
    if isinstance(token_version, bool) or not isinstance(token_version, int) or token_version != user.token_version:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token has been revoked")

    jti = payload.get("jti")
    if jti and db.query(RevokedToken.jti).filter(RevokedToken.jti == str(jti)).first() is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token has been revoked")

    return user


def require_permission(permission: str) -> Callable[..., StoreContext]:
    def _dependency(
        store_id: uuid.UUID = Path(..., description="Active store UUID"),
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> StoreContext:
        store = db.get(Store, store_id)
        if store is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Store not found")

        membership = (
            db.query(StockMember)
            .filter(
                StockMember.user_id == user.id,
                StockMember.store_id == store_id,
                StockMember.is_active.is_(True),
            )
            .first()
        )
        if membership is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: you are not an active member of this store",
            )

        allowed = resolve_member_permissions(membership.role, membership.custom_permissions_json)
        if permission not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient role permissions ({membership.role}) for {permission}",
            )
        return StoreContext(user=user, store=store, membership=membership)

    return _dependency
