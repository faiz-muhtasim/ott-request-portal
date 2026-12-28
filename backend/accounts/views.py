from django.contrib.auth import authenticate, get_user_model, login, logout
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import RegistrationRequest
from .permissions import IsSuperuser
from .serializers import (
    AdminUserListSerializer,
    ApprovedRegistrationSerializer,
    CurrentUserSerializer,
    LoginSerializer,
    PendingRegistrationSerializer,
    RegistrationOTPRequestSerializer,
    RegistrationOTPVerifySerializer,
    RejectRegistrationSerializer,
)
from .services import (
    DuplicatePendingRegistrationError,
    EmailDeliveryError,
    OTPCooldownError,
    RegistrationActionError,
    approve_registration_request,
    deactivate_user,
    reactivate_user,
    reject_registration_request,
    request_registration_otp,
    verify_registration_otp,
)
from .throttles import (
    LoginThrottle,
    RegistrationOTPRequestThrottle,
    RegistrationOTPVerifyThrottle,
)

User = get_user_model()


class RequestRegistrationOTPView(APIView):
    """Stage 1: submit details & password to receive a 6-digit verification OTP."""

    permission_classes = [permissions.AllowAny]
    throttle_classes = [RegistrationOTPRequestThrottle]

    def post(self, request):
        serializer = RegistrationOTPRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            request_registration_otp(
                full_name=serializer.validated_data["full_name"],
                email=serializer.validated_data["email"],
                password=serializer.validated_data.get("password") or "",
                is_resend=serializer.validated_data.get("is_resend", False),
            )
        except DuplicatePendingRegistrationError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_409_CONFLICT,
            )
        except OTPCooldownError as exc:
            return Response(
                {
                    "detail": str(exc),
                    "retry_after": exc.retry_after,
                },
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        except EmailDeliveryError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except RegistrationActionError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "detail": (
                    "If your email is eligible for registration, "
                    "a 6-digit verification code has been sent."
                )
            },
            status=status.HTTP_202_ACCEPTED,
        )


class VerifyRegistrationOTPView(APIView):
    """Stage 2: verify the 6-digit OTP to move the request to PENDING_APPROVAL."""

    permission_classes = [permissions.AllowAny]
    throttle_classes = [RegistrationOTPVerifyThrottle]

    def post(self, request):
        serializer = RegistrationOTPVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        success, detail, registration_request = verify_registration_otp(
            email=serializer.validated_data["email"],
            otp_code=serializer.validated_data["otp"],
        )
        if not success or registration_request is None:
            return Response(
                {"detail": detail},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "detail": detail,
                "status": registration_request.status,
            },
            status=status.HTTP_200_OK,
        )


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CSRFCookieView(APIView):
    """Issues the CSRF cookie for browser-based session authentication."""

    permission_classes = [permissions.AllowAny]

    def get(self, request):
        return Response({"detail": "CSRF cookie set."}, status=status.HTTP_200_OK)


