import secrets
from datetime import timedelta
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    ACCESS_COOKIE,
    CSRF_COOKIE,
    DB,
    REFRESH_COOKIE,
    CurrentUser,
    check_csrf,
)
from app.core.config import settings
from app.core.errors import Conflict, ServiceUnavailable, Unauthorized, ValidationFailed
from app.core.rate_limit import rate_limit
from app.modules.identity import service
from app.modules.identity.models import AuthIdentity, CustomerProfile, User
from app.modules.identity.schemas import (
    AuthOut,
    ChangePasswordIn,
    EmailIn,
    LoginIn,
    ProfileUpdateIn,
    RegisterIn,
    ResetPasswordIn,
    TokenIn,
    UserOut,
)

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_PATH = f"{settings.api_prefix}/auth"
HINT_COOKIE = "logged_in"  # non-sensitive hint for frontend route redirects; never trusted


async def build_user_out(session: AsyncSession, user: User) -> UserOut:
    from app.modules.sellers.models import SellerProfile  # local import: sellers depends on identity

    seller_status = await session.scalar(select(SellerProfile.status).where(SellerProfile.user_id == user.id))
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        phone=user.phone,
        status=user.status,
        email_verified=user.email_verified_at is not None,
        roles=user.role_codes,
        permissions=sorted(user.permission_codes),
        is_staff=user.is_staff,
        seller_status=seller_status,
        created_at=user.created_at,
    )


def set_auth_cookies(response: Response, access: str, refresh: str) -> None:
    common = {"secure": settings.cookie_secure, "samesite": "lax", "domain": settings.cookie_domain}
    max_refresh = int(timedelta(days=settings.refresh_token_ttl_days).total_seconds())
    response.set_cookie(
        ACCESS_COOKIE,
        access,
        httponly=True,
        path="/",
        max_age=settings.access_token_ttl_minutes * 60,
        **common,
    )
    response.set_cookie(
        REFRESH_COOKIE, refresh, httponly=True, path=REFRESH_PATH, max_age=max_refresh, **common
    )
    response.set_cookie(
        CSRF_COOKIE, secrets.token_urlsafe(32), httponly=False, path="/", max_age=max_refresh, **common
    )
    response.set_cookie(HINT_COOKIE, "1", httponly=False, path="/", max_age=max_refresh, **common)


def clear_auth_cookies(response: Response) -> None:
    for name, path in (
        (ACCESS_COOKIE, "/"),
        (REFRESH_COOKIE, REFRESH_PATH),
        (CSRF_COOKIE, "/"),
        (HINT_COOKIE, "/"),
    ):
        response.delete_cookie(name, path=path, domain=settings.cookie_domain)


@router.post(
    "/register",
    response_model=AuthOut,
    status_code=201,
    dependencies=[Depends(rate_limit("register", 10, 3600))],
)
async def register(data: RegisterIn, request: Request, response: Response, session: DB):
    user = await service.register_customer(session, data, request)
    access, refresh = await service.issue_session(session, user, request)
    await session.commit()
    set_auth_cookies(response, access, refresh)
    return AuthOut(user=await build_user_out(session, user), access_token=access)


@router.post("/login", response_model=AuthOut, dependencies=[Depends(rate_limit("login", 20, 900))])
async def login(data: LoginIn, request: Request, response: Response, session: DB):
    user = await service.authenticate(session, data.email, data.password)
    access, refresh = await service.issue_session(session, user, request)
    await session.commit()
    set_auth_cookies(response, access, refresh)
    return AuthOut(user=await build_user_out(session, user), access_token=access)


@router.post("/refresh", response_model=AuthOut, dependencies=[Depends(rate_limit("refresh", 120, 900))])
async def refresh(request: Request, response: Response, session: DB):
    raw = request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise Unauthorized("Session expired", code="session_expired")
    check_csrf(request)
    user, access, new_raw = await service.rotate_refresh_token(session, raw, request)
    await session.commit()
    set_auth_cookies(response, access, new_raw)
    return AuthOut(user=await build_user_out(session, user), access_token=access)


@router.post("/logout", status_code=204)
async def logout(request: Request, session: DB):
    await service.logout(session, request.cookies.get(REFRESH_COOKIE))
    await session.commit()
    response = Response(status_code=204)
    clear_auth_cookies(response)
    return response


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser, session: DB):
    return await build_user_out(session, user)


@router.patch("/me", response_model=UserOut)
async def update_me(data: ProfileUpdateIn, user: CurrentUser, session: DB):
    if data.full_name is not None:
        user.full_name = " ".join(data.full_name.split())
    if data.phone is not None and data.phone != user.phone:
        taken = await session.scalar(select(User.id).where(User.phone == data.phone, User.id != user.id))
        if taken:
            raise Conflict("This phone number is already in use", code="phone_taken")
        user.phone = data.phone
    if data.marketing_opt_in is not None:
        profile = await session.get(CustomerProfile, user.id)
        if profile:
            profile.marketing_opt_in = data.marketing_opt_in
    await session.commit()
    await session.refresh(user)
    return await build_user_out(session, user)


