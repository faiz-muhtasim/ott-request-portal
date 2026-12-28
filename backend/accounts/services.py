import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password, make_password
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from .models import EmailVerificationOTP, RegistrationRequest

logger = logging.getLogger(__name__)
User = get_user_model()

OTP_EXPIRY_MINUTES = 10
MAX_OTP_ATTEMPTS = 5
OTP_RESEND_COOLDOWN_SECONDS = 60


class DuplicatePendingRegistrationError(Exception):
    """Raised when an email already has a registration awaiting admin approval."""


class OTPCooldownError(Exception):
    """Raised when a visitor requests a new OTP before the cooldown expires."""

    def __init__(self, retry_after: int):
        super().__init__("Please wait before requesting another verification code.")
        self.retry_after = retry_after


class EmailDeliveryError(Exception):
    """Raised when the OTP email cannot be sent."""


class RegistrationActionError(Exception):
    """Raised when an admin approval/rejection/user action violates business rules."""


def normalize_email(email: str) -> str:
    return email.strip().lower()


def generate_otp_code() -> str:
    """Generate a cryptographically secure 6-digit numeric OTP."""
    return f"{secrets.randbelow(1_000_000):06d}"


def send_otp_email(*, email: str, full_name: str, otp_code: str) -> None:
    subject = "Verify your email for OTT Request Portal"
    message = (
        f"Hello {full_name},\n\n"
        f"Your verification code is: {otp_code}\n\n"
        f"This code will expire in {OTP_EXPIRY_MINUTES} minutes. "
        "If you did not request access, you can ignore this email.\n"
    )
    # Never log otp_code.
    send_mail(
        subject=subject,
        message=message,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[email],
        fail_silently=False,
    )


def send_admin_registration_notification(
    registration_request: RegistrationRequest,
) -> bool:
    admin_email = getattr(settings, "ADMIN_NOTIFICATION_EMAIL", "").strip()
    if not admin_email:
        logger.warning(
            "ADMIN_NOTIFICATION_EMAIL is not configured; skipping registration notification."
        )
        return False

    subject = "New OTT Request Portal registration awaiting approval"
    verified_at = (
        registration_request.email_verified_at.isoformat()
        if registration_request.email_verified_at
        else "unknown"
    )
    message = (
        "A new registration request has verified its email address and is awaiting your approval.\n\n"
        f"Full name: {registration_request.full_name}\n"
        f"Email: {registration_request.email}\n"
        f"Verified at (UTC): {verified_at}\n"
    )
    try:
        send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[admin_email],
            fail_silently=False,
        )
        return True
    except Exception:
        logger.exception(
            "Failed to send admin notification for registration request %s",
            registration_request.id,
        )
        return False


def send_account_activated_email(*, email: str, full_name: str) -> bool:
    base_url = getattr(settings, "PORTAL_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    login_url = f"{base_url}/login.html"
    subject = "Your OTT Request Portal account is now active"
    message = (
        f"Hello {full_name},\n\n"
        "Good news! Your registration request has been approved and your account is now active.\n\n"
        f"You can now log in here: {login_url}\n"
    )
    try:
        send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            fail_silently=False,
        )
        return True
    except Exception:
        logger.exception("Failed to send account activation email to %s", email)
        return False


def send_registration_rejected_email(
    *,
    email: str,
    full_name: str,
    rejection_reason: str | None = None,
) -> bool:
    subject = "Update on your OTT Request Portal registration"
    reason_block = (
        f"\nReason: {rejection_reason}\n" if rejection_reason else "\n"
    )
    message = (
        f"Hello {full_name},\n\n"
        "Your registration request for the OTT Request Portal was not approved at this time."
        f"{reason_block}\n"
        "If you think this was a mistake, please contact the administrator.\n"
    )
    try:
        send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            fail_silently=False,
        )
        return True
    except Exception:
        logger.exception("Failed to send registration rejection email to %s", email)
        return False


