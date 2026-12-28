from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractUser
from django.db import models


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
