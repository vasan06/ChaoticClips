"""YouTube protocol and policy tests. Every network response is mocked."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest import TestCase, mock
from urllib.parse import parse_qs, urlparse

from fastapi import FastAPI
from fastapi.testclient import TestClient

from . import publishing


SESSION_URL = 'https://www.googleapis.com/upload/youtube/v3/videos?upload_id=mock'


def response(code=200, *, headers=None, data=None):
    return SimpleNamespace(status_code=code, headers=headers or {}, json=lambda: data or {})


class PublishingTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.app = FastAPI()
        self.app.include_router(publishing.youtube_router)
        self.app.state.studio_root = Path(temporary.name)
        self.app.state.job_completed = lambda _: True
        self.client = TestClient(self.app)
        self.directory = self.app.state.studio_root / 'jobs' / 'sample'
        self.directory.mkdir(parents=True)
        (self.directory / 'video.mp4').write_bytes(b'0123456789')
        (self.directory / 'metadata.json').write_text(json.dumps({
            'title': 'Rendered test', 'description': 'An animated test.', 'tags': ['animation'],
            'format': 'long', 'language': 'bilingual',
            'made_for_kids': False, 'synthetic_content': True,
        }), encoding='utf-8')
        self.credentials = {'oauth-client-secret': 'local-secret', 'refresh:channel-1': 'local-refresh'}
        for name, implementation in {
            'read_key': self.credentials.get, 'write_key': self.credentials.__setitem__,
            'remove_key': lambda key: self.credentials.pop(key, None),
            'client_id': lambda: 'local-client',
        }.items():
            patcher = mock.patch.object(publishing, name, side_effect=implementation)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.network = mock.patch.object(publishing, 'request').start()
        self.addCleanup(mock.patch.stopall)
        with publishing.database(self.app) as conn:
            conn.execute("INSERT INTO account VALUES (1, 'channel-1', 'Studio Channel')")

    def upload(self, **kwargs):
        result = self.client.post('/api/youtube/uploads', json={'job_id': 'sample'} | kwargs)
        self.assertEqual(result.status_code, 202, result.text)
        return result.json()['id']

    def record(self):
        return self.client.get('/api/youtube/uploads').json()[0]

    def test_approval_completion_and_duplicate_guard(self):
        first = self.upload()
        self.assertEqual(self.record()['state'], 'awaiting_approval')
        self.assertFalse(publishing.process_next_upload(self.app, Event()))
        self.app.state.job_completed = lambda _: False
        submitted = self.client.post('/api/youtube/uploads', json={'job_id': 'sample', 'approved': True})
        self.assertEqual(submitted.status_code, 400)
        self.app.state.job_completed = lambda _: True
        self.assertEqual(self.upload(approved=True), first)
        self.assertEqual(self.upload(approved=True), first)
        self.assertEqual(self.record()['state'], 'queued')
        self.network.assert_not_called()

    def test_oauth_state_pkce_and_single_channel(self):
        with publishing.database(self.app) as conn:
            conn.execute('DELETE FROM account')
        start = self.client.get('/api/youtube/connect', follow_redirects=False)
        self.assertIn('accounts.google.com', start.headers['location'])
        params = parse_qs(urlparse(start.headers['location']).query)
        self.assertEqual(params['code_challenge_method'], ['S256'])
        self.assertFalse(self.network.called)
        self.assertEqual(self.client.get('/api/youtube/callback?state=wrong&code=fake').status_code, 400)
        self.network.side_effect = [
            response(data={'access_token': 'mock-token', 'refresh_token': 'mock-refresh'}),
            response(data={'items': [{'id': 'channel-oauth', 'snippet': {'title': 'OAuth Channel'}}]}),
        ]
        callback = self.client.get('/api/youtube/callback', params={'state': params['state'][0], 'code': 'one-time'})
        self.assertEqual(callback.status_code, 200, callback.text)
        exchanged = self.network.call_args_list[0].kwargs['data']
        self.assertEqual(len(exchanged['code_verifier']), 64)
        self.assertEqual(self.credentials['refresh:channel-oauth'], 'mock-refresh')
        self.assertEqual(self.client.get('/api/youtube/status').json()['channel']['channel_id'], 'channel-oauth')
        self.assertEqual(self.client.get('/api/youtube/connect', follow_redirects=False).status_code, 409)

    def test_local_origin_guard(self):
        hostile = self.client.post('/api/youtube/disconnect', headers={'Origin': 'https://other.example'})
        self.assertEqual(hostile.status_code, 403)
        self.network.assert_not_called()

    def test_upload_schedule_disclosure_assets_and_quota(self):
        (self.directory / 'captions_en.srt').write_text('1\n00:00:00,000 --> 00:00:01,000\nHello.', encoding='utf-8')
        (self.directory / 'thumbnail_A.png').write_bytes(b'test-png')
        self.upload(approved=True, publish_at='2050-05-01T17:30:00', timezone='Asia/Kolkata')
        self.network.side_effect = [
            response(data={'access_token': 'opaque-access'}),
            response(headers={'Location': SESSION_URL}),
            response(201, data={'id': 'yt-mock-1'}),
            response(data={'id': 'caption-1'}),
            response(data={'items': []}),
            response(data={'items': [{'status': {'privacyStatus': 'private', 'publishAt': '2050-05-01T12:00:00Z'}}]}),
        ]
        self.assertTrue(publishing.process_next_upload(self.app, Event()))
        self.assertEqual(self.record()['state'], 'completed')
        self.assertEqual(self.record()['remote_id'], 'yt-mock-1')
        calls = self.network.call_args_list
        status = calls[1].kwargs['json']['status']
        self.assertEqual(status['privacyStatus'], 'private')
        self.assertEqual(status['publishAt'], '2050-05-01T12:00:00+00:00')
        self.assertIs(status['containsSyntheticMedia'], True)
        self.assertIs(status['selfDeclaredMadeForKids'], False)
        self.assertEqual(calls[2].kwargs['headers']['Content-Range'], 'bytes 0-9/10')
        self.assertEqual(calls[3].kwargs['params']['uploadType'], 'multipart')
        self.assertIn(b'Hello.', calls[3].kwargs['data'])
        self.assertEqual(calls[4].kwargs['params']['videoId'], 'yt-mock-1')
        quota = self.client.get('/api/youtube/status').json()
        self.assertEqual(quota['used_today'], 451)
        self.assertEqual(quota['uploads_today'], 1)

    def test_resume_after_transient_response_and_emergency_stop(self):
        self.app.state.emergency_stopped = lambda: True
        upload_id = self.upload(approved=True)
        self.assertFalse(publishing.process_next_upload(self.app, Event()))
        self.network.assert_not_called()
        self.app.state.emergency_stopped = lambda: False
        self.network.side_effect = [
            response(data={'access_token': 'first'}),
            response(headers={'Location': SESSION_URL}),
            response(308, headers={'Range': 'bytes=0-3'}),
            response(503),
            response(data={'access_token': 'second'}),
            response(308, headers={'Range': 'bytes=0-3'}),
            response(201, data={'id': 'yt-resumed'}),
        ]
        publishing.process_next_upload(self.app, Event())
        self.assertEqual(self.record()['state'], 'retry_wait')
        self.assertEqual(self.record()['confirmed_offset'], 4)
        self.assertEqual(self.client.post(f'/api/youtube/uploads/{upload_id}/retry').status_code, 200)
        publishing.process_next_upload(self.app, Event())
        self.assertEqual(self.record()['state'], 'completed_with_warnings')
        self.assertEqual(self.record()['remote_id'], 'yt-resumed')
        calls = self.network.call_args_list
        self.assertEqual(calls[5].kwargs['headers']['Content-Range'], 'bytes */10')
        self.assertEqual(calls[6].kwargs['headers']['Content-Range'], 'bytes 4-9/10')
        self.assertEqual(calls[6].kwargs['data'], b'456789')

    def test_missing_resumable_key_does_not_start_a_second_upload(self):
        upload_id = self.upload(approved=True)
        with publishing.database(self.app) as conn:
            conn.execute('UPDATE upload SET session_started=1 WHERE id=?', (upload_id,))
        self.network.side_effect = [response(data={'access_token': 'mock'})]
        publishing.process_next_upload(self.app, Event())
        self.assertEqual(self.record()['state'], 'failed')
        self.assertIn('YouTube Studio', self.record()['error'])
        self.assertEqual(self.network.call_count, 1)
        self.assertEqual(self.network.call_args.args[1], publishing.TOKEN)

    def test_invalid_ranges_timezones_and_schedule(self):
        self.assertEqual(publishing.utc_schedule('2050-05-01T17:30:00+05:30', None, 'private'),
                         '2050-05-01T12:00:00+00:00')
        with self.assertRaisesRegex(publishing.PublishError, 'ambiguous'):
            publishing.utc_schedule('2050-03-13T02:30:00', 'America/New_York', 'private')
        with self.assertRaisesRegex(publishing.PublishError, 'private'):
            publishing.utc_schedule('2050-05-01T17:30:00+05:30', None, 'public')
        with self.assertRaisesRegex(publishing.PublishError, 'invalid resumable upload offset'):
            publishing.upload_result(response(308, headers={'Range': 'bytes=0-99'}), 10)
        with self.assertRaisesRegex(publishing.PublishError, 'invalid resumable upload endpoint'):
            publishing.validate_session_url('https://external.example/upload/youtube/v3/videos')

    def test_general_and_upload_quota_limits_are_independent(self):
        with mock.patch.dict('os.environ', {'YOUTUBE_DAILY_QUOTA': '1', 'YOUTUBE_DAILY_UPLOAD_LIMIT': '2'}):
            publishing.charge(self.app, 1)
            publishing.charge(self.app, 1, bucket='uploads')
            publishing.charge(self.app, 1, bucket='uploads')
            with self.assertRaises(publishing.PublishError) as limit:
                publishing.charge(self.app, 1, bucket='uploads')
            self.assertTrue(limit.exception.quota)
            with self.assertRaises(publishing.PublishError):
                publishing.charge(self.app, 1)
