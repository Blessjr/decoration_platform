from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

app_name = "accounts"
urlpatterns = [
    path("register/", views.register_view, name="register"),
    path("login/", views.BrandedLoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("two-factor/", views.two_factor, name="two_factor"),
    path("2fa/setup/", views.totp_setup, name="totp_setup"),
    path("2fa/disable/", views.totp_disable, name="totp_disable"),
    path("2fa/recovery-codes/", views.recovery_codes, name="recovery_codes"),
    path("2fa/recovery-codes/regenerate/", views.recovery_regenerate, name="recovery_regenerate"),
    path("verify-email/notice/", views.email_verification_notice, name="email_verification_notice"),
    path("verify-email/resend/", views.resend_verification, name="resend_verification"),
    path("verify-email/<str:token>/", views.verify_email, name="verify_email"),
    path("password-reset/", views.password_reset_request, name="password_reset"),
    path("password-reset/verify/", views.password_reset_verify, name="password_reset_verify"),
    # Incoming secure token reset retained separately from original OTP recovery.
    path("password-reset-django/", views.ThrottledPasswordResetView.as_view(), name="password_reset_django"),
    path("password-reset-django/done/", views.PasswordResetDoneView.as_view(), name="password_reset_done"),
    path(
        "password-reset-django/<uidb64>/<token>/",
        views.PasswordResetConfirmView.as_view(),
        name="password_reset_confirm",
    ),
    path("password-reset-django/complete/", views.PasswordResetCompleteView.as_view(), name="password_reset_complete"),
    path("password-change/", views.PasswordChangeView.as_view(), name="password_change"),
    path("password-change/done/", views.PasswordChangeDoneView.as_view(), name="password_change_done"),
    path("go/", views.dashboard_redirect, name="dashboard"),
    path("profile/", views.profile, name="profile"),
    path("policies/accept/", views.accept_policies, name="accept_policies"),
    path("privacy/export/", views.data_export, name="data_export"),
    path("privacy/delete/", views.delete_account, name="delete_account"),
    path("privacy/delete/sent/", views.delete_account_sent, name="delete_account_sent"),
    path("privacy/delete/<str:token>/", views.delete_account_confirm, name="delete_account_confirm"),
]
