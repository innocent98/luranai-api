"""Authentication and registration Pydantic schemas."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.services.billing.currency import normalize_country

REFERRAL_CODE_MAX_LENGTH = 64


# Company registration schemas (self-service)
class CompanyRegistrationRequest(BaseModel):
    """Schema for self-service company registration."""

    model_config = ConfigDict(extra="forbid")

    # Company information
    company_name: str = Field(
        ...,
        min_length=2,
        max_length=255,
        description="Company name (becomes tenant name)",
    )
    company_display_name: str | None = Field(
        None,
        min_length=2,
        max_length=255,
        description="Display name (defaults to company_name)",
    )

    # Admin user information
    admin_full_name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Full name of the admin user",
    )
    admin_email: EmailStr = Field(
        ...,
        description="Admin email address (will receive verification email)",
    )

    # Optional audit claim token (public website audit run before signup)
    claim_token: str | None = Field(
        None,
        min_length=1,
        max_length=128,
        description="Claim token from a public audit run before signup (optional)",
    )

    # Optional marketer referral code. Deliberately lenient: a bad value is dropped to None
    # rather than rejected, so a referral code can never fail (or change the outcome of) a signup.
    referral_code: str | None = Field(
        None,
        description="Marketer referral code (optional; ignored if blank, malformed or unknown)",
    )
    referral_source: Literal["cookie", "form"] | None = Field(
        None,
        description="Where the code came from: the luran_ref cookie or the form field",
    )

    # Optional ISO-2 country hint that sets the initial billing currency (NG => NGN, else USD).
    # Lenient like referral_code: anything unusable becomes None and never fails a signup.
    signup_country: str | None = Field(
        None,
        description="ISO-2 country code (optional; ignored if malformed)",
    )

    @field_validator("signup_country", mode="before")
    @classmethod
    def _drop_unusable_signup_country(cls, value: object) -> str | None:
        """Anything that is not two ASCII letters becomes None; never a validation error."""
        return normalize_country(value)

    @field_validator("referral_code", mode="before")
    @classmethod
    def _drop_unusable_referral_code(cls, value: object) -> str | None:
        """Blank, over-long or non-text values become None; never a validation error."""
        if not isinstance(value, str):
            return None
        value = value.strip()
        if not value or len(value) > REFERRAL_CODE_MAX_LENGTH:
            return None
        return value

    @field_validator("referral_source", mode="before")
    @classmethod
    def _drop_unusable_referral_source(cls, value: object) -> str | None:
        """Anything other than "cookie" or "form" becomes None (treated as "form")."""
        if isinstance(value, str) and value.strip().lower() in ("cookie", "form"):
            return value.strip().lower()
        return None


class CompanyRegistrationResponse(BaseModel):
    """Schema for company registration response."""

    message: str = Field(..., description="Success message")
    tenant_id: UUID = Field(..., description="Created tenant ID")
    admin_email: str = Field(..., description="Admin email address")
    verification_required: bool = Field(
        ...,
        description="Whether email verification is required",
    )


# Email verification schemas
class EmailVerificationRequest(BaseModel):
    """Schema for email verification."""

    token: str = Field(..., min_length=1, description="Email verification token")


class EmailVerificationResponse(BaseModel):
    """Schema for email verification response."""

    message: str = Field(..., description="Success message")
    verified: bool = Field(..., description="Whether verification was successful")


# Password reset schemas
class PasswordResetRequest(BaseModel):
    """Schema for requesting password reset."""

    email: EmailStr = Field(..., description="User email address")


class PasswordResetResponse(BaseModel):
    """Schema for password reset request response."""

    message: str = Field(..., description="Success message")
    email_sent: bool = Field(..., description="Whether reset email was sent")


class PasswordResetConfirm(BaseModel):
    """Schema for confirming password reset with token."""

    token: str = Field(..., min_length=1, description="Password reset token")
    new_password: str = Field(
        ...,
        min_length=8,
        max_length=100,
        description="New password",
    )


class PasswordResetConfirmResponse(BaseModel):
    """Schema for password reset confirmation response."""

    message: str = Field(..., description="Success message")
    password_changed: bool = Field(
        ...,
        description="Whether password was successfully changed",
    )


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(..., description="Token expiration in seconds")
    must_change_password: bool = Field(
        default=False, description="Whether user must change password on next login"
    )


class ForcePasswordChangeRequest(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=100, description="New password to set")