def request_registration_otp(
    *,
    full_name: str,
    email: str,
    password: str = "",
    is_resend: bool = False,
) -> None:
    """Create or refresh a pending registration request and email a fresh OTP.

    Silently returns without sending mail when a User account already exists for
    the email, reducing account-enumeration risk.
    """
    normalized_email = normalize_email(email)
    cleaned_name = full_name.strip()

    if User.objects.filter(email__iexact=normalized_email).exists():
        return

    now = timezone.now()

    with transaction.atomic():
        pending_request = (
            RegistrationRequest.objects.select_for_update()
            .filter(
                email__iexact=normalized_email,
                status__in=[
                    RegistrationRequest.Status.PENDING_EMAIL_VERIFICATION,
                    RegistrationRequest.Status.PENDING_APPROVAL,
                ],
            )
            .first()
        )

        if pending_request is not None:
            if pending_request.status == RegistrationRequest.Status.PENDING_APPROVAL:
                raise DuplicatePendingRegistrationError(
                    "A registration request for this email is already pending approval."
                )

            latest_otp = pending_request.otps.order_by("-created_at").first()
            if latest_otp is not None:
                elapsed = (now - latest_otp.created_at).total_seconds()
                if elapsed < OTP_RESEND_COOLDOWN_SECONDS:
                    retry_after = max(
                        1, int(OTP_RESEND_COOLDOWN_SECONDS - elapsed)
                    )
                    raise OTPCooldownError(retry_after=retry_after)

            pending_request.full_name = cleaned_name
            pending_request.email = normalized_email
            update_fields = ["full_name", "email"]
            if password:
                pending_request.password_hash = make_password(password)
                update_fields.append("password_hash")
            elif not pending_request.password_hash:
                raise RegistrationActionError(
                    "Please submit your password again to continue registration."
                )
            pending_request.save(update_fields=update_fields)

            pending_request.otps.filter(is_invalidated=False).update(
                is_invalidated=True
            )
        else:
            if is_resend or not password:
                raise RegistrationActionError(
                    "Please complete the registration form including your password."
                )
            pending_request = RegistrationRequest.objects.create(
                full_name=cleaned_name,
                email=normalized_email,
                password_hash=make_password(password),
                status=RegistrationRequest.Status.PENDING_EMAIL_VERIFICATION,
            )

        otp_code = generate_otp_code()
        EmailVerificationOTP.objects.create(
            registration_request=pending_request,
            otp_hash=make_password(otp_code),
            expires_at=now + timedelta(minutes=OTP_EXPIRY_MINUTES),
        )

        try:
            send_otp_email(
                email=normalized_email,
                full_name=cleaned_name,
                otp_code=otp_code,
            )
        except Exception as exc:
            logger.exception(
                "Failed to deliver OTP email for registration request %s",
                pending_request.id,
            )
            raise EmailDeliveryError(
                "Unable to send verification email right now. Please try again later."
            ) from exc


def verify_registration_otp(
    *, email: str, otp_code: str
) -> tuple[bool, str, RegistrationRequest | None]:
    """Verify an OTP for a pending registration request.

    Returns (success, detail_message, registration_request).
    """
    normalized_email = normalize_email(email)
    now = timezone.now()
    verified_request: RegistrationRequest | None = None
    error_message = ""

    with transaction.atomic():
        pending_request = (
            RegistrationRequest.objects.select_for_update()
            .filter(
                email__iexact=normalized_email,
                status=RegistrationRequest.Status.PENDING_EMAIL_VERIFICATION,
            )
            .first()
        )
        if pending_request is None:
            return False, "Invalid or expired verification code.", None

        otp_record = (
            EmailVerificationOTP.objects.select_for_update()
            .filter(
                registration_request=pending_request,
                is_invalidated=False,
                used_at__isnull=True,
            )
            .order_by("-created_at")
            .first()
        )
        if otp_record is None:
            return False, "Invalid or expired verification code.", None

        if otp_record.expires_at <= now:
            otp_record.is_invalidated = True
            otp_record.save(update_fields=["is_invalidated"])
            error_message = (
                "This verification code has expired. Please request a new code."
            )
        elif otp_record.attempt_count >= MAX_OTP_ATTEMPTS:
            otp_record.is_invalidated = True
            otp_record.save(update_fields=["is_invalidated"])
            error_message = (
                "Maximum verification attempts exceeded. Please request a new code."
            )
        elif not check_password(otp_code, otp_record.otp_hash):
            otp_record.attempt_count += 1
            fields_to_update = ["attempt_count"]
            if otp_record.attempt_count >= MAX_OTP_ATTEMPTS:
                otp_record.is_invalidated = True
                fields_to_update.append("is_invalidated")
                error_message = (
                    "Maximum verification attempts exceeded. Please request a new code."
                )
            else:
                remaining = MAX_OTP_ATTEMPTS - otp_record.attempt_count
                error_message = (
                    f"Incorrect verification code. {remaining} attempt(s) remaining."
                )
            otp_record.save(update_fields=fields_to_update)
        else:
            otp_record.used_at = now
            otp_record.is_invalidated = True
            otp_record.save(update_fields=["used_at", "is_invalidated"])

            pending_request.status = RegistrationRequest.Status.PENDING_APPROVAL
            pending_request.email_verified_at = now
            pending_request.save(update_fields=["status", "email_verified_at"])
            verified_request = pending_request

    if verified_request is None:
        return False, error_message, None

    send_admin_registration_notification(verified_request)
    return (
        True,
        "Your email has been verified. Your registration is awaiting administrator approval.",
        verified_request,
    )


