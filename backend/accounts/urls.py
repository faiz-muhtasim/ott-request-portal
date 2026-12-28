from django.urls import path

from .views import (
    AdminApprovedRegistrationsView,
    AdminApproveRegistrationView,
    AdminDeactivateUserView,
    AdminPendingRegistrationsView,
    AdminReactivateUserView,
    AdminRejectRegistrationView,
    AdminUsersListView,
    CSRFCookieView,
    CurrentUserView,
    LoginView,
    LogoutView,
    RequestRegistrationOTPView,
    VerifyRegistrationOTPView,
)

app_name = "accounts"

urlpatterns = [
    # Registration & email verification
    path(
        "registration/request-otp/",
        RequestRegistrationOTPView.as_view(),
        name="registration-request-otp",
    ),
    path(
        "registration/verify-otp/",
        VerifyRegistrationOTPView.as_view(),
        name="registration-verify-otp",
    ),
    # Session authentication
    path("auth/csrf/", CSRFCookieView.as_view(), name="auth-csrf"),
    path("auth/login/", LoginView.as_view(), name="auth-login"),
    path("auth/logout/", LogoutView.as_view(), name="auth-logout"),
    path("auth/me/", CurrentUserView.as_view(), name="auth-me"),
    # Superuser admin management
    path(
        "admin/registrations/pending/",
        AdminPendingRegistrationsView.as_view(),
        name="admin-pending-registrations",
    ),
    path(
        "admin/registrations/approved/",
        AdminApprovedRegistrationsView.as_view(),
        name="admin-approved-registrations",
    ),
    path(
        "admin/registrations/<uuid:pk>/approve/",
        AdminApproveRegistrationView.as_view(),
        name="admin-approve-registration",
    ),
    path(
        "admin/registrations/<uuid:pk>/reject/",
        AdminRejectRegistrationView.as_view(),
        name="admin-reject-registration",
    ),
    path(
        "admin/users/",
        AdminUsersListView.as_view(),
        name="admin-users-list",
    ),
    path(
        "admin/users/<int:pk>/deactivate/",
        AdminDeactivateUserView.as_view(),
        name="admin-deactivate-user",
    ),
    path(
        "admin/users/<int:pk>/reactivate/",
        AdminReactivateUserView.as_view(),
        name="admin-reactivate-user",
    ),
]
