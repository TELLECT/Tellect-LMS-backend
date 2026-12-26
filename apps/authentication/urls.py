from django.urls import path
from .views import (
    AuthHomeView, RegisterView, VerifyOTPView, ResendOTPView, LoginView, LogoutView,
    TokenRefreshView, ProfileView, ChangePasswordView, DeleteAccountView,
    PromoteUserView, PasswordResetRequestView, PasswordResetConfirmView
)

urlpatterns = [
    path('', AuthHomeView.as_view(), name='auth-home'),
    path('register/', RegisterView.as_view(), name='auth-register'),
    path('verify-otp/', VerifyOTPView.as_view(), name='auth-verify-otp'),
    path('resend-otp/', ResendOTPView.as_view(), name='auth-resend-otp'),
    path('login/', LoginView.as_view(), name='auth-login'),
    path('logout/', LogoutView.as_view(), name='auth-logout'),
    path('token/refresh/', TokenRefreshView.as_view(), name='auth-token-refresh'),
    path('profile/', ProfileView.as_view(), name='auth-profile'),
    path('password/change/', ChangePasswordView.as_view(), name='auth-password-change'),
    path('delete/', DeleteAccountView.as_view(), name='auth-delete'),
    path('<int:user_id>/promote/', PromoteUserView.as_view(), name='auth-promote'),
    path('password/reset/', PasswordResetRequestView.as_view(), name='auth-password-reset'),
    path('password/reset/confirm/', PasswordResetConfirmView.as_view(), name='auth-password-reset-confirm'),
]