def approve_registration_request(*, request_id, admin_user) -> RegistrationRequest:
    """Approve a PENDING_APPROVAL request, create & activate the User, and notify them."""
    now = timezone.now()

    with transaction.atomic():
        reg = (
            RegistrationRequest.objects.select_for_update()
            .filter(id=request_id)
            .first()
        )
        if reg is None:
            raise RegistrationActionError("Registration request not found.")
        if reg.status != RegistrationRequest.Status.PENDING_APPROVAL:
            raise RegistrationActionError(
                "Only requests pending approval can be approved."
            )
        if not reg.password_hash:
            raise RegistrationActionError(
                "This registration request is missing a password hash and cannot be approved."
            )
        if User.objects.filter(email__iexact=reg.email).exists():
            raise RegistrationActionError(
                "A user account with this email already exists."
            )

        user = User(
            email=normalize_email(reg.email),
            full_name=reg.full_name.strip(),
            password=reg.password_hash,
            is_active=True,
            is_staff=False,
            is_superuser=False,
        )
        user.save()

        reg.status = RegistrationRequest.Status.APPROVED
        reg.reviewed_at = now
        reg.reviewed_by = admin_user
        reg.created_user = user
        reg.password_hash = ""
        reg.save(
            update_fields=[
                "status",
                "reviewed_at",
                "reviewed_by",
                "created_user",
                "password_hash",
            ]
        )

    send_account_activated_email(email=reg.email, full_name=reg.full_name)
    return reg


def reject_registration_request(
    *, request_id, admin_user, rejection_reason: str = ""
) -> RegistrationRequest:
    """Reject a PENDING_APPROVAL request, clear stored password hash, and notify applicant."""
    now = timezone.now()
    cleaned_reason = (rejection_reason or "").strip() or None

    with transaction.atomic():
        reg = (
            RegistrationRequest.objects.select_for_update()
            .filter(id=request_id)
            .first()
        )
        if reg is None:
            raise RegistrationActionError("Registration request not found.")
        if reg.status != RegistrationRequest.Status.PENDING_APPROVAL:
            raise RegistrationActionError(
                "Only requests pending approval can be rejected."
            )

        reg.status = RegistrationRequest.Status.REJECTED
        reg.reviewed_at = now
        reg.reviewed_by = admin_user
        reg.rejection_reason = cleaned_reason
        reg.password_hash = ""
        reg.save(
            update_fields=[
                "status",
                "reviewed_at",
                "reviewed_by",
                "rejection_reason",
                "password_hash",
            ]
        )

    send_registration_rejected_email(
        email=reg.email,
        full_name=reg.full_name,
        rejection_reason=cleaned_reason,
    )
    return reg


def deactivate_user(*, user_id: int, acting_admin) -> User:
    """Soft-deactivate a user while protecting against self-lockout and losing the last superuser."""
    now = timezone.now()

    with transaction.atomic():
        target = User.objects.select_for_update().filter(id=user_id).first()
        if target is None:
            raise RegistrationActionError("User not found.")
        if target.id == acting_admin.id:
            raise RegistrationActionError("You cannot deactivate your own account.")
        if not target.is_active:
            raise RegistrationActionError("This account is already deactivated.")
        if target.is_superuser:
            active_superusers = User.objects.filter(
                is_superuser=True, is_active=True
            ).count()
            if active_superusers <= 1:
                raise RegistrationActionError(
                    "Cannot deactivate the last active superuser account."
                )

        target.is_active = False
        target.deactivated_at = now
        target.deactivated_by = acting_admin
        target.save(update_fields=["is_active", "deactivated_at", "deactivated_by"])
        return target


def reactivate_user(*, user_id: int) -> User:
    """Reactivate a previously deactivated regular user account."""
    with transaction.atomic():
        target = User.objects.select_for_update().filter(id=user_id).first()
        if target is None:
            raise RegistrationActionError("User not found.")
        if target.is_superuser:
            raise RegistrationActionError(
                "Superuser accounts cannot be reactivated through this endpoint."
            )
        if target.is_active:
            raise RegistrationActionError("This account is already active.")

        target.is_active = True
        target.deactivated_at = None
        target.deactivated_by = None
        target.save(update_fields=["is_active", "deactivated_at", "deactivated_by"])
        return target
