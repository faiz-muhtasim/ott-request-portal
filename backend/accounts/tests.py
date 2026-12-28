from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.db import IntegrityError, models
from django.test import TestCase
from django.utils import timezone

User = get_user_model()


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
            password="StrongPassword!123",
        )

        self.assertEqual(user.email, "alice@example.com")
        self.assertEqual(user.full_name, "Alice Example")
        self.assertNotEqual(user.password, "StrongPassword!123")
        self.assertTrue(user.check_password("StrongPassword!123"))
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
            User.objects.create_user(email="alice@example.com", full_name="   ", password="pw")

    def test_email_must_be_unique(self):
        User.objects.create_user(
            email="alice@example.com",
            full_name="Alice Example",
            password="StrongPassword!123",
        )
        with self.assertRaises(IntegrityError):
            User.objects.create_user(
                email="alice@example.com",
                full_name="Another Alice",
                password="StrongPassword!123",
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
