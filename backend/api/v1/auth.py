"""Authentication, token refresh, and RBAC user management endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.v1.schemas import (
    PaginatedResponse,
    RefreshTokenRequest,
    TokenPairResponse,
    UpdateUserRolesRequest,
    UserRegisterRequest,
    UserResponse,
)
from backend.core.config import get_settings
from backend.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    get_current_user,
    hash_password,
    require_roles,
    verify_password,
)
from backend.database.audit import append_audit_event
from backend.database.models import Role, User, UserRole
from backend.database.seed import seed_roles
from backend.database.session import get_db_session

router = APIRouter(tags=["auth"])


def _to_user_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        roles=user.role_names,
        created_at=user.created_at,
    )


@router.post("/auth/token", response_model=TokenPairResponse)
async def login_for_access_token(
    form_data: OAuth2PasswordRequestForm = Depends(),
    session: AsyncSession = Depends(get_db_session),
) -> TokenPairResponse:
    """Authenticate with username and password to obtain JWT access and refresh tokens."""
    user = (await session.execute(select(User).where(User.username == form_data.username))).scalar_one_or_none()

    if user is None or not user.is_active or not verify_password(form_data.password, user.password_hash):
        await append_audit_event(
            session,
            event_type="AUTH_LOGIN_FAILED",
            actor_id=form_data.username,
            actor_role="anonymous",
            resource_type="auth",
            resource_id="token",
            outcome="denied",
            details={"reason": "invalid_credentials_or_inactive"},
        )
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    settings = get_settings()
    roles = user.role_names
    access = create_access_token(subject=user.id, username=user.username, roles=roles, settings=settings)
    refresh = create_refresh_token(subject=user.id, username=user.username, roles=roles, settings=settings)

    await append_audit_event(
        session,
        event_type="AUTH_LOGIN_SUCCEEDED",
        actor_id=user.id,
        actor_role=",".join(roles) or "none",
        resource_type="user",
        resource_id=user.id,
        outcome="allowed",
        details={"username": user.username},
    )
    await session.commit()

    return TokenPairResponse(
        access_token=access,
        refresh_token=refresh,
        expires_in_seconds=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


@router.post("/auth/refresh", response_model=TokenPairResponse)
async def refresh_access_token(
    body: RefreshTokenRequest,
    session: AsyncSession = Depends(get_db_session),
) -> TokenPairResponse:
    """Exchange a valid refresh token for a fresh access/refresh token pair."""
    payload = decode_token(body.refresh_token, expected_type="refresh")
    user = (await session.execute(select(User).where(User.id == str(payload["sub"])))).scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive or no longer exists.",
        )

    settings = get_settings()
    roles = user.role_names
    return TokenPairResponse(
        access_token=create_access_token(subject=user.id, username=user.username, roles=roles, settings=settings),
        refresh_token=create_refresh_token(subject=user.id, username=user.username, roles=roles, settings=settings),
        expires_in_seconds=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


@router.get("/auth/me", response_model=UserResponse)
async def read_current_user(current_user: User = Depends(get_current_user)) -> UserResponse:
    """Return the currently authenticated user profile and active DB roles."""
    return _to_user_response(current_user)


@router.post("/users", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: UserRegisterRequest,
    session: AsyncSession = Depends(get_db_session),
    admin: User = Depends(require_roles(["admin"])),
) -> UserResponse:
    """Create a new user with specified RBAC roles (admin-only)."""
    existing = (
        await session.execute(
            select(User).where((User.username == payload.username) | (User.email == str(payload.email)))
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username or email already registered.",
        )

    roles_map = await seed_roles(session)
    user = User(
        username=payload.username,
        email=str(payload.email),
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    session.add(user)
    await session.flush()

    for role_name in sorted(set(payload.roles)):
        role = roles_map.get(role_name)
        if role is not None:
            session.add(UserRole(user_id=user.id, role_id=role.id))

    await append_audit_event(
        session,
        event_type="USER_CREATED",
        actor_id=admin.id,
        actor_role=",".join(admin.role_names),
        resource_type="user",
        resource_id=user.id,
        outcome="allowed",
        details={"username": user.username, "roles": sorted(set(payload.roles))},
    )
    await session.commit()
    await session.refresh(user, attribute_names=["role_links"])
    return _to_user_response(user)


@router.get("/users", response_model=PaginatedResponse[UserResponse])
async def list_users(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
    _admin: User = Depends(require_roles(["admin"])),
) -> PaginatedResponse[UserResponse]:
    """List users with pagination (admin-only)."""
    total = int((await session.execute(select(func.count(User.id)))).scalar_one())
    users = (
        (await session.execute(select(User).order_by(User.created_at.desc()).limit(limit).offset(offset)))
        .scalars()
        .all()
    )
    return PaginatedResponse(
        items=[_to_user_response(u) for u in users],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.patch("/users/{user_id}/roles", response_model=UserResponse)
async def update_user_roles(
    user_id: str,
    payload: UpdateUserRolesRequest,
    session: AsyncSession = Depends(get_db_session),
    admin: User = Depends(require_roles(["admin"])),
) -> UserResponse:
    """Replace a user's assigned roles (admin-only, audit-logged)."""
    user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    roles_map: dict[str, Role] = await seed_roles(session)
    previous_roles = user.role_names
    user.role_links.clear()
    await session.flush()

    new_role_names = sorted(set(payload.roles))
    for role_name in new_role_names:
        session.add(UserRole(user_id=user.id, role_id=roles_map[role_name].id))

    await append_audit_event(
        session,
        event_type="USER_ROLES_UPDATED",
        actor_id=admin.id,
        actor_role=",".join(admin.role_names),
        resource_type="user",
        resource_id=user.id,
        outcome="allowed",
        details={"previous_roles": previous_roles, "new_roles": new_role_names},
    )
    await session.commit()
    await session.refresh(user, attribute_names=["role_links"])
    return _to_user_response(user)
