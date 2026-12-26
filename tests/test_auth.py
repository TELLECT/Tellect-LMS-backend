from django.test import TestCase, override_settings
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase
from rest_framework import status
from apps.authentication.models import User, OTPVerification


def _otp_for(email):
    return OTPVerification.objects.get(user__email=email).code


class AuthenticationTestCase(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.register_url = reverse('auth-register')
        self.verify_url = reverse('auth-verify-otp')
        self.login_url = reverse('auth-login')

    def test_user_registration(self):
        data = {
            'full_name': 'Test User',
            'email': 'test@example.com',
            'phone_number': '+2348012345678',
            'university': 'University of Lagos',
            'department': 'Computer Science',
            'level': '300',
            'password': 'Str0ng!Passw0rd-xyz',
            'confirm_password': 'Str0ng!Passw0rd-xyz',
        }
        response = self.client.post(self.register_url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIn('email', response.data)
        # OTP must NOT leak in production responses.
        self.assertNotIn('otp', response.data)
        self.assertTrue(User.objects.filter(email='test@example.com').exists())
        user = User.objects.get(email='test@example.com')
        self.assertEqual(user.role, 'STUDENT')

    def test_registration_role_cannot_be_escalated(self):
        data = {
            'full_name': 'Hacker',
            'email': 'hacker@example.com',
            'password': 'Str0ng!Passw0rd-xyz',
            'confirm_password': 'Str0ng!Passw0rd-xyz',
            'role': 'ADMIN',
        }
        response = self.client.post(self.register_url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        user = User.objects.get(email='hacker@example.com')
        self.assertEqual(user.role, 'STUDENT')

    def test_registration_password_mismatch(self):
        data = {
            'full_name': 'Test User',
            'email': 'test2@example.com',
            'phone_number': '+2348012345678',
            'university': 'University of Lagos',
            'department': 'Computer Science',
            'level': '300',
            'password': 'Str0ng!Passw0rd-xyz',
            'confirm_password': 'wrongpassword',
        }
        response = self.client.post(self.register_url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_otp_verification(self):
        data = {
            'full_name': 'OTP User',
            'email': 'otp@example.com',
            'phone_number': '+2348012345678',
            'university': 'Test Uni',
            'department': 'CS',
            'level': '200',
            'password': 'Str0ng!Passw0rd-xyz',
            'confirm_password': 'Str0ng!Passw0rd-xyz',
        }
        reg_response = self.client.post(self.register_url, data, format='json')
        self.assertEqual(reg_response.status_code, status.HTTP_201_CREATED)
        otp_code = _otp_for('otp@example.com')

        verify_data = {'email': 'otp@example.com', 'code': otp_code}
        verify_response = self.client.post(self.verify_url, verify_data, format='json')
        self.assertEqual(verify_response.status_code, status.HTTP_200_OK)
        self.assertIn('access', verify_response.data)
        self.assertIn('refresh', verify_response.data)

    def test_otp_locks_after_5_attempts(self):
        data = {
            'full_name': 'Lock User',
            'email': 'lock@example.com',
            'password': 'Str0ng!Passw0rd-xyz',
            'confirm_password': 'Str0ng!Passw0rd-xyz',
        }
        self.client.post(self.register_url, data, format='json')
        for _ in range(5):
            r = self.client.post(self.verify_url, {'email': 'lock@example.com', 'code': '000000'}, format='json')
            self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
        r = self.client.post(self.verify_url, {'email': 'lock@example.com', 'code': '000000'}, format='json')
        self.assertEqual(r.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_login_unverified_user(self):
        User.objects.create_user(email='unverified@example.com', password='Str0ng!Passw0rd-xyz', full_name='Unverified')
        data = {'email': 'unverified@example.com', 'password': 'Str0ng!Passw0rd-xyz'}
        response = self.client.post(self.login_url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_login_verified_user(self):
        User.objects.create_user(email='verified@example.com', password='Str0ng!Passw0rd-xyz', full_name='Verified', is_verified=True)
        data = {'email': 'verified@example.com', 'password': 'Str0ng!Passw0rd-xyz'}
        response = self.client.post(self.login_url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('access', response.data)

    def test_logout_blacklists_refresh(self):
        user = User.objects.create_user(email='logout@example.com', password='Str0ng!Passw0rd-xyz', full_name='Logout', is_verified=True)
        login = self.client.post(self.login_url, {'email': 'logout@example.com', 'password': 'Str0ng!Passw0rd-xyz'}, format='json')
        refresh = login.data['refresh']
        access = login.data['access']
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {access}')
        r = self.client.post(reverse('auth-logout'), {'refresh': refresh}, format='json')
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        # Reusing the refresh token must now fail (rotated/blacklisted).
        r2 = self.client.post(reverse('auth-token-refresh'), {'refresh': refresh}, format='json')
        self.assertIn(r2.status_code, (status.HTTP_400_BAD_REQUEST, status.HTTP_401_UNAUTHORIZED))


class PasswordAndSessionTests(APITestCase):
    OLD = 'Str0ng!Passw0rd-xyz'
    NEW = 'An0ther!Passw0rd-abc'

    def setUp(self):
        cache.clear()  # rate limits
        self.user = User.objects.create_user(
            email='pw@example.com', password=self.OLD, full_name='Pw', is_verified=True)

    def _login(self, password=None):
        return self.client.post(
            reverse('auth-login'), {'email': 'pw@example.com', 'password': password or self.OLD}, format='json')

    def _profile_status(self, access):
        return self.client.get(reverse('auth-profile'), HTTP_AUTHORIZATION=f'Bearer {access}').status_code

    def _refresh(self, refresh):
        return self.client.post(reverse('auth-token-refresh'), {'refresh': refresh}, format='json')

    def _change(self, access, old, new):
        return self.client.post(
            reverse('auth-password-change'),
            {'old_password': old, 'new_password': new, 'confirm_password': new},
            format='json', HTTP_AUTHORIZATION=f'Bearer {access}')

    def test_changing_password_keeps_this_login_and_ends_others(self):
        here, other = self._login().data, self._login().data
        other = self._refresh(other['refresh']).data  # a rotated session, as real phones have
        reply = self._change(here['access'], self.OLD, self.NEW)
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(self._profile_status(reply.data['access']), 200)
        renewed = self._refresh(reply.data['refresh']).data
        self.assertEqual(self._profile_status(renewed['access']), 200)

        self.assertEqual(self._profile_status(other['access']), 401)
        again = self._refresh(other['refresh'])
        self.assertTrue(again.status_code == 401 or self._profile_status(again.data['access']) == 401)
        self.assertEqual(self._login().status_code, 401)
        self.assertEqual(self._login(self.NEW).status_code, 200)

    def test_wrong_old_password_changes_nothing(self):
        access = self._login().data['access']
        self.assertEqual(self._change(access, 'wrong', self.NEW).status_code, 400)
        self.assertEqual(self._profile_status(access), 200)

    def test_reset_ends_existing_logins(self):
        access = self._login().data['access']
        self.client.post(reverse('auth-password-reset'), {'email': 'pw@example.com'}, format='json')
        code = OTPVerification.objects.get(user=self.user).code
        reply = self.client.post(reverse('auth-password-reset-confirm'), {
            'email': 'pw@example.com', 'otp': code, 'new_password': self.NEW, 'confirm_password': self.NEW,
        }, format='json')
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(self._profile_status(access), 401)
        self.assertEqual(self._login(self.NEW).status_code, 200)

    def test_logout_works_with_an_expired_access_token(self):
        refresh = self._login().data['refresh']
        reply = self.client.post(
            reverse('auth-logout'), {'refresh': refresh}, format='json', HTTP_AUTHORIZATION='Bearer expired')
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(self._refresh(refresh).status_code, 401)

    def test_deleted_account_cannot_be_used(self):
        access = self._login().data['access']
        self.client.delete(reverse('auth-delete'), HTTP_AUTHORIZATION=f'Bearer {access}')
        self.assertEqual(self._profile_status(access), 401)
        self.assertEqual(self._login().status_code, 401)
