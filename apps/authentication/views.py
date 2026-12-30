import logging
import secrets
from datetime import timedelta
from django.conf import settings
from django.contrib.auth import authenticate
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from tellect.throttling import AccountThrottle, ScopedThrottle
from rest_framework_simplejwt.tokens import RefreshToken, TokenError
from rest_framework_simplejwt.views import TokenRefreshView as JWTTokenRefreshView
from .models import User, OTPVerification
from .serializers import (
    RegisterSerializer, VerifyOTPSerializer, ResendOTPSerializer, LoginSerializer,
    UserProfileSerializer, PasswordResetRequestSerializer,
    PasswordResetConfirmSerializer, ChangePasswordSerializer,
)
from .utils import send_otp_email
from .permissions import IsAdmin


def _generate_code():
    return f'{secrets.randbelow(900000) + 100000}'


logger = logging.getLogger(__name__)


@transaction.atomic
def _new_code(user, purpose):
    """Emails a new code. If that fails the old one still stands, and there is
    no minute to wait before trying again."""
    code = _generate_code()
    OTPVerification.objects.filter(user=user).delete()
    OTPVerification.objects.create(user=user, code=code, is_used=False, purpose=purpose)
    if not _shown_in_app(user):
        send_otp_email(user, code, purpose=purpose)
    return code


def _shown_in_app(user):
    """While testing without email, students get their code in the reply. Staff
    never do: anyone could reset their password with only their address."""
    return settings.SHOW_CODES_IN_APP and user.role == 'STUDENT' and not user.is_staff and not user.is_superuser


def _otp_in_reply(user):
    return settings.DEBUG or _shown_in_app(user)


def _cooldown_remaining(otp):
    elapsed = (timezone.now() - otp.last_sent_at).total_seconds()
    return max(0, 60 - elapsed)


class AuthHomeView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response({
            "name": "Tellect Campus Auth API",
            "endpoints": {
                "register": "register/",
                "verify_otp": "verify-otp/",
                "resend_otp": "resend-otp/",
                "login": "login/",
                "logout": "logout/",
                "token_refresh": "token/refresh/",
                "profile": "profile/",
                "change_password": "password/change/",
                "delete_account": "delete/",
                "promote": "<int:user_id>/promote/",
                "password_reset": "password/reset/",
                "password_reset_confirm": "password/reset/confirm/",
            },
        })


class RegisterView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedThrottle]
    throttle_scope = 'register'

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        if serializer.is_valid():
            # Without the email there is no account, so they can sign up again.
            with transaction.atomic():
                user = serializer.save()
                code = _new_code(user, 'verify')
            data = {'message': 'Registration successful. Please verify your email.', 'email': user.email}
            if _otp_in_reply(user):
                data['otp'] = code
            return Response(data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class VerifyOTPView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedThrottle, AccountThrottle]
    throttle_scope = 'otp'

    def post(self, request):
        serializer = VerifyOTPSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        email = serializer.validated_data['email'].lower()
        code = serializer.validated_data['code']

        try:
            user = User.objects.get(email__iexact=email)
        except User.DoesNotExist:
            # Generic to avoid enumeration.
            return Response({'error': 'Invalid OTP code.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            otp = OTPVerification.objects.get(user=user)
        except OTPVerification.DoesNotExist:
            return Response({'error': 'Invalid OTP code.'}, status=status.HTTP_400_BAD_REQUEST)

        if otp.attempts >= 5:
            return Response({'error': 'Too many attempts. Request a new code.'}, status=status.HTTP_429_TOO_MANY_REQUESTS)

        if otp.code != code:
            otp.attempts += 1
            otp.save(update_fields=['attempts'])
            return Response({'error': 'Invalid OTP code.'}, status=status.HTTP_400_BAD_REQUEST)

        if not otp.is_valid():
            return Response({'error': 'OTP has expired or already been used.'}, status=status.HTTP_400_BAD_REQUEST)

        otp.is_used = True
        otp.attempts = 0
        otp.save(update_fields=['is_used', 'attempts'])
        user.is_verified = True
        user.save(update_fields=['is_verified'])

        refresh = RefreshToken.for_user(user)
        return Response({
            'message': 'Email verified successfully.',
            'access': str(refresh.access_token),
            'refresh': str(refresh),
        }, status=status.HTTP_200_OK)


class ResendOTPView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedThrottle, AccountThrottle]
    throttle_scope = 'otp'

    def post(self, request):
        serializer = ResendOTPSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        email = serializer.validated_data['email'].lower()
        try:
            user = User.objects.get(email__iexact=email)
        except User.DoesNotExist:
            # Always generic to avoid enumeration.
            return Response({'message': 'If an account exists, a new code was sent.'}, status=status.HTTP_200_OK)
        if user.is_verified:
            return Response({'message': 'Account already verified.'}, status=status.HTTP_200_OK)
        otp = OTPVerification.objects.filter(user=user).first()
        if otp:
            remaining = _cooldown_remaining(otp)
            if remaining > 0:
                return Response(
                    {'error': f'Please wait {int(remaining)}s before requesting a new code.'},
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )
        code = _new_code(user, 'verify')
        data = {'message': 'If an account exists, a new code was sent.'}
        if _otp_in_reply(user):
            data['otp'] = code
        return Response(data, status=status.HTTP_200_OK)


class LoginView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedThrottle, AccountThrottle]
    throttle_scope = 'login'

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        email = serializer.validated_data['email'].lower()
        password = serializer.validated_data['password']
        # Accounts made in the admin may have capitals in the stored email.
        stored = User.objects.filter(email__iexact=email).values_list('email', flat=True).first()
        user = authenticate(request, email=stored or email, password=password)

        if user is None:
            return Response({'error': 'Invalid credentials.'}, status=status.HTTP_401_UNAUTHORIZED)

        if not user.is_verified:
            return Response({'error': 'Please verify your email before logging in.'}, status=status.HTTP_403_FORBIDDEN)
        if not user.is_active:
            return Response({'error': 'Account disabled.'}, status=status.HTTP_403_FORBIDDEN)

        refresh = RefreshToken.for_user(user)
        return Response({
            'access': str(refresh.access_token),
            'refresh': str(refresh),
            'user': UserProfileSerializer(user).data,
        }, status=status.HTTP_200_OK)


