from django.test import TestCase
from rest_framework.test import APIClient
from django.contrib.auth import get_user_model

User = get_user_model()

class PreviewAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(username='previewer', password='pass')

    def test_recurrence_preview(self):
        payload = {
            'rrule': 'FREQ=DAILY;INTERVAL=1',
            'timezone': 'UTC',
            'max': 5
        }
        resp = self.client.post('/api/participants/recurrence_preview/', payload, format='json')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn('occurrences', data)
        self.assertLessEqual(len(data['occurrences']), 5)
