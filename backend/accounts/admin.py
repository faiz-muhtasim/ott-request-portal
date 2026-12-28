from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import EmailVerificationOTP, RegistrationRequest, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    """Admin configuration adapted for the email-based User model."""

    ordering = ("email",)
    list_display = ("email", "full_name", "is_staff", "is_active", "deactivated_at")
    search_fields = ("email", "full_name")

    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Personal info", {"fields": ("full_name",)}),
        (
            "Permissions",
            {
                "fields": (
                    "is_active",
                    "is_staff",
                    "is_superuser",
                    "groups",
                    "user_permissions",
                ),
            },
        ),
        (
            "Important dates",
            {"fields": ("last_login", "date_joined", "deactivated_at", "deactivated_by")},
        ),
    )

    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "full_name", "password1", "password2"),
            },
        ),
    )


@admin.register(RegistrationRequest)
class RegistrationRequestAdmin(admin.ModelAdmin):
    list_display = ("email", "full_name", "status", "submitted_at", "email_verified_at", "reviewed_at")
    list_filter = ("status",)
    search_fields = ("email", "full_name")
    readonly_fields = ("id", "submitted_at", "email_verified_at", "reviewed_at", "created_user")
    exclude = ("password_hash",)


@admin.register(EmailVerificationOTP)
class EmailVerificationOTPAdmin(admin.ModelAdmin):
    # Never expose otp_hash in the list display.
    list_display = (
        "registration_request",
        "created_at",
        "expires_at",
        "attempt_count",
        "is_invalidated",
        "used_at",
    )
    list_filter = ("is_invalidated",)
    readonly_fields = ("id", "otp_hash", "created_at", "expires_at", "used_at")