class LoginView(APIView):
    """Authenticate an active, approved user and start a Django session."""

    permission_classes = [permissions.AllowAny]
    throttle_classes = [LoginThrottle]

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = authenticate(
            request=request,
            email=serializer.validated_data["email"],
            password=serializer.validated_data["password"],
        )
        if user is None:
            # Generic message avoids leaking whether the email exists or is pending approval.
            return Response(
                {"detail": "Invalid email or password."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        login(request, user)
        return Response(
            {"user": CurrentUserSerializer(user).data},
            status=status.HTTP_200_OK,
        )


class LogoutView(APIView):
    """End the current Django session."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        logout(request)
        return Response({"detail": "Logged out successfully."}, status=status.HTTP_200_OK)


class CurrentUserView(APIView):
    """Return details for the currently authenticated user."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(
            CurrentUserSerializer(request.user).data,
            status=status.HTTP_200_OK,
        )


class AdminPendingRegistrationsView(APIView):
    """List verified registration requests awaiting superuser approval."""

    permission_classes = [IsSuperuser]

    def get(self, request):
        queryset = RegistrationRequest.objects.filter(
            status=RegistrationRequest.Status.PENDING_APPROVAL
        ).order_by("-email_verified_at", "-submitted_at")
        return Response(
            PendingRegistrationSerializer(queryset, many=True).data,
            status=status.HTTP_200_OK,
        )


class AdminApprovedRegistrationsView(APIView):
    """List approved registration requests and their activated user status."""

    permission_classes = [IsSuperuser]

    def get(self, request):
        queryset = (
            RegistrationRequest.objects.filter(
                status=RegistrationRequest.Status.APPROVED
            )
            .select_related("reviewed_by", "created_user")
            .order_by("-reviewed_at")
        )
        return Response(
            ApprovedRegistrationSerializer(queryset, many=True).data,
            status=status.HTTP_200_OK,
        )


class AdminApproveRegistrationView(APIView):
    """Approve a pending registration, activate the user, and send activation email."""

    permission_classes = [IsSuperuser]

    def post(self, request, pk):
        try:
            reg = approve_registration_request(
                request_id=pk,
                admin_user=request.user,
            )
        except RegistrationActionError as exc:
            status_code = (
                status.HTTP_404_NOT_FOUND
                if "not found" in str(exc).lower()
                else status.HTTP_400_BAD_REQUEST
            )
            return Response({"detail": str(exc)}, status=status_code)

        return Response(
            {
                "detail": f"Approved {reg.email}. Account is now active and email notification sent.",
                "registration": ApprovedRegistrationSerializer(reg).data,
            },
            status=status.HTTP_200_OK,
        )


class AdminRejectRegistrationView(APIView):
    """Reject a pending registration with an optional reason and notify the applicant."""

    permission_classes = [IsSuperuser]

    def post(self, request, pk):
        serializer = RejectRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            reg = reject_registration_request(
                request_id=pk,
                admin_user=request.user,
                rejection_reason=serializer.validated_data.get("rejection_reason", ""),
            )
        except RegistrationActionError as exc:
            status_code = (
                status.HTTP_404_NOT_FOUND
                if "not found" in str(exc).lower()
                else status.HTTP_400_BAD_REQUEST
            )
            return Response({"detail": str(exc)}, status=status_code)

        return Response(
            {"detail": f"Rejected registration request for {reg.email}."},
            status=status.HTTP_200_OK,
        )


class AdminUsersListView(APIView):
    """List all registered user accounts for superuser management."""

    permission_classes = [IsSuperuser]

    def get(self, request):
        users = User.objects.select_related("deactivated_by").order_by("-date_joined")
        return Response(
            AdminUserListSerializer(users, many=True).data,
            status=status.HTTP_200_OK,
        )


class AdminDeactivateUserView(APIView):
    """Soft-deactivate a user account."""

    permission_classes = [IsSuperuser]

    def post(self, request, pk):
        try:
            target = deactivate_user(user_id=pk, acting_admin=request.user)
        except RegistrationActionError as exc:
            status_code = (
                status.HTTP_404_NOT_FOUND
                if "not found" in str(exc).lower()
                else status.HTTP_400_BAD_REQUEST
            )
            return Response({"detail": str(exc)}, status=status_code)

        return Response(
            {
                "detail": f"Deactivated {target.email}.",
                "user": AdminUserListSerializer(target).data,
            },
            status=status.HTTP_200_OK,
        )


class AdminReactivateUserView(APIView):
    """Reactivate a previously deactivated regular user account."""

    permission_classes = [IsSuperuser]

    def post(self, request, pk):
        try:
            target = reactivate_user(user_id=pk)
        except RegistrationActionError as exc:
            status_code = (
                status.HTTP_404_NOT_FOUND
                if "not found" in str(exc).lower()
                else status.HTTP_400_BAD_REQUEST
            )
            return Response({"detail": str(exc)}, status=status_code)

        return Response(
            {
                "detail": f"Reactivated {target.email}.",
                "user": AdminUserListSerializer(target).data,
            },
            status=status.HTTP_200_OK,
        )
