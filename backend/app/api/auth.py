"""Sign-in, sign-out, first-run bootstrap and the caller's own account."""

from __future__ import annotations

import logging
from dataclasses import asdict
from datetime import timedelta
from typing import cast

from fastapi import APIRouter, Depends, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from sqlmodel import Session

from .. import base_path, config
from ..auth import (
    CodedHTTPException,
    current_user,
    flag_enrollment,
    two_factor_requirement,
)
from ..context import get_ctx, get_session
from ..logging_config import CONSOLE_ONLY
from ..models import User, as_utc, require_id
from ..openapi_responses import IMAGE_JPEG, RAW
from ..schemas import (
    AllowedChannelRead,
    AuthLoginResult,
    AuthState,
    AuthUserRead,
    BootstrapRequest,
    ForgotPasswordRequest,
    InviteAcceptRequest,
    InviteCheckRequest,
    InviteInfo,
    LoginRequest,
    MeUpdate,
    PasswordChange,
    PasswordResetRequest,
    PasswordVerify,
    ReauthRequest,
    RemovedAccounts,
    SessionList,
    SessionRead,
    TotpLoginRequest,
    TwoFactorConfirm,
    TwoFactorProof,
    TwoFactorRecoveryCodes,
    TwoFactorSetup,
    TwoFactorSetupRequest,
    TwoFactorStatus,
)
from ..services import app_settings, uploads
from ..services.auth import (
    accounts,
    alerts,
    avatars,
    device_cookie,
    invites,
    login_tickets,
    passwords,
    reset_codes,
    sessions,
    totp,
    two_factor,
    user_agent,
)
from ..services.auth.accounts import AuthUser
from ..services.auth.limiter import Attempt, Throttled
from ..services.auth.runtime import AuthRuntime
from ..services.notifications import events

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _runtime(request: Request) -> AuthRuntime:
    return cast(AuthRuntime, request.app.state.auth)


def user_read(user: AuthUser) -> AuthUserRead:
    return AuthUserRead(
        id=user.id,
        username=user.username,
        is_admin=user.is_admin,
        permissions=sorted(user.permissions),
        avatar_version=user.avatar_version,
        share_downloads=user.share_downloads,
        two_factor_enabled=user.two_factor_enabled,
        two_factor_enrollment_required=user.must_enroll_two_factor,
        allowed_channels=None
        if user.allowed is None
        else [AllowedChannelRead(**asdict(c)) for c in user.allowed.channels],
        hide_comments=user.hide_comments,
        hide_youtube_links=user.hide_youtube_links,
    )


def _set_session_cookie(
    response: Response, request: Request, runtime: AuthRuntime, token: str
) -> None:
    response.set_cookie(
        accounts.SESSION_COOKIE,
        token,
        max_age=int(accounts.SESSION_TTL / timedelta(seconds=1)),
        httponly=True,
        samesite="lax",
        secure=runtime.is_https(request),
        path=base_path.cookie_path(),
    )
    _drop_root_cookie(response, accounts.SESSION_COOKIE)


def _drop_root_cookie(response: Response, name: str) -> None:
    """Under a base path, end the cookie from before it was set: the browser
    sends both, and the old one would win."""
    if config.BASE_PATH:
        response.delete_cookie(name, path="/")


def _narrow_cookies(request: Request, response: Response) -> None:
    """Give a browser that is signed in its cookies again, for the base path only.

    From before Horde moved there they hold for the whole address, so the other
    apps at it receive them. The request does not say which kind it carries.
    """
    runtime = _runtime(request)
    for name, max_age in (
        (accounts.SESSION_COOKIE, int(accounts.SESSION_TTL / timedelta(seconds=1))),
        (device_cookie.COOKIE, device_cookie.MAX_AGE_SEC),
    ):
        value = base_path.first_cookie(request, name)
        if value is None:
            continue
        response.set_cookie(
            name,
            value,
            max_age=max_age,
            httponly=True,
            samesite="lax",
            secure=runtime.is_https(request),
            path=base_path.cookie_path(),
        )
        _drop_root_cookie(response, name)


def _end_session_cookie(response: Response) -> None:
    response.delete_cookie(accounts.SESSION_COOKIE, path=base_path.cookie_path())
    _drop_root_cookie(response, accounts.SESSION_COOKIE)