@router.post("/change-password", status_code=204)
async def change_password(data: ChangePasswordIn, request: Request, user: CurrentUser, session: DB):
    await service.change_password(session, user, data.current_password, data.new_password, request)
    # Keep the current device signed in with a fresh session.
    access, refresh = await service.issue_session(session, user, request)
    await session.commit()
    response = Response(status_code=204)
    set_auth_cookies(response, access, refresh)
    return response


@router.post("/verify-email", response_model=UserOut, dependencies=[Depends(rate_limit("verify", 30, 900))])
async def verify_email(data: TokenIn, session: DB):
    user = await service.verify_email(session, data.token)
    await session.commit()
    return await build_user_out(session, user)


@router.post(
    "/resend-verification", status_code=202, dependencies=[Depends(rate_limit("resend_verify", 5, 3600))]
)
async def resend_verification(user: CurrentUser, session: DB):
    await service.request_email_verification(session, user)
    await session.commit()
    return {"status": "sent"}


@router.post("/forgot-password", status_code=202, dependencies=[Depends(rate_limit("forgot", 5, 3600))])
async def forgot_password(data: EmailIn, session: DB):
    await service.request_password_reset(session, data.email)
    await session.commit()
    return {"status": "If an account exists for this email, a reset link has been sent."}


@router.post("/reset-password", status_code=204, dependencies=[Depends(rate_limit("reset", 10, 3600))])
async def reset_password(data: ResetPasswordIn, request: Request, session: DB):
    await service.reset_password(session, data.token, data.password, request)
    await session.commit()
    response = Response(status_code=204)
    clear_auth_cookies(response)
    return response


# ---------------- Google OAuth (optional; enabled when GOOGLE_CLIENT_ID/SECRET are set) ----------------

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"  # noqa: S105 - URL, not a secret
GOOGLE_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"


def _google_redirect_uri() -> str:
    return f"{settings.public_site_url.rstrip('/')}{settings.api_prefix}/auth/google/callback"


@router.get("/google/start")
async def google_start():
    if not (settings.google_client_id and settings.google_client_secret):
        raise ServiceUnavailable("Google sign-in is not configured", code="google_disabled")
    state = secrets.token_urlsafe(24)
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": _google_redirect_uri(),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "prompt": "select_account",
    }
    resp = RedirectResponse(f"{GOOGLE_AUTH}?{urlencode(params)}")
    resp.set_cookie(
        "oauth_state", state, httponly=True, max_age=600, secure=settings.cookie_secure, samesite="lax"
    )
    return resp


@router.get("/google/callback")
async def google_callback(request: Request, session: DB, code: str = "", state: str = ""):
    if not (settings.google_client_id and settings.google_client_secret):
        raise ServiceUnavailable("Google sign-in is not configured", code="google_disabled")
    if not state or state != request.cookies.get("oauth_state"):
        raise ValidationFailed("Invalid sign-in state", code="oauth_state")
    async with httpx.AsyncClient(timeout=15) as http:
        tok = await http.post(
            GOOGLE_TOKEN,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret.get_secret_value(),
                "redirect_uri": _google_redirect_uri(),
                "grant_type": "authorization_code",
            },
        )
        if tok.status_code != 200:
            raise Unauthorized("Google sign-in failed", code="oauth_failed")
        info = (
            await http.get(GOOGLE_USERINFO, headers={"Authorization": f"Bearer {tok.json()['access_token']}"})
        ).json()
    if not info.get("email_verified") or not info.get("email"):
        raise Unauthorized("Your Google email is not verified", code="oauth_unverified")

    identity = await session.scalar(
        select(AuthIdentity).where(
            AuthIdentity.provider == "google", AuthIdentity.provider_subject == info["sub"]
        )
    )
    if identity:
        user = await session.get(User, identity.user_id)
    else:
        user = await service.get_user_by_email(session, info["email"])
        if user is None:
            user = User(
                email=info["email"].lower(),
                full_name=info.get("name") or info["email"].split("@")[0],
                roles=[await service.get_role(session, "customer")],
            )
            session.add(user)
            await session.flush()
            session.add(CustomerProfile(user_id=user.id))
        session.add(AuthIdentity(user_id=user.id, provider="google", provider_subject=info["sub"]))
    if user is None or user.status != "active":
        raise Unauthorized("Account unavailable", code="account_unavailable")
    user.email_verified_at = user.email_verified_at or service._now()
    access, refresh = await service.issue_session(session, user, request)
    await session.commit()
    resp = RedirectResponse(f"{settings.public_site_url.rstrip('/')}/account")
    set_auth_cookies(resp, access, refresh)
    resp.delete_cookie("oauth_state")
    return resp
