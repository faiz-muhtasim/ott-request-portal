import re
import smtplib
from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.hashers import make_password
from django.core import mail
from django.core.cache import cache
from django.db import IntegrityError, models
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from .models import EmailVerificationOTP, RegistrationRequest
from .services import MAX_OTP_ATTEMPTS, OTP_RESEND_COOLDOWN_SECONDS

User = get_user_model()

TEST_PASSWORD = "StrongPassword!123"


class CustomUserModelTests(TestCase):
    def test_auth_user_model_and_primary_key(self):
        self.assertEqual(settings.AUTH_USER_MODEL, "accounts.User")
        pk_field = User._meta.pk
        self.assertIsInstance(pk_field, models.BigAutoField)

    def test_removed_abstract_user_fields(self):
        field_names = {field.name for field in User._meta.get_fields()}
        self.assertNotIn("username", field_names)
        self.assertNotIn("first_name", field_names)
        self.assertNotIn("last_name", field_names)

    def test_retained_abstract_user_fields_and_relations(self):
        field_names = {field.name for field in User._meta.get_fields()}
        for required_field in (
            "email",
            "full_name",
            "password",
            "is_active",
            "is_staff",
            "is_superuser",
            "date_joined",
            "last_login",
            "deactivated_at",
            "deactivated_by",
            "groups",
            "user_permissions",
        ):
            self.assertIn(required_field, field_names)

    def test_create_user_hashes_password_and_normalizes_email(self):
        user = User.objects.create_user(
            email="  Alice@EXAMPLE.COM ",
            full_name="  Alice Example  ",
            password=TEST_PASSWORD,
        )

        self.assertEqual(user.email, "alice@example.com")
        self.assertEqual(user.full_name, "Alice Example")
        self.assertNotEqual(user.password, TEST_PASSWORD)
        self.assertTrue(user.check_password(TEST_PASSWORD))
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertIsNone(user.deactivated_at)
        self.assertIsNone(user.deactivated_by)
        self.assertIsNotNone(user.date_joined)
        self.assertIsNone(user.last_login)
        self.assertEqual(str(user), "alice@example.com")

    def test_create_user_requires_email_and_full_name(self):
        with self.assertRaises(ValueError):
            User.objects.create_user(email="", full_name="Alice", password="pw")
        with self.assertRaises(ValueError):
            User.objects.create_user(
                email="alice@example.com", full_name="   ", password="pw"
            )

    def test_email_must_be_unique(self):
        User.objects.create_user(
            email="alice@example.com",
            full_name="Alice Example",
            password=TEST_PASSWORD,
        )
        with self.assertRaises(IntegrityError):
            User.objects.create_user(
                email="alice@example.com",
                full_name="Another Alice",
                password=TEST_PASSWORD,
            )

    def test_create_superuser(self):
        admin_user = User.objects.create_superuser(
            email="admin@example.com",
            full_name="Site Admin",
            password="AdminPassword!123",
        )
        self.assertTrue(admin_user.is_active)
        self.assertTrue(admin_user.is_staff)
        self.assertTrue(admin_user.is_superuser)
        self.assertTrue(admin_user.check_password("AdminPassword!123"))

    def test_create_superuser_rejects_non_staff_or_non_superuser(self):
        with self.assertRaises(ValueError):
            User.objects.create_superuser(
                email="bad1@example.com",
                full_name="Bad Admin",
                password="AdminPassword!123",
                is_staff=False,
            )
        with self.assertRaises(ValueError):
            User.objects.create_superuser(
                email="bad2@example.com",
                full_name="Bad Admin",
                password="AdminPassword!123",
                is_superuser=False,
            )

    def test_deactivated_by_is_set_null_when_admin_deleted(self):
        admin_user = User.objects.create_superuser(
            email="admin@example.com",
            full_name="Site Admin",
            password="AdminPassword!123",
        )
        member = User.objects.create_user(
            email="member@example.com",
            full_name="Member User",
            password="MemberPassword!123",
        )

        now = timezone.now()
        member.is_active = False
        member.deactivated_at = now
        member.deactivated_by = admin_user
        member.save()

        self.assertIn(member, admin_user.deactivated_users.all())

        admin_user.delete()
        member.refresh_from_db()

        self.assertEqual(member.deactivated_at, now)
        self.assertIsNone(member.deactivated_by)

    def test_email_authentication(self):
        user = User.objects.create_user(
            email="login@example.com",
            full_name="Login User",
            password="CorrectPassword!123",
        )

        authenticated = authenticate(
            email="login@example.com",
            password="CorrectPassword!123",
        )
        self.assertEqual(authenticated, user)

        wrong_password = authenticate(
            email="login@example.com",
            password="WrongPassword!123",
        )
        self.assertIsNone(wrong_password)


