import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.domains.identity.dependencies import get_current_user, require_organization
from app.domains.identity.models import (
    Membership,
    MembershipStatus,
    Organization,
    OrganizationRole,
    RefreshSession,
    RefreshTokenFamily,
    User,
)
from app.domains.identity.schemas import (
    LoginRequest,
    MembershipResponse,
    MembershipUpdate,
    OrganizationCreate,
    OrganizationResponse,
    OrganizationUpdate,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from app.domains.identity.security import (
    create_access_token,
    create_refresh_token,
    hash_password,
    refresh_token_hash,
    verify_password,
)

auth_router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])
organization_router = APIRouter(prefix="/api/v1/organizations", tags=["organizations"])
membership_router = APIRouter(prefix="/api/v1/memberships", tags=["memberships"])


def set_refresh_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        "refresh_token",
        token,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite=settings.refresh_cookie_samesite,
        max_age=settings.refresh_token_days * 86400,
        path="/api/v1/auth",
    )


def set_csrf_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        "csrf_token",
        token,
        httponly=False,
        secure=settings.refresh_cookie_secure,
        samesite=settings.refresh_cookie_samesite,
        max_age=settings.refresh_token_days * 86400,
        path="/api/v1/auth",
    )


def validate_auth_origin(origin: str | None, cors_origins: list[str]) -> None:
    if origin is not None and origin not in cors_origins:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid request origin")


def validate_csrf(csrf_cookie: str | None, csrf_header: str | None) -> None:
    if not csrf_cookie or not csrf_header or not secrets.compare_digest(csrf_cookie, csrf_header):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF validation failed")


def issue_refresh_session(
    db: Session, user: User, family: RefreshTokenFamily | None = None
) -> tuple[str, RefreshSession]:
    settings = get_settings()
    token = create_refresh_token()
    now = datetime.now(timezone.utc)
    if family is None:
        family = RefreshTokenFamily(
            user_id=user.id,
            expires_at=now + timedelta(days=settings.refresh_token_days),
        )
        db.add(family)
        db.flush()
    session = RefreshSession(
        user_id=user.id,
        family_id=family.id,
        token_hash=refresh_token_hash(token),
        expires_at=now + timedelta(days=settings.refresh_token_days),
    )
    db.add(session)
    db.flush()
    return token, session


@auth_router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> User:
    if db.scalar(select(User).where(User.email == str(payload.email).lower())):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")
    user = User(
        email=str(payload.email).lower(),
        password_hash=hash_password(payload.password),
        first_name=payload.first_name,
        last_name=payload.last_name,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@auth_router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest, response: Response, db: Session = Depends(get_db)
) -> TokenResponse:
    user = db.scalar(select(User).where(User.email == str(payload.email).lower()))
    if (
        user is None
        or not user.is_active
        or not verify_password(payload.password, user.password_hash)
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    refresh, _ = issue_refresh_session(db, user)
    csrf = secrets.token_urlsafe(32)
    db.commit()
    set_refresh_cookie(response, refresh)
    set_csrf_cookie(response, csrf)
    return TokenResponse(access_token=create_access_token(user.id))


@auth_router.get("/me", response_model=UserResponse)
def me(user: User = Depends(get_current_user)) -> User:
    return user


@auth_router.post("/refresh", response_model=TokenResponse)
def refresh(
    response: Response,
    refresh_token: str | None = Cookie(default=None),
    csrf_token: str | None = Cookie(default=None),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
    origin: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> TokenResponse:
    validate_auth_origin(origin, get_settings().cors_origin_list)
    validate_csrf(csrf_token, x_csrf_token)
    if refresh_token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token required"
        )
    digest = refresh_token_hash(refresh_token)
    session = db.scalar(
        select(RefreshSession).where(RefreshSession.token_hash == digest).with_for_update()
    )
    now = datetime.now(timezone.utc)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token is unknown"
        )
    family = db.get(RefreshTokenFamily, session.family_id)
    if family is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh family is unknown"
        )
    if (
        family.revoked_at is not None
        or session.revoked_at is not None
        or session.expires_at <= now
        or family.expires_at <= now
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token revoked or expired"
        )
    if session.consumed_at is not None:
        family.revoked_at = now
        db.execute(
            select(RefreshSession).where(RefreshSession.family_id == family.id).with_for_update()
        )
        for family_session in db.scalars(
            select(RefreshSession).where(RefreshSession.family_id == family.id)
        ):
            family_session.revoked_at = now
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh-token replay detected"
        )
    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User inactive")

    session.consumed_at = now
    new_token, replacement = issue_refresh_session(db, user, family)
    session.replaced_by_id = replacement.id
    db.commit()
    set_refresh_cookie(response, new_token)
    set_csrf_cookie(response, secrets.token_urlsafe(32))
    return TokenResponse(access_token=create_access_token(user.id))


@auth_router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    refresh_token: str | None = Cookie(default=None),
    csrf_token: str | None = Cookie(default=None),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
    origin: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> None:
    validate_auth_origin(origin, get_settings().cors_origin_list)
    validate_csrf(csrf_token, x_csrf_token)
    if refresh_token:
        session = db.scalar(
            select(RefreshSession).where(
                RefreshSession.token_hash == refresh_token_hash(refresh_token)
            )
        )
        if session is not None:
            family = db.get(RefreshTokenFamily, session.family_id)
            if family is not None:
                family.revoked_at = datetime.now(timezone.utc)
            for family_session in db.scalars(
                select(RefreshSession).where(RefreshSession.family_id == session.family_id)
            ):
                family_session.revoked_at = datetime.now(timezone.utc)
            db.commit()
    response.delete_cookie("refresh_token", path="/api/v1/auth")
    response.delete_cookie("csrf_token", path="/api/v1/auth")
    return None


