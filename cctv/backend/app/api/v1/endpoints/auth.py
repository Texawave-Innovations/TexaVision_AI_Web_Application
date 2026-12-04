from __future__ import annotations

import hashlib
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, BackgroundTasks, Request, Response
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from ....core import audit
from ....core.deps import CurrentUser, DbSession, password_version
from ....core.exceptions import ConflictError, ForbiddenError, UnauthorizedError, ValidationError
from ....core.permissions import effective_permissions
from ....core.ratelimit import forgot_limiter, login_limiter, register_limiter, reset_limiter
from ....core.settings import get_saas_settings
from ....core.security import (create_access_token, create_refresh_token, decode_token, hash_password,
                               password_needs_rehash, verify_password)
from ....models.auth import PasswordResetToken, RefreshToken, Role, User
from ....notifications import account_mail
from ....models.organization import Organization
from ....schemas.auth import (AuthResponse, ChangePasswordRequest, ForgotPasswordRequest, LoginRequest, MeRead, RefreshRequest,
                              RegisterRequest, ResetPasswordRequest, TokenPair, UserRead)
from ....schemas.organizations import check_slug

router = APIRouter(prefix="/auth", tags=["auth"])
_DUMMY_HASH = hash_password("timing-equalizer-not-a-real-password")
log = logging.getLogger("auth")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s[:90] or "company"


def _issue_tokens(db, user: User) -> TokenPair:
    refresh = create_refresh_token(str(user.id))
    claims = decode_token(refresh)
    db.add(RefreshToken(user_id=user.id, jti=claims["jti"],
                        expires_at=datetime.fromtimestamp(claims["exp"], tz=timezone.utc)))
    return TokenPair(access_token=create_access_token(str(user.id), {"role": user.role.value, "pc": password_version(user)}), refresh_token=refresh)


@router.post("/register", response_model=AuthResponse, status_code=201)
async def register(body: RegisterRequest, request: Request, db: DbSession):
    """Create a new company (organization) and its first Company Admin."""
    if not get_saas_settings().allow_registration:
        raise ForbiddenError("Self-registration is disabled. Ask the platform administrator to create your organization.")
    ip = request.client.host if request.client else "-"
    register_limiter.check(ip)                       # 429 after too many attempts from one address within the hour
    register_limiter.fail(ip)                        # every attempt counts, successful or not
    email = body.email.lower()
    if (await db.execute(select(User.id).where(User.email == email))).first():
        raise ConflictError("Email already registered")
    if body.slug:
        try:
            slug = check_slug(body.slug)
        except ValueError as e:
            raise ValidationError(str(e)) from e
        if (await db.execute(select(Organization.id).where(Organization.slug == slug))).first():
            raise ConflictError("Company slug already taken")
    else:
        slug = _slugify(body.company_name)
        if (await db.execute(select(Organization.id).where(Organization.slug == slug))).first():
            slug = f"{slug[:90]}-{secrets.token_hex(2)}"

    org = Organization(name=body.company_name.strip(), slug=slug)
    db.add(org)
    try:
        await db.flush()
        user = User(organization_id=org.id, email=email, hashed_password=hash_password(body.password),
                    full_name=body.full_name.strip(), role=Role.COMPANY_ADMIN, password_changed_at=_now())
        db.add(user)
        await db.flush()
    except IntegrityError as e:
        raise ConflictError("Email or company already registered") from e
    audit.record(db, action="auth.register", user=user, org_id=org.id, resource_type="organization",
                 resource_id=org.id, request=request)
    tokens = _issue_tokens(db, user)
    await db.commit()  # commit BEFORE responding: the client uses the token immediately (the get_db commit can run after the response is sent)
    return AuthResponse(**tokens.model_dump(), user=UserRead.model_validate(user), organization_id=org.id)