def _announce_new_device(
    request: Request, session: Session, runtime: AuthRuntime, user: User
) -> None:
    """Notify (if anyone subscribed) when no live session of ``user`` looks like this one."""
    device = user_agent.describe(request.headers.get("user-agent"))
    known = {s.device for s in sessions.list_sessions(session, require_id(user))}
    if device in known:
        return
    get_ctx(request).notifier.emit(
        events.NEW_DEVICE_SIGN_IN,
        {
            "username": user.username,
            "device": device,
            "address": runtime.client_address(request),
        },
        dedupe_key=f"new-device:{user.id}:{device}",
        dedupe_ttl=300,
    )


def _open_session(
    session: Session,
    request: Request,
    response: Response,
    runtime: AuthRuntime,
    user,
    *,
    announce: bool = True,
) -> None:
    if announce:
        _announce_new_device(request, session, runtime, user)
    token = accounts.start_session(
        session,
        user,
        user_agent=request.headers.get("user-agent"),
        ip=runtime.client_address(request),
    )
    _set_session_cookie(response, request, runtime, token)


@router.get("/state", response_model=AuthState)
def auth_state(
    request: Request, response: Response, session: Session = Depends(get_session)
):
    """What the SPA needs to decide between setup, sign-in and the app."""
    user: AuthUser | None = getattr(request.state, "user", None)
    if config.BASE_PATH and user:
        _narrow_cookies(request, response)
    return AuthState(
        users_exist=accounts.count_users(session) > 0,
        authenticated=user is not None,
        user=user_read(user) if user else None,
        setup_completed=bool(app_settings.load().get("setup_completed")),
    )


@router.post("/bootstrap", response_model=AuthLoginResult)
def bootstrap(
    payload: BootstrapRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
):
    """Create the first (administrator) account. Refused once any user exists."""
    runtime = _runtime(request)
    with runtime.bootstrap_lock:
        if accounts.count_users(session) > 0:
            raise accounts.AlreadyBootstrapped("An account already exists")
        user = accounts.create_user(
            session,
            payload.username,
            payload.password,
            is_admin=True,
            share_downloads=payload.share_downloads,
        )
    _open_session(session, request, response, runtime, user, announce=False)
    return AuthLoginResult(user=user_read(AuthUser.of(user)))


def _begin(
    request: Request,
    key: str,
    *,
    known: bool = True,
    device: str | None = None,
    code_name: str | None = None,
) -> Attempt:
    """Reserve one try for ``key`` (a username, or ``reset:``/``password:`` + name).

    429 while the key must wait, or while its free tries are all in flight: the
    password or code is only hashed and checked once this has returned, and the
    caller settles the attempt (``failure`` / ``success``) when it has judged it.
    Leaving the ``with`` block unsettled gives the try back.
    """
    runtime = _runtime(request)
    try:
        return runtime.limiter.begin(
            runtime.client_address(request),
            key,
            known=known,
            device=device,
            code_name=code_name,
        )
    except Throttled as exc:
        raise CodedHTTPException(
            429,
            f"Too many failed attempts. Try again in {exc.wait} "
            f"{'second' if exc.wait == 1 else 'seconds'}.",
            "rate_limited",
            headers={"Retry-After": str(exc.wait)},
        ) from exc


def _known_device(
    request: Request, runtime: AuthRuntime, user: User | None
) -> str | None:
    """The device id if the browser holds a current known-device cookie for ``user``."""
    value = base_path.first_cookie(request, device_cookie.COOKIE)
    return device_cookie.verify(runtime.secret(), value, user) if value else None


def _remember_device(
    response: Response, request: Request, runtime: AuthRuntime, user: User
) -> None:
    """Hand the browser a fresh known-device cookie for ``user``.

    A new device id every time: nothing read from the request goes into the cookie.
    """
    response.set_cookie(
        device_cookie.COOKIE,
        device_cookie.sign(runtime.secret(), user, device_cookie.new_device_id()),
        max_age=device_cookie.MAX_AGE_SEC,
        httponly=True,
        samesite="lax",
        secure=runtime.is_https(request),
        path=base_path.cookie_path(),
    )
    _drop_root_cookie(response, device_cookie.COOKIE)