@organization_router.post(
    "", response_model=OrganizationResponse, status_code=status.HTTP_201_CREATED
)
def create_organization(
    payload: OrganizationCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Organization:
    if db.scalar(select(Organization).where(Organization.slug == payload.slug.lower())):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Organization slug already exists"
        )
    organization = Organization(
        name=payload.name, slug=payload.slug.lower(), description=payload.description
    )
    db.add(organization)
    db.flush()
    db.add(
        Membership(
            user_id=user.id,
            organization_id=organization.id,
            role=OrganizationRole.ADMINISTRATOR,
            status=MembershipStatus.ACTIVE,
        )
    )
    db.commit()
    db.refresh(organization)
    return organization


@organization_router.get("", response_model=list[OrganizationResponse])
def list_organizations(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[Organization]:
    return list(
        db.scalars(
            select(Organization)
            .join(Membership, Membership.organization_id == Organization.id)
            .where(
                Membership.user_id == user.id,
                Membership.status == MembershipStatus.ACTIVE,
                Organization.is_active,
            )
        ).all()
    )


@organization_router.get("/{organization_id}", response_model=OrganizationResponse)
def organization_details(
    organization_id: uuid.UUID,
    context: tuple[Organization, Membership] = Depends(require_organization(set(OrganizationRole))),
) -> dict[str, object]:
    organization, membership = context
    return {
        "id": organization.id,
        "name": organization.name,
        "slug": organization.slug,
        "description": organization.description,
        "is_active": organization.is_active,
        "created_at": organization.created_at,
        "role": membership.role,
    }


@organization_router.patch("/{organization_id}", response_model=OrganizationResponse)
def update_organization(
    organization_id: uuid.UUID,
    payload: OrganizationUpdate,
    context: tuple[Organization, Membership] = Depends(
        require_organization({OrganizationRole.ADMINISTRATOR})
    ),
    db: Session = Depends(get_db),
) -> Organization:
    organization = context[0]
    if payload.name is not None:
        organization.name = payload.name
    if payload.description is not None:
        organization.description = payload.description
    db.commit()
    db.refresh(organization)
    return organization


@membership_router.get("/{organization_id}", response_model=list[MembershipResponse])
def list_memberships(
    organization_id: uuid.UUID,
    context: tuple[Organization, Membership] = Depends(
        require_organization({OrganizationRole.ADMINISTRATOR})
    ),
    db: Session = Depends(get_db),
) -> list[Membership]:
    return list(
        db.scalars(
            select(Membership).where(
                Membership.organization_id == organization_id,
                Membership.status == MembershipStatus.ACTIVE,
            )
        ).all()
    )


@membership_router.patch("/{organization_id}/{membership_id}", response_model=MembershipResponse)
def update_membership(
    organization_id: uuid.UUID,
    membership_id: uuid.UUID,
    payload: MembershipUpdate,
    context: tuple[Organization, Membership] = Depends(
        require_organization({OrganizationRole.ADMINISTRATOR})
    ),
    db: Session = Depends(get_db),
) -> Membership:
    membership = db.get(Membership, membership_id)
    if (
        membership is None
        or membership.organization_id != organization_id
        or membership.status != MembershipStatus.ACTIVE
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Membership not found")
    if membership.user_id == context[1].user_id and payload.role != context[1].role:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot change own role")
    if (
        membership.role == OrganizationRole.ADMINISTRATOR
        and payload.role != OrganizationRole.ADMINISTRATOR
    ):
        active_admins = db.scalar(
            select(func.count(Membership.id)).where(
                Membership.organization_id == organization_id,
                Membership.status == MembershipStatus.ACTIVE,
                Membership.role == OrganizationRole.ADMINISTRATOR,
            )
        )
        if active_admins is not None and active_admins <= 1:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Organization must have an active administrator",
            )
    membership.role = payload.role
    db.commit()
    db.refresh(membership)
    return membership


@membership_router.delete(
    "/{organization_id}/{membership_id}", status_code=status.HTTP_204_NO_CONTENT
)
def remove_membership(
    organization_id: uuid.UUID,
    membership_id: uuid.UUID,
    context: tuple[Organization, Membership] = Depends(
        require_organization({OrganizationRole.ADMINISTRATOR})
    ),
    db: Session = Depends(get_db),
) -> Response:
    membership = db.get(Membership, membership_id)
    if (
        membership is None
        or membership.organization_id != organization_id
        or membership.status != MembershipStatus.ACTIVE
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Membership not found")
    if membership.id == context[1].id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Cannot remove own membership"
        )
    if membership.role == OrganizationRole.ADMINISTRATOR:
        active_admins = db.scalar(
            select(func.count(Membership.id)).where(
                Membership.organization_id == organization_id,
                Membership.status == MembershipStatus.ACTIVE,
                Membership.role == OrganizationRole.ADMINISTRATOR,
            )
        )
        if active_admins is not None and active_admins <= 1:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Organization must have an active administrator",
            )
    membership.status = MembershipStatus.REMOVED
    now = datetime.now(timezone.utc)
    families = db.scalars(
        select(RefreshTokenFamily).where(RefreshTokenFamily.user_id == membership.user_id)
    ).all()
    for family in families:
        family.revoked_at = now
    for family_session in db.scalars(
        select(RefreshSession).where(RefreshSession.user_id == membership.user_id)
    ):
        family_session.revoked_at = now
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
