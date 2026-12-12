from django.test import Client, TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from accounts.permissions import assign_role


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class LiveQuizIntegrationTests(TestCase):
    password = 'Live-quiz-integration-723!'
    api_root = '/live/api/'

    @classmethod
    def setUpTestData(cls):
        for attr, role, first_name, last_name in (
            ('instructor', 'Instructor', 'Alex', 'Host'),
            ('another_instructor', 'Instructor', 'Ellis', 'Host'),
            ('administrator', 'Administrator', 'Adrian', 'Admin'),
            ('trainee', 'Trainee', 'Tess', 'Learner'),
            ('another_trainee', 'Trainee', 'Taylor', 'Learner'),
        ):
            user = User.objects.create_user(
                username=attr, first_name=first_name, last_name=last_name,
                password=cls.password, must_change_password=False,
            )
            assign_role(user, role)
            setattr(cls, attr, user)

    def client_for(self, user):
        client = Client()
        client.force_login(user)
        return client

    def post(self, client, endpoint, data=None, **headers):
        return client.post(self.api_root + endpoint, data or {}, content_type='application/json', **headers)

    def get(self, client, endpoint, data=None):
        return client.get(self.api_root + endpoint, data or {})

    def result(self, response, status=200):
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def quiz_payload(self):
        return {
            'title': 'Measurement readiness',
            'description': 'Check before a training exercise',
            'module': 'SCC MOD1',
            'lessonTitle': 'Readiness check',
            'questions': [
                {'text': 'Which reading is the reference?', 'timeLimitSeconds': 120, 'points': 1000,
                 'answers': [{'text': '100', 'correct': False}, {'text': '120', 'correct': True}]},
                {'text': 'Which symbol indicates tolerance?', 'timeLimitSeconds': 120, 'points': 1000,
                 'answers': [{'text': 'Plus/minus', 'correct': True}, {'text': 'Percent', 'correct': False}]},
            ],
        }

    def create_session(self, host):
        quiz = self.result(self.post(host, 'quizzes', self.quiz_payload()), 201)['quiz']
        creation = self.result(self.post(host, 'sessions', {'quizId': quiz['id']}), 201)
        self.assertEqual(creation['session']['phase'], 'lobby')
        self.assertRegex(creation['pin'], r'^\d{6}$')
        self.assertNotIn('hostToken', creation)
        self.assertNotIn('token=', str(creation))
        return creation['sessionId'], creation['pin']

    def join(self, client, pin, **untrusted):
        response = self.post(client, 'join', {'pin': pin, **untrusted})
        self.assertIn(response.status_code, (200, 201), response.content)
        return response.json()

    def assert_hidden_results(self, session):
        question = session['question']
        self.assertTrue(question['answers'])
        self.assertTrue(all('correct' not in answer for answer in question['answers']))
        self.assertFalse(session.get('players'))
        self.assertTrue(all(not entry.get('score') for entry in session.get('leaderboard', [])))
        stats = session.get('stats') or {}
        self.assertFalse(any(stats.get('counts', [])))
        self.assertFalse(stats.get('correctAnswers'))
        self.assertFalse((session.get('player') or {}).get('score'))
        answer = session.get('playerAnswer') or {}
        self.assertNotIn('score', answer)
        self.assertNotIn('correct', answer)

    def test_one_login_opens_training_and_the_correct_live_role_page(self):
        for user, page in (
            (self.instructor, '/live/host/'), (self.administrator, '/live/host/'),
            (self.trainee, '/live/trainee/'),
        ):
            with self.subTest(role=user.role):
                client = Client()
                login = client.post(reverse('login'), {'username': user.username, 'password': self.password})
                self.assertRedirects(login, '/', fetch_redirect_response=False)
                home = client.get('/')
                self.assertContains(home, '/training/')
                self.assertContains(home, '/live/')
                self.assertContains(home, '/theory/')
                self.assertEqual(b'/wsg/' in home.content, user.is_instructor)
                self.assertEqual(client.get('/training/').status_code, 200)
                self.assertRedirects(client.get('/live/'), page, fetch_redirect_response=False)
                self.assertEqual(client.get(page).status_code, 200)

    def test_signed_out_cannot_use_live_pages_or_api(self):
        for route in ('/live/', '/live/host/', '/live/trainee/'):
            with self.subTest(route=route):
                response = self.client.get(route)
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse('login'), response.url)

        for endpoint in ('quizzes', 'sessions/pin/123456', 'sessions/not-a-session'):
            with self.subTest(endpoint=endpoint):
                self.assertEqual(self.get(self.client, endpoint).status_code, 401)
        self.assertEqual(self.post(self.client, 'join', {'pin': '123456'}).status_code, 401)

    def test_first_login_password_change_applies_to_quizzes(self):
        self.trainee.must_change_password = True
        self.trainee.save(update_fields=['must_change_password'])
        client = self.client_for(self.trainee)
        self.assertRedirects(client.get('/live/trainee/'), reverse('password_change'), fetch_redirect_response=False)
        self.assertIn(self.get(client, 'sessions/pin/123456').status_code, (302, 403))

    def test_trainee_cannot_read_quiz_answers_or_host_session(self):
        host = self.client_for(self.instructor)
        trainee = self.client_for(self.trainee)
        quiz = self.result(self.post(host, 'quizzes', self.quiz_payload()), 201)['quiz']
        self.assertEqual(trainee.get('/live/host/').status_code, 403)
        for method, endpoint, payload in (
            ('get', 'quizzes', None), ('get', f"quizzes/{quiz['id']}", None),
            ('post', 'quizzes', self.quiz_payload()), ('post', 'sessions', {'quizId': quiz['id']}),
        ):
            with self.subTest(method=method, endpoint=endpoint):
                self.assertEqual(getattr(self, method)(trainee, endpoint, payload).status_code, 403)

    def test_only_session_creator_can_control_or_view_as_host(self):
        host = self.client_for(self.instructor)
        sid, pin = self.create_session(host)
        for other in (self.another_instructor, self.administrator, self.trainee):
            client = self.client_for(other)
            self.assertEqual(self.get(client, f'sessions/{sid}', {'view': 'host'}).status_code, 403)
            self.assertEqual(self.post(client, f'sessions/{sid}/start', {'hostToken': 'ignored'}).status_code, 403)
        snapshot = self.result(self.get(host, f'sessions/{sid}', {'view': 'host'}))['session']
        self.assertEqual(snapshot['pin'], pin)
        self.assertEqual(snapshot['phase'], 'lobby')
        self.assertNotIn('token=', str(snapshot))

    def test_pin_join_uses_django_name_and_answers_use_session_identity(self):
        host = self.client_for(self.instructor)
        trainee = self.client_for(self.trainee)
        other = self.client_for(self.another_trainee)
        sid, pin = self.create_session(host)

        self.assertEqual(self.get(trainee, f'sessions/{sid}').status_code, 403)
        self.assertIn(self.post(trainee, f'sessions/{sid}/join', {'name': 'Impersonator'}).status_code, (400, 403, 404))
        joined = self.join(trainee, pin, name='Impersonator', playerId='other-player')
        other_player = self.join(other, pin)['player']
        self.assertEqual(joined['player']['name'], self.trainee.get_full_name())
        actual_id = joined['player']['id']
        self.assertEqual(self.join(self.client_for(self.trainee), pin)['player']['id'], actual_id)

        self.result(self.post(host, f'sessions/{sid}/start'))
        self.result(self.post(trainee, f'sessions/{sid}/answer', {
            'answerIndex': 1, 'playerId': other_player['id'],
        }))
        other_state = self.result(self.get(other, f'sessions/{sid}', {'playerId': actual_id}))['session']
        self.assertEqual(other_state['player']['id'], other_player['id'])
        self.assertFalse(other_state.get('playerAnswer'))
        host_state = self.result(self.get(host, f'sessions/{sid}', {'view': 'host'}))['session']
        self.assertEqual({player['id'] for player in host_state['players'] if player['answered']}, {actual_id})

    def test_host_create_start_answer_reveal_advance_and_finish(self):
        host = self.client_for(self.instructor)
        learner = self.client_for(self.trainee)
        sid, pin = self.create_session(host)
        self.join(learner, pin)

        start = self.result(self.post(host, f'sessions/{sid}/start'))['session']
        self.assertEqual(start['phase'], 'question')
        self.assertEqual(start['questionIndex'], 0)
        open_question = self.result(self.get(learner, f'sessions/{sid}'))['session']
        self.assertEqual(open_question['question']['text'], 'Which reading is the reference?')
        self.assert_hidden_results(open_question)

        submission = self.result(self.post(learner, f'sessions/{sid}/answer', {'answerIndex': 1}))
        self.assert_hidden_results(submission['session'])
        self.assertNotIn('correct', submission.get('answer') or {})
        self.assertNotIn('score', submission.get('answer') or {})
        lookup = self.result(self.get(learner, f'sessions/pin/{pin}'))['session']
        for field in ('id', 'question', 'stats', 'players', 'leaderboard', 'playerAnswer'):
            self.assertNotIn(field, lookup)

        self.result(self.post(host, f'sessions/{sid}/reveal'))
        reveal = self.result(self.get(learner, f'sessions/{sid}'))['session']
        self.assertEqual(reveal['phase'], 'reveal')
        self.assertTrue(reveal['question']['answers'][1]['correct'])
        self.assertTrue(reveal['playerAnswer']['correct'])
        self.assertGreater(reveal['playerAnswer']['score'], 0)

        advance = self.result(self.post(host, f'sessions/{sid}/next'))['session']
        self.assertEqual(advance['questionIndex'], 1)
        self.assertEqual(advance['phase'], 'question')
        self.assertEqual(self.result(self.post(host, f'sessions/{sid}/finish'))['session']['phase'], 'finished')
        final_state = self.result(self.get(learner, f'sessions/{sid}'))['session']
        self.assertEqual(final_state['phase'], 'finished')
        self.assertGreater(final_state['leaderboard'][0]['score'], 0)

    def test_write_endpoints_require_and_accept_django_csrf_token(self):
        host = Client(enforce_csrf_checks=True)
        host.force_login(self.instructor)
        self.assertEqual(self.post(host, 'quizzes', self.quiz_payload()).status_code, 403)
        self.assertEqual(host.get('/live/host/').status_code, 200)
        host_token = {'HTTP_X_CSRFTOKEN': host.cookies['csrftoken'].value}
        quiz = self.result(self.post(host, 'quizzes', self.quiz_payload(), **host_token), 201)['quiz']
        session = self.result(self.post(host, 'sessions', {'quizId': quiz['id']}, **host_token), 201)
        sid, pin = session['sessionId'], session['pin']
        self.assertEqual(self.post(host, f'sessions/{sid}/start').status_code, 403)
        self.result(self.post(host, f'sessions/{sid}/start', **host_token))

        trainee = Client(enforce_csrf_checks=True)
        trainee.force_login(self.trainee)
        self.assertEqual(self.post(trainee, 'join', {'pin': pin}).status_code, 403)
        self.assertEqual(trainee.get('/live/trainee/').status_code, 200)
        trainee_token = {'HTTP_X_CSRFTOKEN': trainee.cookies['csrftoken'].value}
        response = self.post(trainee, 'join', {'pin': pin}, **trainee_token)
        self.assertIn(response.status_code, (200, 201), response.content)
        self.assertEqual(self.post(trainee, f'sessions/{sid}/answer', {'answerIndex': 1}).status_code, 403)
        self.result(self.post(trainee, f'sessions/{sid}/answer', {'answerIndex': 1}, **trainee_token))