def _note_failed_sign_in(
    request: Request, session: Session, runtime: AuthRuntime, username: str
) -> None:
    """Count a failed sign-in for the "someone is guessing" notification.

    Only names that belong to an account are counted, so spraying made-up names
    neither fills the table nor hides an attack on a real one.
    """
    user = accounts.get_by_username(session, username)
    if user is None:
        return
    payload = runtime.failure_watch.note(
        user.username_norm, runtime.client_address(request)
    )
    if payload is not None:
        payload["username"] = user.username
        get_ctx(request).notifier.emit(
            events.LOGIN_FAILURES,
            payload,
            dedupe_key=f"login-failures:{user.username_norm}",
            dedupe_ttl=alerts.COOLDOWN_SEC,
        )


def _complete_sign_in(
    session: Session,
    request: Request,
    response: Response,
    runtime: AuthRuntime,
    user: User,
) -> AuthLoginResult:
    """The last step of every way in: start the session (the caller settled the throttle)."""
    _remember_device(response, request, runtime, user)
    # The password was remembered after all: pending reset codes go.
    runtime.reset_codes.discard(user.username_norm)
    _open_session(session, request, response, runtime, user)
    return AuthLoginResult(user=user_read(flag_enrollment(runtime, AuthUser.of(user))))


def _totp_required(runtime: AuthRuntime, user: User) -> CodedHTTPException:
    """The answer to a correct password when the account has a second step."""
    ticket = runtime.pending_logins.issue(runtime.secret(), user)
    return CodedHTTPException(
        401,
        "Enter the code from your authenticator app",
        "totp_required",
        extra={"pending_token": ticket},
    )


@router.post("/login", response_model=AuthLoginResult)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
):
    runtime = _runtime(request)
    if runtime.config.disabled:
        raise CodedHTTPException(
            400, "Sign-in is disabled on this server", "auth_disabled"
        )
    norm = payload.username.strip().lower()
    row = accounts.get_by_username(session, norm)
    device = _known_device(request, runtime, row)
    with _begin(request, norm, known=row is not None, device=device) as attempt:
        with runtime.hashing.slot(known_device=device is not None, made_up=row is None):
            user = accounts.authenticate(
                session,
                payload.username,
                payload.password,
                dummy_hash=runtime.dummy_hash(),
            )
        if user is None:
            attempt.failure()
            # A name that is no account may be a password typed in the wrong box;
            # the log (also read in the app) keeps it out.
            logger.warning(
                "Failed sign-in for %s from %s",
                repr(norm[:64]) if row is not None else "a name that is no account",
                runtime.client_address(request),
            )
            _note_failed_sign_in(request, session, runtime, norm)
            raise CodedHTTPException(
                401, "Invalid username or password", "invalid_credentials"
            )
        if two_factor.is_enabled(user):
            # A right password proves nothing about the second factor. It uses up
            # a try like a wrong guess (a phished password cannot be hashed at
            # will); a right code forgives it, and the failure counters are not
            # cleared until then, so alternating right passwords with wrong codes
            # cannot reset the throttle.
            attempt.password_accepted()
            raise _totp_required(runtime, user)
        attempt.success()
    return _complete_sign_in(session, request, response, runtime, user)


@router.post("/login/totp", response_model=AuthLoginResult)
def login_totp(
    payload: TotpLoginRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
):
    """Second step: trade the ticket from ``totp_required`` and a code for the session.

    The code is an authenticator code or an unused recovery code. Wrong codes
    count in the same throttle as wrong passwords; five wrong tries burn the ticket.
    """
    runtime = _runtime(request)
    _refuse_when_auth_disabled(runtime)
    expired = CodedHTTPException(
        401, "That sign-in expired. Enter your password again.", "totp_ticket_invalid"
    )
    ticket = login_tickets.parse(payload.pending_token)
    if ticket is None:
        raise expired
    user = accounts.get_user(session, ticket.user_id)
    if (
        user is None
        or user.disabled
        or not two_factor.is_enabled(user)
        or not login_tickets.verify(
            runtime.secret(), ticket, login_tickets.ticket_epoch(user)
        )
    ):
        raise expired
    with _begin(
        request,
        user.username_norm,
        device=_known_device(request, runtime, user),
        code_name=user.username_norm,
    ) as attempt:
        if not runtime.pending_logins.attempt(ticket):
            raise expired
        if (
            two_factor.check_code(session, user, payload.code, key=runtime.secret())
            is None
        ):
            attempt.failure(code_step=True)
            logger.warning(
                "Failed second step for %r from %s",
                user.username_norm[:64],
                runtime.client_address(request),
            )
            _note_failed_sign_in(request, session, runtime, user.username_norm)
            raise CodedHTTPException(
                401, "That code is wrong or has already been used", "invalid_totp"
            )
        if not runtime.pending_logins.finish(ticket):
            raise expired  # a parallel request used this ticket first
        attempt.success(code_step=True)
    accounts.mark_login(session, user)
    return _complete_sign_in(session, request, response, runtime, user)