@router.post("/login", response_model=AuthResponse)
async def login(body: LoginRequest, request: Request, db: DbSession):
    email = body.email.lower()
    key = f"{email}|{request.client.host if request.client else '-'}"
    login_limiter.check(key)
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    ok = verify_password(body.password, user.hashed_password if user else _DUMMY_HASH)
    if not (user and ok and user.is_active):
        login_limiter.fail(key)
        audit.record(db, action="auth.login_failed", user=None, org_id=user.organization_id if user else None,
                     resource_type="user", resource_id=user.id if user else None, request=request)
        await db.commit()  # keep the audit row even though we raise
        raise UnauthorizedError("Invalid email or password")
    if user.organization_id is not None:
        org = await db.get(Organization, user.organization_id)
        if org is None or not org.is_active:
            raise ForbiddenError("Organization is suspended")
    login_limiter.reset(key)
    if password_needs_rehash(user.hashed_password):
        user.hashed_password = hash_password(body.password)
    user.last_login = _now()
    audit.record(db, action="auth.login", user=user, resource_type="user", resource_id=user.id, request=request)
    tokens = _issue_tokens(db, user)
    return AuthResponse(**tokens.model_dump(), user=UserRead.model_validate(user), organization_id=user.organization_id)


@router.post("/refresh", response_model=TokenPair)
async def refresh(body: RefreshRequest, request: Request, db: DbSession):
    """Rotate the refresh token. Re-using an already-rotated token revokes every session of that user."""
    try:
        claims = decode_token(body.refresh_token)
        if claims.get("type") != "refresh" or not claims.get("jti"):
            raise jwt.InvalidTokenError("wrong type")
    except jwt.InvalidTokenError:
        raise UnauthorizedError("Invalid or expired refresh token")
    row = (await db.execute(select(RefreshToken).where(RefreshToken.jti == claims["jti"]))).scalar_one_or_none()
    if row is None:
        raise UnauthorizedError("Invalid or expired refresh token")
    if row.revoked_at is not None:
        await db.execute(update(RefreshToken).where(RefreshToken.user_id == row.user_id, RefreshToken.revoked_at.is_(None))
                         .values(revoked_at=_now()))
        audit.record(db, action="auth.refresh_reuse_detected", org_id=None, resource_type="user",
                     resource_id=row.user_id, request=request)
        await db.commit()
        raise UnauthorizedError("Invalid or expired refresh token")
    user = (await db.execute(select(User).where(User.id == row.user_id, User.is_active.is_(True)))).scalar_one_or_none()
    if user is None:
        raise UnauthorizedError("Invalid or expired refresh token")
    row.revoked_at = _now()
    return _issue_tokens(db, user)


@router.post("/logout", status_code=204)
async def logout(body: RefreshRequest, request: Request, db: DbSession):
    try:
        claims = decode_token(body.refresh_token)
    except jwt.InvalidTokenError:
        return Response(status_code=204)
    row = (await db.execute(select(RefreshToken).where(RefreshToken.jti == claims.get("jti")))).scalar_one_or_none()
    if row is not None and row.revoked_at is None:
        row.revoked_at = _now()
        audit.record(db, action="auth.logout", org_id=None, resource_type="user", resource_id=row.user_id, request=request)
    return Response(status_code=204)


@router.get("/me", response_model=MeRead)
async def me(user: CurrentUser, db: DbSession):
    org = await db.get(Organization, user.organization_id) if user.organization_id else None
    perms = await effective_permissions(db, user.role, user.organization_id)
    return MeRead(user=UserRead.model_validate(user), organization_name=org.name if org else None,
                  permissions=sorted(perms))


