from rest_framework.throttling import AnonRateThrottle


class RegistrationOTPRequestThrottle(AnonRateThrottle):
    scope = "registration_request_otp"


class RegistrationOTPVerifyThrottle(AnonRateThrottle):
    scope = "registration_verify_otp"


class LoginThrottle(AnonRateThrottle):
    scope = "login"