@router.post("/logout", status_code=204)
def logout(
    request: Request,
    session: Session = Depends(get_session),
    _user: AuthUser = Depends(current_user),
):
    token = base_path.first_cookie(request, accounts.SESSION_COOKIE)
    if token:
        accounts.end_session(session, token)
    response = Response(status_code=204)
    _end_session_cookie(response)
    return response


def _refuse_when_auth_disabled(runtime: AuthRuntime) -> None:
    if runtime.config.disabled:
        raise CodedHTTPException(
            400, "Sign-in is disabled on this server", "auth_disabled"
        )


# Invite tokens have 192 bits, so guessing is hopeless; the throttle only keeps a
# client from hammering these public routes. Keyed per address, so one noisy
# client cannot slow down everyone else's invites.
def _invite_key(request: Request) -> str:
    return f"invite:{_runtime(request).client_address(request)}"


@router.post("/invite/check", response_model=InviteInfo)
def check_invite(
    payload: InviteCheckRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> InviteInfo:
    """Whether an invite link still works, and who it is for (the join page)."""
    _refuse_when_auth_disabled(_runtime(request))
    with _begin(request, _invite_key(request)) as attempt:
        invite = invites.find_valid(session, payload.token)
        if invite is None:
            attempt.failure()
            raise invites.InvalidInvite(
                "This invite link is not valid. It may have been used or expired."
            )
        attempt.success()
    return InviteInfo(label=invite.label, expires_at=as_utc(invite.expires_at))


@router.post("/invite/accept", response_model=AuthLoginResult)
def accept_invite(
    payload: InviteAcceptRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
) -> AuthLoginResult:
    """Create a member account with an invite link, and sign it in."""
    runtime = _runtime(request)
    _refuse_when_auth_disabled(runtime)
    with _begin(request, _invite_key(request)) as attempt:
        if invites.find_valid(session, payload.token) is None:
            attempt.failure()
            raise invites.InvalidInvite(
                "This invite link is not valid. It may have been used or expired."
            )
        attempt.success()
        with runtime.hashing.slot():
            user = invites.redeem(
                session, payload.token, payload.username, payload.password
            )
    _open_session(session, request, response, runtime, user, announce=False)
    return AuthLoginResult(user=user_read(flag_enrollment(runtime, AuthUser.of(user))))


@router.post("/forgot", status_code=204)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    session: Session = Depends(get_session),
):
    """Write a one-time reset code for ``username`` to the server log.

    The answer is the same whether or not the account exists, so the form does
    not reveal usernames. The code reaches only whoever can read the log.
    """
    runtime = _runtime(request)
    _refuse_when_auth_disabled(runtime)
    user = accounts.get_by_username(session, payload.username)
    if user is None or user.disabled:
        return Response(status_code=204)
    code = runtime.reset_codes.issue(
        user.username_norm,
        reset_codes.account_binding(require_id(user), user.password_hash),
    )
    if code is None:
        return Response(status_code=204)  # asked again within the cooldown
    minutes = int(reset_codes.CODE_TTL_SEC // 60)
    logger.warning(
        "PASSWORD RESET CODE for %r: %s  (asked from %s; valid %d minutes, "
        "single use). Enter it on the sign-in page under 'Forgot password?'.",
        user.username,
        code,
        runtime.client_address(request),
        minutes,
        # Reading the host's log proves ownership; the in-app server log must not.
        extra=CONSOLE_ONLY,
    )
    return Response(status_code=204)


@router.post("/reset", response_model=AuthLoginResult)
def reset_password(
    payload: PasswordResetRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
):
    """Set a new password with a code from the server log, and sign in.

    Every other session of the account is signed out.
    """
    runtime = _runtime(request)
    _refuse_when_auth_disabled(runtime)
    norm = payload.username.strip().lower()
    user = accounts.get_by_username(session, payload.username)
    with _begin(request, f"reset:{norm}", known=user is not None) as attempt:
        # Refuse a weak password before using the code, so it can be retried. Run
        # for every name, known or not, so the answer does not reveal accounts.
        accounts.check_password_policy(payload.new_password)
        # Take the hashing slot first: a busy server must not burn the code.
        with runtime.hashing.slot(made_up=user is None):
            # One step under a lock: a code works for exactly one request.
            if (
                user is None
                or user.disabled
                or not runtime.reset_codes.redeem(
                    user.username_norm,
                    payload.code,
                    reset_codes.account_binding(require_id(user), user.password_hash),
                )
            ):
                attempt.failure()
                raise CodedHTTPException(
                    400,
                    "That reset code is wrong or has expired. Ask for a new one.",
                    "invalid_reset_code",
                )
            attempt.success()
            accounts.set_password(session, user, payload.new_password)
    logger.info("password reset with a log code for %r", user.username)
    if two_factor.is_enabled(user):
        # The log proves the password may change, not who is typing: the second
        # step is still due. The password is already new; the ticket is for it.
        raise _totp_required(runtime, user)
    _open_session(session, request, response, runtime, user)
    return AuthLoginResult(user=user_read(flag_enrollment(runtime, AuthUser.of(user))))


def _password_attempt(
    request: Request, user: AuthUser, *, code_step: bool = False
) -> Attempt:
    """A reserved try at the signed-in user's own password (and, if asked, a code).

    Guessing the current password is guessing the password: same throttle as
    sign-in, counted under its own key so it cannot lock the account out of
    signing in.
    """
    return _begin(
        request,
        f"password:{user.username.lower()}",
        code_name=user.username.lower() if code_step else None,
    )


def _check_own_password(
    request: Request, session: Session, user: AuthUser, password: str, attempt: Attempt
) -> User:
    """The user's row once ``password`` is proven to be theirs; a wrong one is judged a failure."""
    runtime = _runtime(request)
    row = accounts.get_user(session, user.id)
    with runtime.hashing.slot():
        matched = row is not None and passwords.verify_password(
            password, row.password_hash
        )
    if row is None or not matched:
        attempt.failure()
        # Guessing the password with a stolen cookie is guessing like any other.
        _note_failed_sign_in(request, session, runtime, user.username)
        raise CodedHTTPException(400, "Current password is incorrect", "wrong_password")
    return row


def _verify_current_password(
    request: Request, session: Session, user: AuthUser, password: str
) -> User:
    """The signed-in user's row, once ``password`` is proven to be theirs."""
    with _password_attempt(request, user) as attempt:
        row = _check_own_password(request, session, user, password, attempt)
        attempt.success()
    return row


@router.post("/password", status_code=204)
def change_password(
    payload: PasswordChange,
    request: Request,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Change your own password. Your other browsers are signed out."""
    row = _verify_current_password(request, session, user, payload.current_password)
    token = base_path.first_cookie(request, accounts.SESSION_COOKIE)
    with _runtime(request).hashing.slot():
        accounts.set_password(
            session,
            row,
            payload.new_password,
            keep_token_hash=accounts.hash_token(token) if token else None,
        )
    return Response(status_code=204)


@router.post("/verify-password", status_code=204)
def verify_password(
    payload: PasswordVerify,
    request: Request,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Check your own password (204, or 400 ``wrong_password``) and change nothing.

    A device asks before it keeps a check value of the password for offline
    unlock, so a typo cannot lock the owner out of their own downloads.
    """
    _verify_current_password(request, session, user, payload.password)
    return Response(status_code=204)


@router.post("/reauth", status_code=204)
def reauthenticate(
    payload: ReauthRequest,
    request: Request,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Prove your password (and a code, with two-factor authentication) to this browser again.

    The sensitive administrator actions (a new account, another account's
    password, ...) need this within the last 10 minutes of a sign-in; they answer
    403 ``reauth_required`` otherwise. Same throttle as the other password checks.
    """
    row = _own_row(session, request, user)
    token = base_path.first_cookie(request, accounts.SESSION_COOKIE)
    if not token:
        raise CodedHTTPException(401, "Sign in to continue", "auth_required")
    if two_factor.is_enabled(row):
        _prove_second_factor(request, session, user, payload.password, payload.code)
    else:
        _verify_current_password(request, session, user, payload.password)
    accounts.mark_reauthenticated(session, token)
    return Response(status_code=204)


@router.patch("/me", response_model=AuthUserRead)
def update_me(
    payload: MeUpdate,
    request: Request,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Change your own preferences (whether other accounts see your downloads).

    Stopping sharing needs your password: devices keep a check value derived from
    it, so the downloads can still be unlocked offline.
    """
    if not payload.share_downloads:
        if not payload.current_password:
            raise CodedHTTPException(
                400,
                "Enter your password to stop sharing your downloads",
                "password_required",
            )
        _verify_current_password(request, session, user, payload.current_password)
    row = accounts.set_share_downloads(session, user.id, payload.share_downloads)
    return user_read(AuthUser.of(row))


@router.get("/removed-accounts", response_model=RemovedAccounts)
def removed_accounts(
    ids: list[int] = Query(default=[], alias="id", max_length=100),
    session: Session = Depends(get_session),
):
    """Which of these accounts no longer exist.

    A browser that several people use asks about those that saved private downloads
    in it: only the owner may remove those, so once the account is gone the others
    may. It tells nothing else about an account.
    """
    existing = accounts.existing_ids(session, ids)
    return RemovedAccounts(removed=sorted(set(ids) - existing))


# --- Two-factor authentication -----------------------------------------------------------

#: Secrets and recovery codes must not be kept by any cache.
_NO_STORE = {"Cache-Control": "no-store"}


def _own_row(session: Session, request: Request, user: AuthUser) -> User:
    """The caller's row, for the two-factor routes (which make no sense without sign-in)."""
    _refuse_when_auth_disabled(_runtime(request))
    row = accounts.get_user(session, user.id)
    if row is None:
        raise CodedHTTPException(401, "Sign in to continue", "auth_required")
    return row


def _prove_second_factor(
    request: Request, session: Session, user: AuthUser, password: str, code: str
) -> User:
    """The caller's row once they gave the current password *and* a valid code.

    Turning two-factor authentication off, or replacing its recovery codes, is as sensitive
    as signing in, so both factors are checked, and a wrong guess of either counts
    in the same per-user throttle as a wrong current password. A wrong code also
    feeds the name's code counter (see ``limiter``). One reserved try covers both
    checks: a right password must not wipe the wrong codes counted before it.
    """
    runtime = _runtime(request)
    with _password_attempt(request, user, code_step=True) as attempt:
        row = _check_own_password(request, session, user, password, attempt)
        if two_factor.check_code(session, row, code, key=runtime.secret()) is None:
            attempt.failure(code_step=True)
            _note_failed_sign_in(request, session, runtime, user.username)
            raise CodedHTTPException(
                400, "That code is wrong or has already been used", "invalid_totp"
            )
        attempt.success(code_step=True)
    return row


@router.get("/2fa", response_model=TwoFactorStatus)
def two_factor_status(
    request: Request,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Whether your account signs in with a second step, and how many recovery codes are left."""
    row = _own_row(session, request, user)
    enabled = two_factor.is_enabled(row)
    return TwoFactorStatus(
        enabled=enabled,
        enabled_at=as_utc(row.totp_enabled_at) if enabled else None,
        recovery_codes_left=two_factor.recovery_codes_left(session, user.id)
        if enabled
        else 0,
        required=two_factor.required_for(
            two_factor_requirement(_runtime(request)), is_admin=user.is_admin
        ),
    )


@router.post("/2fa/setup", response_model=TwoFactorSetup)
def two_factor_setup(
    payload: TwoFactorSetupRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Start setting up two-factor authentication: a new secret, as text and as a QR code.

    Needs your current password (someone holding only a stolen session must not be
    able to attach their own authenticator). Nothing changes at sign-in until
    ``/2fa/confirm`` accepts a code; calling this again starts over with a new secret.
    """
    _own_row(session, request, user)
    row = _verify_current_password(request, session, user, payload.current_password)
    secret = two_factor.begin_enrollment(session, row)
    uri = totp.provisioning_uri(secret, row.username)
    response.headers.update(_NO_STORE)
    return TwoFactorSetup(
        secret=totp.group_secret(secret),
        otpauth_uri=uri,
        qr_svg=two_factor.qr_svg(uri),
    )


@router.post("/2fa/confirm", response_model=TwoFactorRecoveryCodes)
def two_factor_confirm(
    payload: TwoFactorConfirm,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Finish setup with a current code. Turns it on and returns the recovery codes once.

    Your other browsers were signed in without a second step, so they are signed out.
    """
    runtime = _runtime(request)
    row = _own_row(session, request, user)
    with _password_attempt(request, user) as attempt:
        try:
            codes = two_factor.confirm_enrollment(
                session, row, payload.code, key=runtime.secret()
            )
        except two_factor.InvalidCode:
            attempt.failure()
            raise
    token = base_path.first_cookie(request, accounts.SESSION_COOKIE)
    sessions.revoke_others(session, user.id, token)
    response.headers.update(_NO_STORE)
    return TwoFactorRecoveryCodes(recovery_codes=codes)


@router.post("/2fa/disable", status_code=204)
def two_factor_disable(
    payload: TwoFactorProof,
    request: Request,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Turn two-factor authentication off. Needs your password and a current (or recovery) code."""
    _own_row(session, request, user)
    row = _prove_second_factor(
        request, session, user, payload.current_password, payload.code
    )
    two_factor.disable(session, row)
    return Response(status_code=204)


@router.post("/2fa/recovery-codes", response_model=TwoFactorRecoveryCodes)
def two_factor_new_recovery_codes(
    payload: TwoFactorProof,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Replace the recovery codes; the old ones stop working. Shown once."""
    _own_row(session, request, user)
    row = _prove_second_factor(
        request, session, user, payload.current_password, payload.code
    )
    codes = two_factor.regenerate_recovery_codes(
        session, row, key=_runtime(request).secret()
    )
    response.headers.update(_NO_STORE)
    return TwoFactorRecoveryCodes(recovery_codes=codes)


@router.get("/sessions", response_model=SessionList)
def list_my_sessions(
    request: Request,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Your signed-in devices, most recently active first."""
    token = base_path.first_cookie(request, accounts.SESSION_COOKIE)
    rows = sessions.list_sessions(session, user.id, current_token=token)
    return SessionList(items=[SessionRead(**asdict(row)) for row in rows])


# Declared before ``/sessions/{session_id}`` so the literal path wins.
@router.post("/sessions/revoke-others", status_code=204)
def revoke_other_sessions(
    request: Request,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Sign out everywhere except this browser."""
    token = base_path.first_cookie(request, accounts.SESSION_COOKIE)
    sessions.revoke_others(session, user.id, token)
    return Response(status_code=204)


@router.delete("/sessions/{session_id}", status_code=204)
def revoke_my_session(
    session_id: int,
    request: Request,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Sign one of your devices out. Ending this browser's own session signs you out."""
    revoked = sessions.revoke(session, user.id, session_id)
    response = Response(status_code=204)
    token = base_path.first_cookie(request, accounts.SESSION_COOKIE)
    if token and accounts.hash_token(token) == revoked:
        _end_session_cookie(response)
    return response


@router.post("/avatar", response_model=AuthUserRead)
def upload_avatar(
    file: UploadFile,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Set your own profile picture (any image; stored as a square JPEG)."""
    data = uploads.read_upload_bytes(file, uploads.IMAGE_MAX_BYTES)
    if not data:
        raise CodedHTTPException(400, "Empty file", "empty_file")
    try:
        row = avatars.set_avatar(session, user.id, data)
    except ValueError as exc:
        raise CodedHTTPException(400, "Could not read image", "bad_image") from exc
    return user_read(AuthUser.of(row))


@router.delete("/avatar", response_model=AuthUserRead)
def remove_avatar(
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Remove your own profile picture."""
    return user_read(AuthUser.of(avatars.clear_avatar(session, user.id)))


@router.get("/avatar/{user_id}", response_class=RAW, responses=IMAGE_JPEG)
def get_avatar(
    user_id: int,
    session: Session = Depends(get_session),
    _user: AuthUser = Depends(current_user),
):
    """Any account's profile picture, for any signed-in user (it is shown to others)."""
    row = session.get(User, user_id)
    path = avatars.existing_avatar(row) if row is not None else None
    if path is None:
        raise CodedHTTPException(404, "No profile picture", "no_avatar")
    # The URL carries ?v=avatar_version, so a new upload is a new URL.
    return FileResponse(
        path,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )
