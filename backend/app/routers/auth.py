import re

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from jwt import InvalidTokenError as JWTError
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import User
from app.rate_limit import limiter
from app.schemas import (
    TokenResponse,
    RefreshRequest,
    RegisterRequest,
    UserOut,
    UpdateProfileRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    ResetPasswordRequest,
    AvatarUploadRequest,
)
from app.security import (
    hash_password,
    verify_password,
    validate_password_strength,
    generate_reset_token,
    create_access_token,
    create_refresh_token,
    decode_token,
    get_current_user,
    CurrentUser,
)
from app.services import security_audit
from datetime import datetime, timezone

router = APIRouter(prefix="/api/auth", tags=["auth"])

USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_AVATAR_BYTES = 2 * 1024 * 1024  # 2MB, base64-decoded size


def _get_user_or_404(db: Session, username: str) -> User:
    user = db.query(User).filter(User.username == username).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


@router.post("/login", response_model=TokenResponse)
@limiter.limit(settings.rate_limit_login)
def login(request: Request, form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    """Real, database-backed login — checks the users table, not a hardcoded credential."""
    user = db.query(User).filter(User.username == form_data.username).first()
    if not user or not verify_password(form_data.password, user.password_hash):
        security_audit.record_login_failed(db, username=form_data.username, user=user)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
        )
    security_audit.record_login_success(db, user=user)
    access_token = create_access_token(subject=user.username, role=user.role, organization_id=user.organization_id)
    refresh_token = create_refresh_token(subject=user.username, role=user.role, organization_id=user.organization_id)
    return TokenResponse(access_token=access_token, refresh_token=refresh_token, role=user.role)


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit(settings.rate_limit_register)
def register(request: Request, payload: RegisterRequest, db: Session = Depends(get_db)):
    """Creates a real account and logs the user straight in (returns tokens like /login)."""
    username = payload.username.strip()
    email = payload.email.strip().lower()

    if not USERNAME_RE.match(username):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username must be 3-32 characters (letters, numbers, ._- only).",
        )
    if not EMAIL_RE.match(email):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Enter a valid email address.")

    password_error = validate_password_strength(payload.password)
    if password_error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=password_error)

    if db.query(User).filter(User.username == username).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="That username is already taken.")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="That email is already registered.")

    from app.models import Organization
    default_org = db.query(Organization).filter(Organization.slug == settings.default_organization_slug).first()

    user = User(
        organization_id=default_org.id if default_org else None,
        username=username,
        email=email,
        password_hash=hash_password(payload.password),
        display_name=username,
        role="user",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    security_audit.record_register(db, user=user)

    access_token = create_access_token(subject=user.username, role=user.role, organization_id=user.organization_id)
    refresh_token = create_refresh_token(subject=user.username, role=user.role, organization_id=user.organization_id)
    return TokenResponse(access_token=access_token, refresh_token=refresh_token, role=user.role)


@router.post("/refresh", response_model=TokenResponse)
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)):
    """Exchange a still-valid refresh token for a new access token (and a rotated refresh token)."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired refresh token",
    )
    try:
        decoded = decode_token(payload.refresh_token)
    except JWTError:
        raise credentials_exception

    if decoded.get("type") != "refresh":
        raise credentials_exception

    username = decoded.get("sub")
    if not username:
        raise credentials_exception
    # Resolve the account from the database so deleted users and changed roles
    # cannot continue refreshing credentials from stale claims.
    user = db.query(User).filter(User.username == username).first()
    if user is None:
        raise credentials_exception
    role = user.role

    access_token = create_access_token(subject=username, role=role, organization_id=user.organization_id)
    new_refresh_token = create_refresh_token(subject=username, role=role, organization_id=user.organization_id)
    return TokenResponse(access_token=access_token, refresh_token=new_refresh_token, role=role)


@router.get("/me", response_model=UserOut)
def get_me(current: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    return _get_user_or_404(db, current.username)


@router.patch("/me", response_model=UserOut)
def update_me(
    payload: UpdateProfileRequest,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Updates display name and/or email for the logged-in user — a real row update, not local state."""
    user = _get_user_or_404(db, current.username)

    if payload.email is not None:
        email = payload.email.strip().lower()
        if not EMAIL_RE.match(email):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Enter a valid email address.")
        existing = db.query(User).filter(User.email == email, User.id != user.id).first()
        if existing:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="That email is already registered.")
        user.email = email

    if payload.display_name is not None:
        display_name = payload.display_name.strip()
        if len(display_name) > 64:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Display name is too long.")
        user.display_name = display_name

    db.commit()
    db.refresh(user)
    return user


