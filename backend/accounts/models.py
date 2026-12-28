import uuid

from django.conf import settings
from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Lower


class UserManager(BaseUserManager):
    """Custom manager for the email-based User model."""

    use_in_migrations = True

    def _create_user(self, email, full_name, password, **extra_fields):
        if not email or not email.strip():
            raise ValueError("An email address is required.")
        if not full_name or not full_name.strip():
            raise ValueError("A full name is required.")

        # normalize_email() lowercases the domain; .lower() keeps the whole
        # address consistent so case differences do not create duplicate accounts.
        email = self.normalize_email(email.strip()).lower()
        full_name = full_name.strip()

        user = self.model(email=email, full_name=full_name, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, full_name, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        extra_fields.setdefault("is_active", True)
        return self._create_user(email, full_name, password, **extra_fields)

    def create_superuser(self, email, full_name, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")

        return self._create_user(email, full_name, password, **extra_fields)


class User(AbstractUser):
    """Custom user model using email as the unique login identifier."""

    # Remove unused fields inherited from AbstractUser.
    username = None
    first_name = None
    last_name = None

    email = models.EmailField("email address", unique=True)
    full_name = models.CharField("full name", max_length=255)

    # Soft-deactivation audit fields.
    deactivated_at = models.DateTimeField(null=True, blank=True)
    deactivated_by = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="deactivated_users",
    )

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    objects = UserManager()

    class Meta:
        verbose_name = "user"
        verbose_name_plural = "users"

    def __str__(self):
        return self.email


class RegistrationRequest(models.Model):
    """Tracks an access request before a real User account is created."""

    class Status(models.TextChoices):
        PENDING_EMAIL_VERIFICATION = (
            "PENDING_EMAIL_VERIFICATION",
            "Pending email verification",
        )
        PENDING_APPROVAL = "PENDING_APPROVAL", "Pending approval"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    full_name = models.CharField(max_length=255)
    email = models.EmailField(max_length=254)
    # Stores a salted Django password hash until the request is approved or rejected,
    # then cleared so redundant password hashes are not retained.
    password_hash = models.CharField(max_length=128, blank=True, default="")
    status = models.CharField(
        max_length=32,
        choices=Status.choices,
        default=Status.PENDING_EMAIL_VERIFICATION,
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reviewed_registration_requests",
    )
    created_user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="registration_request",
    )
    rejection_reason = models.TextField(null=True, blank=True)

    class Meta:
        ordering = ["-submitted_at"]
        constraints = [
            models.UniqueConstraint(
                Lower("email"),
                condition=models.Q(
                    status__in=[
                        "PENDING_EMAIL_VERIFICATION",
                        "PENDING_APPROVAL",
                    ]
                ),
                name="unique_pending_registration_email",
            ),
        ]

    def __str__(self):
        return f"{self.email} ({self.status})"


class EmailVerificationOTP(models.Model):
    """Stores a hashed, expiring, single-use 6-digit OTP for a registration request."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    registration_request = models.ForeignKey(
        RegistrationRequest,
        on_delete=models.CASCADE,
        related_name="otps",
    )
    otp_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempt_count = models.PositiveSmallIntegerField(default=0)
    is_invalidated = models.BooleanField(default=False)
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["registration_request", "is_invalidated", "used_at"],
                name="otp_active_lookup_idx",
            ),
        ]

    def __str__(self):
        return f"OTP for {self.registration_request.email} ({self.created_at:%Y-%m-%d %H:%M})"
