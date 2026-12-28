import re

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .models import RegistrationRequest

User = get_user_model()
OTP_REGEX = re.compile(r"^\d{6}$")


class RegistrationOTPRequestSerializer(serializers.Serializer):
    full_name = serializers.CharField(
        max_length=255,
        trim_whitespace=True,
        error_messages={"blank": "Please enter your full name."},
    )
    email = serializers.EmailField(
        max_length=254,
        error_messages={
            "blank": "Please enter your email address.",
            "invalid": "Please enter a valid email address.",
        },
    )
    password = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
        style={"input_type": "password"},
    )
    password_confirm = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
        style={"input_type": "password"},
    )
    is_resend = serializers.BooleanField(required=False, default=False)

    def validate_email(self, value: str) -> str:
        return value.strip().lower()

    def validate(self, attrs):
        is_resend = attrs.get("is_resend", False)
        password = attrs.get("password") or ""
        password_confirm = attrs.get("password_confirm") or ""

        if not is_resend:
            if not password:
                raise serializers.ValidationError(
                    {"password": ["Please choose a password."]}
                )
            if not password_confirm:
                raise serializers.ValidationError(
                    {"password_confirm": ["Please confirm your password."]}
                )
            if password != password_confirm:
                raise serializers.ValidationError(
                    {"password_confirm": ["Passwords do not match."]}
                )
            temp_user = User(
                email=attrs["email"],
                full_name=attrs["full_name"],
            )
            try:
                validate_password(password, user=temp_user)
            except DjangoValidationError as exc:
                raise serializers.ValidationError(
                    {"password": list(exc.messages)}
                ) from exc

        return attrs


class RegistrationOTPVerifySerializer(serializers.Serializer):
    email = serializers.EmailField(
        max_length=254,
        error_messages={
            "blank": "Please enter your email address.",
            "invalid": "Please enter a valid email address.",
        },
    )
    otp = serializers.CharField(
        max_length=6,
        min_length=6,
        trim_whitespace=True,
        error_messages={
            "blank": "Please enter the 6-digit verification code.",
            "min_length": "The verification code must be 6 digits.",
            "max_length": "The verification code must be 6 digits.",
        },
    )

    def validate_email(self, value: str) -> str:
        return value.strip().lower()

    def validate_otp(self, value: str) -> str:
        if not OTP_REGEX.match(value):
            raise serializers.ValidationError("The verification code must be 6 digits.")
        return value


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField(
        max_length=254,
        error_messages={
            "blank": "Please enter your email address.",
            "invalid": "Please enter a valid email address.",
        },
    )
    password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
        error_messages={"blank": "Please enter your password."},
    )

    def validate_email(self, value: str) -> str:
        return value.strip().lower()


class RejectRegistrationSerializer(serializers.Serializer):
    rejection_reason = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=1000,
        trim_whitespace=True,
        default="",
    )


class CurrentUserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = (
            "id",
            "email",
            "full_name",
            "is_active",
            "is_staff",
            "is_superuser",
            "date_joined",
            "last_login",
        )
        read_only_fields = fields


class AdminUserListSerializer(serializers.ModelSerializer):
    deactivated_by_email = serializers.EmailField(
        source="deactivated_by.email",
        read_only=True,
        default=None,
    )

    class Meta:
        model = User
        fields = (
            "id",
            "email",
            "full_name",
            "is_active",
            "is_staff",
            "is_superuser",
            "date_joined",
            "last_login",
            "deactivated_at",
            "deactivated_by_email",
        )
        read_only_fields = fields


class PendingRegistrationSerializer(serializers.ModelSerializer):
    class Meta:
        model = RegistrationRequest
        fields = (
            "id",
            "full_name",
            "email",
            "status",
            "submitted_at",
            "email_verified_at",
        )
        read_only_fields = fields


class ApprovedRegistrationSerializer(serializers.ModelSerializer):
    reviewed_by_email = serializers.EmailField(
        source="reviewed_by.email",
        read_only=True,
        default=None,
    )
    user_id = serializers.IntegerField(
        source="created_user.id",
        read_only=True,
        default=None,
    )
    user_is_active = serializers.BooleanField(
        source="created_user.is_active",
        read_only=True,
        default=None,
    )

    class Meta:
        model = RegistrationRequest
        fields = (
            "id",
            "full_name",
            "email",
            "status",
            "submitted_at",
            "email_verified_at",
            "reviewed_at",
            "reviewed_by_email",
            "user_id",
            "user_is_active",
        )
        read_only_fields = fields