# ---- password change / reset ---------------------------------------------------------------------
def _hash_token(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


async def _revoke_sessions(db, user_id) -> None:
    await db.execute(update(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
                     .values(revoked_at=_now()))


@router.post("/change-password", response_model=TokenPair)
async def change_password(body: ChangePasswordRequest, request: Request, user: CurrentUser, db: DbSession):
    """Verify the current password, set the new one, revoke EVERY refresh token (other sessions are signed out) and return a
    fresh token pair for this session. Access tokens issued before the change stop working."""
    key = f"chg|{user.id}"
    login_limiter.check(key)
    if not verify_password(body.current_password, user.hashed_password):
        login_limiter.fail(key)
        audit.record(db, action="auth.password_change_failed", user=user, resource_type="user", resource_id=user.id, request=request)
        await db.commit()
        raise ValidationError("The current password is incorrect")
    if body.new_password == body.current_password:
        raise ValidationError("The new password must be different from the current one")
    login_limiter.reset(key)
    user.hashed_password = hash_password(body.new_password)
    user.password_changed_at = _now()
    await _revoke_sessions(db, user.id)
    audit.record(db, action="auth.password_changed", user=user, resource_type="user", resource_id=user.id, request=request)
    tokens = _issue_tokens(db, user)
    await db.commit()
    return tokens


GENERIC_FORGOT = {"detail": "If an account exists for that e-mail address, a password reset link has been sent."}


@router.post("/forgot-password", status_code=202)
async def forgot_password(body: ForgotPasswordRequest, request: Request, background: BackgroundTasks, db: DbSession):
    """Always answers the same way, so it cannot be used to discover which e-mail addresses are registered. A single-use,
    expiring token is created (hash only stored) and its link is e-mailed through the verified SMTP configuration."""
    s = get_saas_settings()
    ip = request.client.host if request.client else "-"
    forgot_limiter.check(ip)
    forgot_limiter.fail(ip)
    user = (await db.execute(select(User).where(User.email == body.email.lower(), User.is_active.is_(True)))).scalar_one_or_none()
    if user is not None and user.organization_id is not None:
        org = await db.get(Organization, user.organization_id)
        if org is None or not org.is_active:
            user = None
    base = s.app_base_url or (str(request.base_url).rstrip("/") if s.environment.lower() != "production" else "")
    if user is not None and base:
        recent = (await db.execute(select(func.count()).select_from(PasswordResetToken).where(
            PasswordResetToken.user_id == user.id, PasswordResetToken.created_at > _now() - timedelta(minutes=15)))).scalar_one()
        if recent < 3:                                                   # at most 3 e-mails per account per 15 minutes
            token = secrets.token_urlsafe(32)
            db.add(PasswordResetToken(user_id=user.id, token_hash=_hash_token(token), requested_ip=ip,
                                      expires_at=_now() + timedelta(minutes=s.password_reset_minutes)))
            audit.record(db, action="auth.password_reset_requested", user=user, resource_type="user", resource_id=user.id, request=request)
            await db.commit()
            link = f"{base}/#/reset-password?token={token}"
            background.add_task(account_mail.send_plain, user.email, "Reset your TexaVision AI password",
                                f"Hello {user.full_name},\n\nUse this link to choose a new password (valid for {s.password_reset_minutes} minutes, "
                                f"one use only):\n\n{link}\n\nIf you did not ask for this, ignore this e-mail; your password has not changed.\n")
    elif user is not None:
        log.warning("password reset requested but APP_BASE_URL is not set (production): no e-mail sent")
    return GENERIC_FORGOT


@router.post("/reset-password", status_code=200)
async def reset_password(body: ResetPasswordRequest, request: Request, db: DbSession):
    """Consume a reset token (atomically: one use only, must be unexpired), set the new password and sign out every session."""
    ip = request.client.host if request.client else "-"
    reset_limiter.check(ip)
    now = _now()
    row = (await db.execute(update(PasswordResetToken).where(
        PasswordResetToken.token_hash == _hash_token(body.token), PasswordResetToken.used_at.is_(None),
        PasswordResetToken.expires_at > now).values(used_at=now).returning(PasswordResetToken.user_id))).first()
    user = await db.get(User, row[0]) if row else None
    if user is not None and user.organization_id is not None:
        org = await db.get(Organization, user.organization_id)
        if org is None or not org.is_active:
            user = None
    if user is None or not user.is_active:
        reset_limiter.fail(ip)
        await db.commit()
        raise ValidationError("This reset link is invalid or has expired. Request a new one.")
    user.hashed_password = hash_password(body.new_password)
    user.password_changed_at = now
    await db.execute(update(PasswordResetToken).where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
                     .values(used_at=now))                                 # any other outstanding link dies too
    await _revoke_sessions(db, user.id)
    audit.record(db, action="auth.password_reset", user=user, resource_type="user", resource_id=user.id, request=request)
    await db.commit()
    return {"detail": "Password updated. Sign in with your new password."}