class LogoutView(APIView):
    # Holding the refresh token is enough to cancel it. Requiring a live access
    # token too would leave it working when that has expired.
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        refresh_token = request.data.get('refresh')
        if refresh_token:
            try:
                token = RefreshToken(refresh_token)
                token.blacklist()
            except TokenError:
                pass
        return Response({'message': 'Logged out successfully.'}, status=status.HTTP_200_OK)


class TokenRefreshView(JWTTokenRefreshView):
    permission_classes = [AllowAny]


class ProfileView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        serializer = UserProfileSerializer(request.user)
        return Response(serializer.data)

    def put(self, request):
        serializer = UserProfileSerializer(request.user, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        if not request.user.check_password(serializer.validated_data['old_password']):
            return Response({'error': 'Old password is incorrect.'}, status=status.HTTP_400_BAD_REQUEST)
        request.user.set_password(serializer.validated_data['new_password'])
        request.user.save(update_fields=['password'])
        # The change ended every login, this one included, so renew this one.
        refresh = RefreshToken.for_user(request.user)
        return Response({
            'message': 'Password changed successfully.',
            'access': str(refresh.access_token),
            'refresh': str(refresh),
        })


class DeleteAccountView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request):
        """Erases who they are. Scores, certificates and payments stay, without a name."""
        user = request.user
        avatar = user.avatar.name
        with transaction.atomic():
            for personal in (user.todos, user.timetable_entries, user.group_memberships,
                             user.support_tickets, user.notifications):
                personal.all().delete()
            OTPVerification.objects.filter(user=user).delete()
            user.full_name = 'Deleted student'
            user.email = f'deleted-{user.pk}@deleted.invalid'
            user.phone_number = user.university = user.department = user.level = user.bio = ''
            user.avatar = None
            user.is_active = user.is_verified = user.is_staff = user.is_superuser = False
            user.set_unusable_password()  # also ends every login
            user.save()
        if avatar:
            try:
                default_storage.delete(avatar)
            except Exception:
                logger.exception('Could not delete the photo of account %s', user.pk)
        return Response({'message': 'Account deleted.'})


class PromoteUserView(APIView):
    """Admin-only role promotion. Fixes self-registration privilege escalation."""
    permission_classes = [IsAdmin]

    def post(self, request, user_id):
        role = request.data.get('role')
        if role not in ('STUDENT', 'INSTRUCTOR', 'ADMIN'):
            return Response({'error': 'Invalid role.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            user = User.objects.get(pk=user_id)
        except User.DoesNotExist:
            return Response({'error': 'User not found.'}, status=status.HTTP_404_NOT_FOUND)
        if user == request.user and role != 'ADMIN':
            return Response({'error': 'You cannot demote yourself.'}, status=status.HTTP_400_BAD_REQUEST)
        if role == 'ADMIN':
            user.is_staff = True
        elif user.role == 'ADMIN' and not user.is_superuser:
            # A demoted admin must not keep access to the admin site.
            user.is_staff = False
        user.role = role
        user.save(update_fields=['role', 'is_staff'])
        return Response({'message': f'User promoted to {role}.', 'user': UserProfileSerializer(user).data})


class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedThrottle, AccountThrottle]
    throttle_scope = 'password_reset'

    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        email = serializer.validated_data['email'].lower()
        try:
            user = User.objects.get(email__iexact=email)
            otp = OTPVerification.objects.filter(user=user).first()
            if otp and _cooldown_remaining(otp) > 0:
                # Still generic, but throttle spam.
                return Response({'message': 'Password reset OTP sent to email.'}, status=status.HTTP_200_OK)
            code = _new_code(user, 'reset')
            data = {'message': 'Password reset OTP sent to email.'}
            if _otp_in_reply(user):
                data['otp'] = code
            return Response(data, status=status.HTTP_200_OK)
        except User.DoesNotExist:
            return Response({'message': 'Password reset OTP sent to email.'}, status=status.HTTP_200_OK)


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedThrottle, AccountThrottle]
    throttle_scope = 'password_reset'

    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        email = serializer.validated_data['email'].lower()
        code = serializer.validated_data['otp']
        try:
            user = User.objects.get(email__iexact=email)
            otp = OTPVerification.objects.get(user=user)
            if otp.attempts >= 5:
                return Response({'error': 'Too many attempts. Request a new code.'}, status=status.HTTP_429_TOO_MANY_REQUESTS)
            if otp.code != code:
                otp.attempts += 1
                otp.save(update_fields=['attempts'])
                return Response({'error': 'Invalid OTP code.'}, status=status.HTTP_400_BAD_REQUEST)
            if not otp.is_valid():
                return Response({'error': 'OTP has expired or already been used.'}, status=status.HTTP_400_BAD_REQUEST)
            user.set_password(serializer.validated_data['new_password'])
            user.save()
            otp.is_used = True
            otp.save(update_fields=['is_used'])
            return Response({'message': 'Password reset successful.'}, status=status.HTTP_200_OK)
        except (User.DoesNotExist, OTPVerification.DoesNotExist):
            return Response({'error': 'Invalid OTP code.'}, status=status.HTTP_400_BAD_REQUEST)