@router.post("/avatar", response_model=UserOut)
def upload_avatar(
    payload: AvatarUploadRequest,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Stores a small avatar image (as a base64 data URL) against the user's row."""
    data = payload.avatar_data
    if not data.startswith("data:image/"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Avatar must be an image file.")

    # Rough size check on the base64 payload (base64 is ~4/3 the size of the raw bytes).
    b64_part = data.split(",", 1)[-1]
    approx_bytes = len(b64_part) * 3 // 4
    if approx_bytes > MAX_AVATAR_BYTES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Avatar image must be under 2MB.")

    user = _get_user_or_404(db, current.username)
    user.avatar_data = data
    db.commit()
    db.refresh(user)
    return user


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Requires the current password — a real check against the stored hash, not a client-side toggle."""
    user = _get_user_or_404(db, current.username)

    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Current password is incorrect.")

    password_error = validate_password_strength(payload.new_password)
    if password_error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=password_error)

    if verify_password(payload.new_password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be different from your current password.",
        )

    user.password_hash = hash_password(payload.new_password)
    db.commit()
    security_audit.record_password_changed(db, user=user)
    return {"detail": "Password changed successfully."}


@router.post("/forgot-password")
@limiter.limit(settings.rate_limit_forgot_password)
def forgot_password(request: Request, payload: ForgotPasswordRequest, db: Session = Depends(get_db)):
    """
    Real, database-backed reset-token flow. No email server is configured in
    this project, so instead of actually sending mail, this mocks the 'send'
    step: in non-production environments it returns the reset link directly
    in the response (clearly labeled) so the flow is fully testable end to
    end. In production, only the generic confirmation message is returned —
    the link would go out over a real email provider instead.
    """
    email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == email).first()

    generic_response = {
        "detail": "If an account with that email exists, password reset instructions have been sent.",
    }

    if not user:
        # Same response whether or not the account exists, so this endpoint
        # can't be used to enumerate registered emails.
        return generic_response

    raw_token, token_hash, expires = generate_reset_token()
    user.reset_token_hash = token_hash
    user.reset_token_expires = expires
    db.commit()
    security_audit.record_password_reset_requested(db, user=user)

    if settings.environment != "production":
        generic_response["dev_reset_token"] = raw_token
        generic_response["dev_note"] = (
            "No email server is configured — this token is only returned here because "
            "ENVIRONMENT is not 'production'. Use it on the Reset Password page."
        )

    return generic_response


@router.post("/reset-password")
def reset_password(payload: ResetPasswordRequest, db: Session = Depends(get_db)):
    """Consumes a reset token (from /forgot-password) to set a new password."""
    password_error = validate_password_strength(payload.new_password)
    if password_error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=password_error)

    invalid_exception = HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="This reset link is invalid or has expired. Request a new one.",
    )

    candidates = db.query(User).filter(User.reset_token_hash.isnot(None)).all()
    matched_user = None
    for candidate in candidates:
        if verify_password(payload.token, candidate.reset_token_hash):
            matched_user = candidate
            break

    if not matched_user:
        raise invalid_exception

    expires = matched_user.reset_token_expires
    if expires and expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if not expires or expires < datetime.now(timezone.utc):
        raise invalid_exception

    matched_user.password_hash = hash_password(payload.new_password)
    matched_user.reset_token_hash = None
    matched_user.reset_token_expires = None
    db.commit()
    security_audit.record_password_reset_completed(db, user=matched_user)
    return {"detail": "Password reset successfully. You can now sign in with your new password."}
