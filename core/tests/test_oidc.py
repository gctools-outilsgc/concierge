from urllib.parse import parse_qs, urlparse
from django.conf import settings
from django.test import TestCase
from django.urls import reverse
from django.core.management import call_command
from oidc_provider.models import Client, Code, ResponseType

from core.models import User


class OpenIDTestCase(TestCase):
    def setUp(self):
        self.redirect_uri = 'https://test.client/callback'
        self.client_id = 'test-client'
        self.client_secret = 'test-secret'
        
        self.user = User.objects.create_user(
            name='test User',
            email='test-user@gccollab.ca',
            password='test-password'
        )
        self.user.is_active = True
        self.user.save()

        response_type, _ = ResponseType.objects.get_or_create(
            value='code',
            defaults={'description': 'Authorization Code Flow'}
        )

        call_command('creatersakey')
        self.oidc_client = Client.objects.create(
            name='Test OIDC Client',
            client_id=self.client_id,
            client_secret=self.client_secret,
            jwt_alg='RS256',
            require_consent=False
        )
        self.oidc_client.redirect_uris = [self.redirect_uri]
        self.oidc_client.scope = ['openid']
        self.oidc_client.response_types.add(response_type)
        self.oidc_client.save()

    def helper_get_authorization_code(self):
        data = {
                'client_id': self.client_id,
                'redirect_uri': self.redirect_uri,
                'response_type': 'code',
                'scope': 'openid email',
                'state': 'test-state'
            }
        response = self.client.get(reverse('oidc_provider:authorize'), data)

        query = parse_qs(urlparse(response['Location']).query)
        return query['code'][0]


    def test_authorize_redirects_unauthenticated_user_to_login(self):
        data = {
                'client_id': self.client_id,
                'redirect_uri': self.redirect_uri,
                'response_type': 'code',
                'scope': 'openid email',
                'state': 'test-state'
            }
        response = self.client.get(reverse('oidc_provider:authorize'), data)

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response['Location'].startswith(settings.LOGIN_URL))
        self.assertFalse(Code.objects.exists())

    def test_authorize_provides_auth_code_to_logged_in_user(self):
        self.client.force_login(self.user)
        data = {
                'client_id': self.client_id,
                'redirect_uri': self.redirect_uri,
                'response_type': 'code',
                'scope': 'openid email',
                'state': 'test-state'
            }
        response = self.client.get(reverse('oidc_provider:authorize'), data)

        self.assertEqual(response.status_code, 302)
        location = response['Location']
        self.assertTrue(location.startswith(self.redirect_uri))
        query = parse_qs(urlparse(location).query)
        self.assertEqual(query['state'], ['test-state'])
        self.assertTrue(query['code'][0])

    def test_authenticated_user_can_exchange_authorization_code_for_tokens(self):
        self.client.force_login(self.user)
        data = {
                'grant_type': 'authorization_code',
                'code': self.helper_get_authorization_code(),
                'redirect_uri': self.redirect_uri,
                'client_id': self.client_id,
                'client_secret': ( self.client_secret )
            }
        response = self.client.post(reverse('oidc_provider:token'), data)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['access_token'])
        self.assertTrue(response.json()['id_token'])
        self.assertFalse(Code.objects.exists())

    def test_token_request_rejects_incorrect_client_secret(self):
        self.client.force_login(self.user)
        data = {
                'grant_type': 'authorization_code',
                'code': self.helper_get_authorization_code(),
                'redirect_uri': self.redirect_uri,
                'client_id': self.client_id,
                'client_secret': ( 'wrong-secret' )
            }
        response = self.client.post(reverse('oidc_provider:token'), data)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'invalid_client')

    def test_token_request_rejects_incorrect_client_id(self):
        self.client.force_login(self.user)
        data = {
                'grant_type': 'authorization_code',
                'code': self.helper_get_authorization_code(),
                'redirect_uri': self.redirect_uri,
                'client_id': 'some-other-client',
                'client_secret': ( self.client_secret )
            }
        response = self.client.post(reverse('oidc_provider:token'), data)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'invalid_client')