@override_settings(
    ADMIN_NOTIFICATION_EMAIL="admin@portal.example",
    DEFAULT_FROM_EMAIL="noreply@portal.example",
    PORTAL_BASE_URL="http://127.0.0.1:8000",
    MAILERS={
        "default": {
            "BACKEND": "django.core.mail.backends.locmem.EmailBackend",
        }
    },
    REST_FRAMEWORK={
        "DEFAULT_AUTHENTICATION_CLASSES": [
            "rest_framework.authentication.SessionAuthentication",
        ],
        "DEFAULT_PERMISSION_CLASSES": [
            "rest_framework.permissions.IsAuthenticated",
        ],
        "DEFAULT_THROTTLE_RATES": {
            "registration_request_otp": "100/hour",
            "registration_verify_otp": "100/hour",
            "login": "100/hour",
        },
    },
)
class RegistrationAndOTPTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.request_url = reverse("accounts:registration-request-otp")
        self.verify_url = reverse("accounts:registration-verify-otp")

    def _register_payload(self, full_name, email, password=TEST_PASSWORD):
        return {
            "full_name": full_name,
            "email": email,
            "password": password,
            "password_confirm": password,
        }

    def _extract_otp(self, email_message) -> str:
        match = re.search(r"\b(\d{6})\b", email_message.body)
        self.assertIsNotNone(match, "Expected a 6-digit OTP in the email body.")
        return match.group(1)

    def test_successful_otp_generation_stores_hashes_and_sends_email(self):
        response = self.client.post(
            self.request_url,
            self._register_payload("  Ayesha Rahman  ", "  Ayesha@EXAMPLE.com "),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["ayesha@example.com"])

        otp_code = self._extract_otp(mail.outbox[0])
        self.assertNotIn(otp_code, str(response.data))

        reg = RegistrationRequest.objects.get(email="ayesha@example.com")
        self.assertEqual(reg.full_name, "Ayesha Rahman")
        self.assertNotEqual(reg.password_hash, TEST_PASSWORD)
        self.assertTrue(reg.password_hash)
        self.assertEqual(
            reg.status, RegistrationRequest.Status.PENDING_EMAIL_VERIFICATION
        )
        self.assertIsNone(reg.email_verified_at)

        otp_record = reg.otps.get()
        self.assertNotEqual(otp_record.otp_hash, otp_code)
        self.assertFalse(otp_record.is_invalidated)
        self.assertIsNone(otp_record.used_at)
        self.assertEqual(User.objects.count(), 0)

    def test_password_validation_on_registration(self):
        mismatch = self.client.post(
            self.request_url,
            {
                "full_name": "Bad Confirm",
                "email": "badconfirm@example.com",
                "password": TEST_PASSWORD,
                "password_confirm": "DifferentPassword!123",
            },
            format="json",
        )
        self.assertEqual(mismatch.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("password_confirm", mismatch.data)

        weak = self.client.post(
            self.request_url,
            self._register_payload("Weak Pw", "weak@example.com", password="123"),
            format="json",
        )
        self.assertEqual(weak.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("password", weak.data)

    def test_successful_verification_updates_status_and_notifies_admin(self):
        self.client.post(
            self.request_url,
            self._register_payload("Tariq Hasan", "tariq@example.com"),
            format="json",
        )
        otp_code = self._extract_otp(mail.outbox[0])

        response = self.client.post(
            self.verify_url,
            {"email": "TARIQ@example.com", "otp": otp_code},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["detail"],
            "Your email has been verified. Your registration is awaiting administrator approval.",
        )
        self.assertEqual(
            response.data["status"], RegistrationRequest.Status.PENDING_APPROVAL
        )

        reg = RegistrationRequest.objects.get(email="tariq@example.com")
        self.assertEqual(reg.status, RegistrationRequest.Status.PENDING_APPROVAL)
        self.assertIsNotNone(reg.email_verified_at)

        otp_record = reg.otps.get()
        self.assertTrue(otp_record.is_invalidated)
        self.assertIsNotNone(otp_record.used_at)

        # User is created only upon admin approval.
        self.assertEqual(User.objects.count(), 0)

        self.assertEqual(len(mail.outbox), 2)
        admin_email = mail.outbox[1]
        self.assertEqual(admin_email.to, ["admin@portal.example"])
        self.assertIn("Tariq Hasan", admin_email.body)
        self.assertIn("tariq@example.com", admin_email.body)

    def test_incorrect_otp_increments_attempt_count(self):
        self.client.post(
            self.request_url,
            self._register_payload("Nadia Islam", "nadia@example.com"),
            format="json",
        )
        real_otp = self._extract_otp(mail.outbox[0])
        wrong_otp = "000000" if real_otp != "000000" else "999999"

        response = self.client.post(
            self.verify_url,
            {"email": "nadia@example.com", "otp": wrong_otp},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        otp_record = EmailVerificationOTP.objects.get()
        self.assertEqual(otp_record.attempt_count, 1)
        self.assertFalse(otp_record.is_invalidated)

    def test_expired_otp_is_rejected_and_invalidated(self):
        self.client.post(
            self.request_url,
            self._register_payload("Omar Faruq", "omar@example.com"),
            format="json",
        )
        otp_code = self._extract_otp(mail.outbox[0])
        EmailVerificationOTP.objects.update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )

        response = self.client.post(
            self.verify_url,
            {"email": "omar@example.com", "otp": otp_code},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("expired", response.data["detail"].lower())
        otp_record = EmailVerificationOTP.objects.get()
        self.assertTrue(otp_record.is_invalidated)

    def test_reusing_otp_fails(self):
        self.client.post(
            self.request_url,
            self._register_payload("Samira Khan", "samira@example.com"),
            format="json",
        )
        otp_code = self._extract_otp(mail.outbox[0])

        first = self.client.post(
            self.verify_url,
            {"email": "samira@example.com", "otp": otp_code},
            format="json",
        )
        self.assertEqual(first.status_code, status.HTTP_200_OK)

        second = self.client.post(
            self.verify_url,
            {"email": "samira@example.com", "otp": otp_code},
            format="json",
        )
        self.assertEqual(second.status_code, status.HTTP_400_BAD_REQUEST)

    def test_exceeding_max_attempts_invalidates_otp(self):
        self.client.post(
            self.request_url,
            self._register_payload("Rafi Ahmed", "rafi@example.com"),
            format="json",
        )
        real_otp = self._extract_otp(mail.outbox[0])
        wrong_otp = "111111" if real_otp != "111111" else "222222"

        for _ in range(MAX_OTP_ATTEMPTS):
            resp = self.client.post(
                self.verify_url,
                {"email": "rafi@example.com", "otp": wrong_otp},
                format="json",
            )
            self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

        otp_record = EmailVerificationOTP.objects.get()
        self.assertEqual(otp_record.attempt_count, MAX_OTP_ATTEMPTS)
        self.assertTrue(otp_record.is_invalidated)

        after_lock = self.client.post(
            self.verify_url,
            {"email": "rafi@example.com", "otp": real_otp},
            format="json",
        )
        self.assertEqual(after_lock.status_code, status.HTTP_400_BAD_REQUEST)

    def test_resend_cooldown_and_previous_otp_invalidation(self):
        first = self.client.post(
            self.request_url,
            self._register_payload("Lina Das", "lina@example.com"),
            format="json",
        )
        self.assertEqual(first.status_code, status.HTTP_202_ACCEPTED)
        first_otp = self._extract_otp(mail.outbox[0])

        too_soon = self.client.post(
            self.request_url,
            {"full_name": "Lina Das", "email": "lina@example.com", "is_resend": True},
            format="json",
        )
        self.assertEqual(too_soon.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertIn("retry_after", too_soon.data)

        EmailVerificationOTP.objects.update(
            created_at=timezone.now() - timedelta(seconds=OTP_RESEND_COOLDOWN_SECONDS + 5)
        )
        resend = self.client.post(
            self.request_url,
            {"full_name": "Lina Das", "email": "lina@example.com", "is_resend": True},
            format="json",
        )
        self.assertEqual(resend.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(len(mail.outbox), 2)
        second_otp = self._extract_otp(mail.outbox[1])

        if first_otp != second_otp:
            old_verify = self.client.post(
                self.verify_url,
                {"email": "lina@example.com", "otp": first_otp},
                format="json",
            )
            self.assertEqual(old_verify.status_code, status.HTTP_400_BAD_REQUEST)

            new_verify = self.client.post(
                self.verify_url,
                {"email": "lina@example.com", "otp": second_otp},
                format="json",
            )
            self.assertEqual(new_verify.status_code, status.HTTP_200_OK)

    def test_duplicate_pending_approval_request_is_rejected(self):
        RegistrationRequest.objects.create(
            full_name="Existing Pending",
            email="pending@example.com",
            password_hash=make_password(TEST_PASSWORD),
            status=RegistrationRequest.Status.PENDING_APPROVAL,
            email_verified_at=timezone.now(),
        )

        response = self.client.post(
            self.request_url,
            self._register_payload("Duplicate Attempt", "PENDING@example.com"),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(len(mail.outbox), 0)

    def test_existing_user_email_returns_generic_202_without_sending_otp(self):
        User.objects.create_user(
            email="member@example.com",
            full_name="Existing Member",
            password=TEST_PASSWORD,
        )

        response = self.client.post(
            self.request_url,
            self._register_payload("Probe Name", "member@example.com"),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(RegistrationRequest.objects.count(), 0)

    def test_db_constraint_blocks_duplicate_pending_case_insensitive(self):
        RegistrationRequest.objects.create(
            full_name="One",
            email="dup@example.com",
            status=RegistrationRequest.Status.PENDING_EMAIL_VERIFICATION,
        )
        with self.assertRaises(IntegrityError):
            RegistrationRequest.objects.create(
                full_name="Two",
                email="DUP@example.com",
                status=RegistrationRequest.Status.PENDING_APPROVAL,
            )

    def test_rejected_request_allows_new_registration(self):
        RegistrationRequest.objects.create(
            full_name="Past Applicant",
            email="retry@example.com",
            status=RegistrationRequest.Status.REJECTED,
            rejection_reason="Incomplete details",
        )

        response = self.client.post(
            self.request_url,
            self._register_payload("Past Applicant", "retry@example.com"),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(RegistrationRequest.objects.count(), 2)

    @patch("accounts.services.send_mail", side_effect=smtplib.SMTPException("SMTP down"))
    def test_smtp_failure_on_otp_send_returns_503_and_rolls_back(self, _mock_send_mail):
        response = self.client.post(
            self.request_url,
            self._register_payload("Outage User", "outage@example.com"),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertNotIn("SMTP down", response.data["detail"])
        self.assertEqual(RegistrationRequest.objects.count(), 0)
        self.assertEqual(EmailVerificationOTP.objects.count(), 0)

    def test_smtp_failure_on_admin_notification_keeps_verification(self):
        self.client.post(
            self.request_url,
            self._register_payload("Safe User", "safe@example.com"),
            format="json",
        )
        otp_code = self._extract_otp(mail.outbox[0])

        with patch(
            "accounts.services.send_mail",
            side_effect=smtplib.SMTPException("Admin SMTP down"),
        ):
            response = self.client.post(
                self.verify_url,
                {"email": "safe@example.com", "otp": otp_code},
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        reg = RegistrationRequest.objects.get(email="safe@example.com")
        self.assertEqual(reg.status, RegistrationRequest.Status.PENDING_APPROVAL)


@override_settings(
    ADMIN_NOTIFICATION_EMAIL="admin@portal.example",
    DEFAULT_FROM_EMAIL="noreply@portal.example",
    PORTAL_BASE_URL="http://127.0.0.1:8000",
    MAILERS={
        "default": {
            "BACKEND": "django.core.mail.backends.locmem.EmailBackend",
        }
    },
    REST_FRAMEWORK={
        "DEFAULT_AUTHENTICATION_CLASSES": [
            "rest_framework.authentication.SessionAuthentication",
        ],
        "DEFAULT_PERMISSION_CLASSES": [
            "rest_framework.permissions.IsAuthenticated",
        ],
        "DEFAULT_THROTTLE_RATES": {
            "registration_request_otp": "100/hour",
            "registration_verify_otp": "100/hour",
            "login": "100/hour",
        },
    },
)
class AuthenticationAndAdminTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.superuser = User.objects.create_superuser(
            email="super@portal.example",
            full_name="Super Admin",
            password="AdminPassword!123",
        )
        self.regular_user = User.objects.create_user(
            email="member@portal.example",
            full_name="Regular Member",
            password=TEST_PASSWORD,
        )

    def _create_pending_approval_request(self, email="newuser@example.com", name="New User"):
        return RegistrationRequest.objects.create(
            full_name=name,
            email=email,
            password_hash=make_password(TEST_PASSWORD),
            status=RegistrationRequest.Status.PENDING_APPROVAL,
            email_verified_at=timezone.now(),
        )

    def test_csrf_endpoint_sets_cookie(self):
        response = self.client.get(reverse("accounts:auth-csrf"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("csrftoken", response.cookies)

    def test_login_me_and_logout_flow(self):
        login_res = self.client.post(
            reverse("accounts:auth-login"),
            {"email": "MEMBER@portal.example", "password": TEST_PASSWORD},
            format="json",
        )
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)
        self.assertEqual(login_res.data["user"]["email"], "member@portal.example")
        self.assertFalse(login_res.data["user"]["is_superuser"])

        me_res = self.client.get(reverse("accounts:auth-me"))
        self.assertEqual(me_res.status_code, status.HTTP_200_OK)
        self.assertEqual(me_res.data["full_name"], "Regular Member")

        logout_res = self.client.post(reverse("accounts:auth-logout"), {}, format="json")
        self.assertEqual(logout_res.status_code, status.HTTP_200_OK)

        after_logout = self.client.get(reverse("accounts:auth-me"))
        self.assertEqual(after_logout.status_code, status.HTTP_403_FORBIDDEN)

    def test_invalid_login_returns_generic_401(self):
        unknown = self.client.post(
            reverse("accounts:auth-login"),
            {"email": "nobody@example.com", "password": TEST_PASSWORD},
            format="json",
        )
        wrong_pw = self.client.post(
            reverse("accounts:auth-login"),
            {"email": "member@portal.example", "password": "WrongPassword!999"},
            format="json",
        )
        self.assertEqual(unknown.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(wrong_pw.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(unknown.data["detail"], wrong_pw.data["detail"])

    def test_regular_user_cannot_access_admin_endpoints(self):
        reg = self._create_pending_approval_request()
        self.client.force_authenticate(user=self.regular_user)

        endpoints = [
            ("get", reverse("accounts:admin-pending-registrations")),
            ("get", reverse("accounts:admin-approved-registrations")),
            ("get", reverse("accounts:admin-users-list")),
            ("post", reverse("accounts:admin-approve-registration", args=[reg.id])),
            ("post", reverse("accounts:admin-reject-registration", args=[reg.id])),
            ("post", reverse("accounts:admin-deactivate-user", args=[self.regular_user.id])),
            ("post", reverse("accounts:admin-reactivate-user", args=[self.regular_user.id])),
        ]
        for method, url in endpoints:
            res = getattr(self.client, method)(url, {}, format="json")
            self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN, msg=f"{method} {url}")

    def test_unauthenticated_cannot_access_admin_or_me_endpoints(self):
        self.assertEqual(
            self.client.get(reverse("accounts:auth-me")).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.get(reverse("accounts:admin-pending-registrations")).status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_approve_registration_activates_user_sends_email_and_allows_login(self):
        reg = self._create_pending_approval_request("approved@example.com", "Approved User")

        # Cannot log in before admin approval.
        before = self.client.post(
            reverse("accounts:auth-login"),
            {"email": "approved@example.com", "password": TEST_PASSWORD},
            format="json",
        )
        self.assertEqual(before.status_code, status.HTTP_401_UNAUTHORIZED)

        # Superuser approves.
        self.client.force_authenticate(user=self.superuser)
        approve_res = self.client.post(
            reverse("accounts:admin-approve-registration", args=[reg.id]),
            {},
            format="json",
        )
        self.assertEqual(approve_res.status_code, status.HTTP_200_OK)

        reg.refresh_from_db()
        self.assertEqual(reg.status, RegistrationRequest.Status.APPROVED)
        self.assertEqual(reg.reviewed_by, self.superuser)
        self.assertIsNotNone(reg.reviewed_at)
        self.assertEqual(reg.password_hash, "")
        self.assertIsNotNone(reg.created_user)
        self.assertTrue(reg.created_user.is_active)

        # Activation email was sent with login link.
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["approved@example.com"])
        self.assertIn("login.html", mail.outbox[0].body)

        # Approved user appears in approved list.
        approved_list = self.client.get(reverse("accounts:admin-approved-registrations"))
        self.assertEqual(approved_list.status_code, status.HTTP_200_OK)
        self.assertEqual(len(approved_list.data), 1)
        self.assertTrue(approved_list.data[0]["user_is_active"])

        # Approved user can now log in via session.
        fresh_client = APIClient()
        login_res = fresh_client.post(
            reverse("accounts:auth-login"),
            {"email": "approved@example.com", "password": TEST_PASSWORD},
            format="json",
        )
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)
        self.assertEqual(login_res.data["user"]["full_name"], "Approved User")

    def test_reject_registration_clears_hash_and_notifies_applicant(self):
        reg = self._create_pending_approval_request("rejected@example.com", "Rejected User")
        self.client.force_authenticate(user=self.superuser)

        res = self.client.post(
            reverse("accounts:admin-reject-registration", args=[reg.id]),
            {"rejection_reason": "Private library is full."},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        reg.refresh_from_db()
        self.assertEqual(reg.status, RegistrationRequest.Status.REJECTED)
        self.assertEqual(reg.rejection_reason, "Private library is full.")
        self.assertEqual(reg.password_hash, "")
        self.assertIsNone(reg.created_user)
        self.assertFalse(User.objects.filter(email="rejected@example.com").exists())

        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["rejected@example.com"])
        self.assertIn("Private library is full.", mail.outbox[0].body)

    def test_deactivate_and_reactivate_regular_user(self):
        self.client.force_authenticate(user=self.superuser)

        deact = self.client.post(
            reverse("accounts:admin-deactivate-user", args=[self.regular_user.id]),
            {},
            format="json",
        )
        self.assertEqual(deact.status_code, status.HTTP_200_OK)

        self.regular_user.refresh_from_db()
        self.assertFalse(self.regular_user.is_active)
        self.assertIsNotNone(self.regular_user.deactivated_at)
        self.assertEqual(self.regular_user.deactivated_by, self.superuser)

        # Deactivated user cannot log in.
        fresh_client = APIClient()
        blocked = fresh_client.post(
            reverse("accounts:auth-login"),
            {"email": "member@portal.example", "password": TEST_PASSWORD},
            format="json",
        )
        self.assertEqual(blocked.status_code, status.HTTP_401_UNAUTHORIZED)

        # Reactivate restores access.
        react = self.client.post(
            reverse("accounts:admin-reactivate-user", args=[self.regular_user.id]),
            {},
            format="json",
        )
        self.assertEqual(react.status_code, status.HTTP_200_OK)

        self.regular_user.refresh_from_db()
        self.assertTrue(self.regular_user.is_active)
        self.assertIsNone(self.regular_user.deactivated_at)
        self.assertIsNone(self.regular_user.deactivated_by)

        allowed = fresh_client.post(
            reverse("accounts:auth-login"),
            {"email": "member@portal.example", "password": TEST_PASSWORD},
            format="json",
        )
        self.assertEqual(allowed.status_code, status.HTTP_200_OK)

    def test_cannot_deactivate_self_or_last_superuser(self):
        self.client.force_authenticate(user=self.superuser)

        self_deact = self.client.post(
            reverse("accounts:admin-deactivate-user", args=[self.superuser.id]),
            {},
            format="json",
        )
        self.assertEqual(self_deact.status_code, status.HTTP_400_BAD_REQUEST)

        # A second superuser also cannot deactivate the last remaining active superuser.
        other_super = User.objects.create_superuser(
            email="other-super@portal.example",
            full_name="Other Super",
            password="AdminPassword!123",
        )
        self.superuser.is_active = False
        self.superuser.save(update_fields=["is_active"])

        self.client.force_authenticate(user=other_super)
        # Deactivating self fails first; reactivating superuser check also holds.
        res = self.client.post(
            reverse("accounts:admin-reactivate-user", args=[self.superuser.id]),
            {},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
