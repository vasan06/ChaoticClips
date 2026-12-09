"""Persistent, approval-first publishing via YouTube Data API v3."""

from base64 import urlsafe_b64encode
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
from threading import Event, Thread
from typing import Literal
from urllib.parse import urlencode, urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
import keyring
from pydantic import BaseModel, Field
import requests

API = 'https://www.googleapis.com/youtube/v3'
UPLOAD_API = 'https://www.googleapis.com/upload/youtube/v3'
OAUTH = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN = 'https://oauth2.googleapis.com/token'
REVOKE = 'https://oauth2.googleapis.com/revoke'
SERVICE = 'chaoticclips-ai-studio'
SCOPES = (
    'https://www.googleapis.com/auth/youtube.upload',
    'https://www.googleapis.com/auth/youtube.force-ssl',
)
TIMEOUT = (10, 50)
CHUNK = 8 * 1024 * 1024
MANUAL = [
    'Choose a Shorts cover frame in the YouTube mobile app.',
    'Configure thumbnail A/B testing, end screens, and Shorts related videos in YouTube Studio.',
    'Google may restrict uploads from an unaudited API project to private visibility.',
]


class PublishError(Exception):
    def __init__(self, message, *, transient=False, quota=False):
        super().__init__(message)
        self.transient = transient
        self.quota = quota


class UploadInput(BaseModel):
    job_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')
    approved: bool = False
    privacy: Literal['private', 'unlisted', 'public'] = 'private'
    publish_at: str | None = None
    timezone: str | None = None
    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    category_id: str | None = None
    made_for_kids: bool | None = None
    synthetic_content: bool | None = None
    thumbnail: Literal['A', 'B', 'C'] = 'A'


youtube_router = APIRouter(prefix='/api/youtube')


def now():
    return datetime.now(timezone.utc)


def quota_day():
    return now().astimezone(ZoneInfo('America/Los_Angeles')).date().isoformat()


def client_id():
    return os.getenv('YOUTUBE_CLIENT_ID', '')


def redirect_uri():
    return os.getenv('YOUTUBE_REDIRECT_URI', 'http://127.0.0.1:8765/api/youtube/callback')


def quota_limit(bucket='general'):
    variable, default = {
        'general': ('YOUTUBE_DAILY_QUOTA', '10000'),
        'uploads': ('YOUTUBE_DAILY_UPLOAD_LIMIT', '100'),
    }[bucket]
    try:
        return max(1, int(os.getenv(variable, default)))
    except ValueError:
        return int(default)


def read_key(name):
    try:
        return keyring.get_password(SERVICE, name)
    except keyring.errors.KeyringError:
        raise PublishError('The OS credential store is unavailable or locked.') from None


def write_key(name, value):
    try:
        keyring.set_password(SERVICE, name, value)
    except keyring.errors.KeyringError:
        raise PublishError('The OS credential store is unavailable or locked.') from None


def remove_key(name):
    try:
        keyring.delete_password(SERVICE, name)
    except keyring.errors.PasswordDeleteError:
        pass
    except keyring.errors.KeyringError:
        raise PublishError('The OS credential store is unavailable or locked.') from None


@contextmanager
def database(app):
    root = Path(app.state.studio_root)
    root.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(root / 'youtube.sqlite3', timeout=15)
    connection.row_factory = sqlite3.Row
    try:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS account (
                slot INTEGER PRIMARY KEY CHECK(slot = 1), channel_id TEXT NOT NULL,
                title TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS oauth_state (
                digest TEXT PRIMARY KEY, verifier TEXT NOT NULL, expires TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS quota (
                day TEXT PRIMARY KEY, units INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS upload_quota (
                day TEXT PRIMARY KEY, units INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS upload (
                id TEXT PRIMARY KEY, job_id TEXT NOT NULL, digest TEXT NOT NULL UNIQUE,
                channel_id TEXT, created_at TEXT NOT NULL, publish_at TEXT, privacy TEXT NOT NULL,
                state TEXT NOT NULL, metadata TEXT NOT NULL, thumbnail TEXT NOT NULL,
                remote_id TEXT, error TEXT, warnings TEXT NOT NULL DEFAULT '[]',
                attempts INTEGER NOT NULL DEFAULT 0, next_attempt TEXT NOT NULL,
                lease_until TEXT, confirmed_offset INTEGER NOT NULL DEFAULT 0,
                session_started INTEGER NOT NULL DEFAULT 0, extras_done TEXT NOT NULL DEFAULT '[]', format TEXT NOT NULL
            );
        """)
        with connection:
            fields = {field['name'] for field in connection.execute('PRAGMA table_info(upload)')}
            if 'session_started' not in fields:
                connection.execute('BEGIN IMMEDIATE')
                fields = {field['name'] for field in connection.execute('PRAGMA table_info(upload)')}
                if 'session_started' not in fields:
                    connection.execute('ALTER TABLE upload ADD COLUMN session_started INTEGER NOT NULL DEFAULT 0')
                connection.commit()
            yield connection
    finally:
        connection.close()


def request(method, url, **kwargs):
    try:
        return requests.request(method, url, timeout=TIMEOUT, allow_redirects=False, **kwargs)
    except requests.RequestException:
        raise PublishError('Google could not be reached. The operation can be retried.', transient=True) from None


def check(response, allowed=(200,)):
    if response.status_code in allowed:
        return response
    reasons = []
    try:
        payload = response.json()
        error = payload.get('error')
        if isinstance(error, dict):
            reasons = [item.get('reason', '') for item in error.get('errors', [])]
    except (ValueError, TypeError, AttributeError):
        pass
    quota = any(reason in {'quotaExceeded', 'dailyLimitExceeded'} for reason in reasons)
    transient = quota or response.status_code in {408, 429, 500, 502, 503, 504} or any(
        reason in {'rateLimitExceeded', 'userRateLimitExceeded'} for reason in reasons
    )
    detail = next((reason for reason in reasons if re.fullmatch(r'[A-Za-z0-9]{1,64}', reason)), '')
    suffix = f', {detail}' if detail else ''
    raise PublishError(f'Google API returned HTTP {response.status_code}{suffix}.', transient=transient, quota=quota)


def charge(app, units, *, bucket='general'):
    table = {'general': 'quota', 'uploads': 'upload_quota'}[bucket]
    day = quota_day()
    with database(app) as connection:
        connection.execute('BEGIN IMMEDIATE')
        row = connection.execute(f'SELECT units FROM {table} WHERE day=?', (day,)).fetchone()
        used = row['units'] if row else 0
        if used + units > quota_limit(bucket):
            raise PublishError('The local YouTube quota allowance has been reached.', transient=True, quota=True)
        connection.execute(
            f'INSERT INTO {table}(day, units) VALUES (?, ?) ON CONFLICT(day) DO UPDATE SET units=units+excluded.units',
            (day, units),
        )


def authorization_for(token):
    return {'Authorization': f'Bearer {token}'}


def google_access(channel_id):
    refresh = read_key(f'refresh:{channel_id}')
    secret = read_key('oauth-client-secret')
    if not client_id() or not secret or not refresh:
        raise PublishError('Connect your channel and configure the YouTube OAuth client first.')
    response = check(request('POST', TOKEN, data={
        'client_id': client_id(), 'client_secret': secret, 'refresh_token': refresh,
        'grant_type': 'refresh_token',
    }))
    data = response.json()
    if data.get('refresh_token'):
        write_key(f'refresh:{channel_id}', data['refresh_token'])
    return data['access_token']


def job_directory(app, job_id):
    root = (Path(app.state.studio_root) / 'jobs').resolve()
    directory = (root / job_id).resolve()
    if directory.parent != root or not directory.is_dir():
        raise PublishError('The studio job directory does not exist.')
    return directory


def video_path(directory):
    for filename in ('video.mp4', 'final.mp4'):
        path = directory / filename
        if path.is_file() and path.resolve().parent == directory and path.stat().st_size:
            return path
    raise PublishError('The job has no rendered MP4.')


def file_hash(path):
    digest = sha256()
    with path.open('rb') as source:
        for block in iter(lambda: source.read(CHUNK), b''):
            digest.update(block)
    return digest.hexdigest()


def utc_schedule(value, zone, privacy):
    if not value:
        return None
    if privacy != 'private':
        raise PublishError('YouTube requires private visibility for scheduled uploads.')
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            if not zone:
                raise PublishError('Supply an IANA timezone or include a UTC offset.')
            local = dt.replace(tzinfo=ZoneInfo(zone))
            other = local.replace(fold=1)
            normalized = local.astimezone(timezone.utc).astimezone(local.tzinfo)
            if normalized.replace(tzinfo=None) != dt or other.utcoffset() != local.utcoffset():
                raise PublishError('This local time is ambiguous or skipped. Include an explicit UTC offset.')
            dt = local
    except (ValueError, ZoneInfoNotFoundError):
        raise PublishError('Use an ISO 8601 publish time and a valid IANA timezone.') from None
    if dt <= now() + timedelta(minutes=2):
        raise PublishError('Choose a publish time at least two minutes in the future.')
    return dt.astimezone(timezone.utc).isoformat(timespec='seconds')


def read_json(path):
    if not path.is_file():
        return {}
    if path.resolve().parent != path.parent:
        raise PublishError('A publishing metadata file points outside the job directory.')
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (ValueError, OSError):
        raise PublishError(f'Could not read {path.name}.') from None
    if not isinstance(data, dict):
        raise PublishError(f'{path.name} must contain a JSON object.')
    return data


def text_value(value, field, max_length, *, required=False, byte_count=False):
    unit = 'UTF-8 bytes' if byte_count else 'characters'
    reason = f'Invalid YouTube {field} (maximum {max_length} {unit}, angle brackets are forbidden).'
    if not isinstance(value, str):
        raise PublishError(reason)
    size = len(value.encode('utf-8')) if byte_count else len(value)
    if (required and not value.strip()) or size > max_length or '<' in value or '>' in value:
        raise PublishError(reason)
    return value


def prepare_metadata(directory, entry, scheduled):
    brief = read_json(directory / 'brief.json')
    generated = read_json(directory / 'metadata.json')
    title = entry.title if entry.title is not None else generated.get('title') or brief.get('title') or directory.name
    description = entry.description if entry.description is not None else generated.get('description', '')
    tags = entry.tags if entry.tags is not None else generated.get('tags', [])
    category = str(entry.category_id or generated.get('category_id') or '27')
    if not category.isdecimal() or not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags):
        raise PublishError('Choose a YouTube category ID and supply tags as a list of strings.')
    normalized_tags = [text_value(tag.strip(), 'tag', 100, required=True) for tag in tags]
    tag_size = sum(len(tag) + (2 if ' ' in tag else 0) for tag in normalized_tags) + max(0, len(tags) - 1)
    if tag_size > 500:
        raise PublishError('YouTube tags exceed the 500 character total.')
    format_name = brief.get('format') or generated.get('format') or 'short'
    language = generated.get('language') or brief.get('language')
    default_language = {'bilingual': 'ta', 'ta': 'ta', 'en': 'en'}.get(language)
    snippet = {
        'title': text_value(title, 'title', 100, required=True), 'description': text_value(description, 'description', 5000, byte_count=True),
        'tags': normalized_tags, 'categoryId': category,
    }
    if default_language:
        snippet['defaultLanguage'] = default_language
        snippet['defaultAudioLanguage'] = default_language
    kids = entry.made_for_kids if entry.made_for_kids is not None else generated.get('made_for_kids')
    synthetic = entry.synthetic_content if entry.synthetic_content is not None else generated.get('synthetic_content')
    status = {'privacyStatus': entry.privacy}
    if entry.approved and (type(kids) is not bool or type(synthetic) is not bool):
        raise PublishError('Confirm made-for-kids and synthetic-content settings before uploading.')
    if type(kids) is bool:
        status['selfDeclaredMadeForKids'] = kids
    if type(synthetic) is bool:
        status['containsSyntheticMedia'] = synthetic
    if scheduled:
        status['publishAt'] = scheduled
    return {'snippet': snippet, 'status': status}, format_name


def queue_upload(app, entry):
    if not getattr(app.state, 'job_completed', lambda job_id: True)(entry.job_id):
        raise PublishError('Finish generating the studio job before submitting it for publishing.')
    directory = job_directory(app, entry.job_id)
    digest = file_hash(video_path(directory))
    publish_at = utc_schedule(entry.publish_at, entry.timezone, entry.privacy)
    metadata, format_name = prepare_metadata(directory, entry, publish_at)
    timestamp = now().isoformat()
    with database(app) as connection:
        connection.execute('BEGIN IMMEDIATE')
        account = connection.execute('SELECT channel_id FROM account WHERE slot=1').fetchone()
        if entry.approved and not account:
            raise PublishError('Connect a YouTube channel before approving an upload.')
        channel = account['channel_id'] if account else None
        existing = connection.execute('SELECT id, state, job_id FROM upload WHERE digest=?', (digest,)).fetchone()
        fields = (channel, publish_at, entry.privacy, json.dumps(metadata), entry.thumbnail, timestamp, format_name)
        if existing:
            if existing['state'] != 'awaiting_approval' or not entry.approved:
                return existing['id']
            if existing['job_id'] != entry.job_id:
                raise PublishError('The same video is already waiting for approval under another job.')
            connection.execute(
                """UPDATE upload SET channel_id=?, publish_at=?, privacy=?, metadata=?, thumbnail=?,
                   next_attempt=?, format=?, state='queued' WHERE id=?""",
                (*fields, existing['id']),
            )
            return existing['id']
        upload_id = secrets.token_hex(12)
        state = 'queued' if entry.approved else 'awaiting_approval'
        connection.execute(
            """INSERT INTO upload(channel_id,publish_at,privacy,metadata,thumbnail,next_attempt,format,
                             id,job_id,digest,created_at,state) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (*fields, upload_id, entry.job_id, digest, timestamp, state),
        )
        return upload_id


def enqueue_automatic(app, job_id, settings_dict):
    settings = dict(settings_dict)
    if type(settings.get('made_for_kids')) is not bool or type(settings.get('synthetic_content')) is not bool:
        raise PublishError('Automatic publishing requires explicit audience and synthetic-content settings.')
    return queue_upload(app, UploadInput(**(settings | {'job_id': job_id, 'approved': True})))


def enqueue_workflow_upload(
    app, job_id, *, publish_mode, publish_time=None, timezone=None, privacy='private',
    made_for_kids=None, synthetic_content=None,
):
    data = {
        'publish_at': publish_time, 'timezone': timezone, 'privacy': privacy,
        'made_for_kids': made_for_kids, 'synthetic_content': synthetic_content,
    }
    if publish_mode in {'automatic', 'auto'}:
        return enqueue_automatic(app, job_id, data)
    return queue_upload(app, UploadInput(job_id=job_id, **data))


def local_origin(request_obj):
    base = urlparse(str(request_obj.base_url))
    origin = request_obj.headers.get('origin')
    if origin:
        source = urlparse(origin)
        if (source.scheme, source.netloc) != (base.scheme, base.netloc):
            raise HTTPException(403, 'Use the studio interface from its own origin.')
    if base.hostname not in {'127.0.0.1', 'localhost', '::1', 'testserver'}:
        raise HTTPException(403, 'Publishing is available from the local studio UI only.')


def as_http(error):
    return HTTPException(503 if error.transient else 400, str(error))


@youtube_router.get('/status')
def status(request_obj: Request):
    local_origin(request_obj)
    with database(request_obj.app) as connection:
        account = connection.execute('SELECT channel_id, title FROM account WHERE slot=1').fetchone()
        row = connection.execute('SELECT units FROM quota WHERE day=?', (quota_day(),)).fetchone()
        uploads = connection.execute('SELECT units FROM upload_quota WHERE day=?', (quota_day(),)).fetchone()
    return {
        'configured': bool(client_id()), 'connected': bool(account),
        'channel': dict(account) if account else None, 'used_today': row['units'] if row else 0,
        'limit': quota_limit(), 'quota_date': quota_day(), 'manual_operations': MANUAL,
        'uploads_today': uploads['units'] if uploads else 0, 'uploads_limit': quota_limit('uploads'),
        'quota_source': 'Local estimates for this studio. Check Google Cloud Console for project-wide usage.',
    }


@youtube_router.get('/connect')
def connect(request_obj: Request):
    local_origin(request_obj)
    if not client_id():
        raise HTTPException(400, 'Configure YOUTUBE_CLIENT_ID first.')
    try:
        if not read_key('oauth-client-secret'):
            raise PublishError('Store the Google client secret in the OS credential store.')
    except PublishError as error:
        raise as_http(error) from None
    state = secrets.token_urlsafe(40)
    verifier = secrets.token_urlsafe(48)
    challenge = urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip('=')
    with database(request_obj.app) as connection:
        if connection.execute('SELECT 1 FROM account').fetchone():
            raise HTTPException(409, 'Disconnect the current channel before connecting another.')
        connection.execute('DELETE FROM oauth_state WHERE expires < ?', (now().isoformat(),))
        connection.execute('INSERT INTO oauth_state VALUES (?, ?, ?)', (
            sha256(state.encode()).hexdigest(), verifier, (now() + timedelta(minutes=10)).isoformat(),
        ))
    response = RedirectResponse(OAUTH + '?' + urlencode({
        'client_id': client_id(), 'redirect_uri': redirect_uri(), 'response_type': 'code',
        'scope': ' '.join(SCOPES), 'state': state, 'access_type': 'offline', 'prompt': 'consent select_account',
        'code_challenge': challenge, 'code_challenge_method': 'S256',
    }))
    response.set_cookie('chaoticclips_oauth_state', state, max_age=600, httponly=True, samesite='lax',
                        secure=redirect_uri().startswith('https:'), path=urlparse(redirect_uri()).path)
    return response


@youtube_router.get('/callback')
def callback(request_obj: Request, state: str = '', code: str = '', error: str = ''):
    local_origin(request_obj)
    cookie = request_obj.cookies.get('chaoticclips_oauth_state', '')
    if not code or error or not state or not secrets.compare_digest(state, cookie):
        raise HTTPException(400, 'Google authorization did not complete or its browser session expired.')
    digest = sha256(state.encode()).hexdigest()
    with database(request_obj.app) as connection:
        connection.execute('BEGIN IMMEDIATE')
        record = connection.execute('SELECT * FROM oauth_state WHERE digest=?', (digest,)).fetchone()
        connection.execute('DELETE FROM oauth_state WHERE digest=?', (digest,))
    if record is None or record['expires'] <= now().isoformat():
        raise HTTPException(400, 'This Google authorization request has expired.')
    try:
        token = check(request('POST', TOKEN, data={
            'code': code, 'client_id': client_id(), 'client_secret': read_key('oauth-client-secret'),
            'redirect_uri': redirect_uri(), 'grant_type': 'authorization_code', 'code_verifier': record['verifier'],
        })).json()
        if not token.get('refresh_token'):
            raise PublishError('Google did not return an offline refresh token. Reconnect with consent.')
        charge(request_obj.app, 1)
        channels = check(request('GET', API + '/channels', headers=authorization_for(token['access_token']),
                                 params={'part': 'id,snippet', 'mine': 'true', 'maxResults': 2})).json().get('items', [])
        if len(channels) != 1:
            raise PublishError('Authorize an account with exactly one selected YouTube channel.')
        channel = channels[0]
        with database(request_obj.app) as connection:
            connection.execute('BEGIN IMMEDIATE')
            if connection.execute('SELECT 1 FROM account').fetchone():
                raise PublishError('An active channel connection already exists.')
            write_key(f"refresh:{channel['id']}", token['refresh_token'])
            connection.execute('INSERT INTO account VALUES (1, ?, ?)', (channel['id'], channel['snippet']['title']))
    except PublishError as failure:
        raise as_http(failure) from None
    response = HTMLResponse('<p>YouTube connected. You can close this tab or <a href="../../">return to the studio</a>.</p>')
    response.delete_cookie('chaoticclips_oauth_state', path=urlparse(redirect_uri()).path)
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response


@youtube_router.post('/disconnect')
def disconnect(request_obj: Request):
    local_origin(request_obj)
    try:
        with database(request_obj.app) as connection:
            connection.execute('BEGIN IMMEDIATE')
            account = connection.execute('SELECT channel_id FROM account WHERE slot=1').fetchone()
            if not account:
                return {'connected': False}
            channel_id = account['channel_id']
            if connection.execute("SELECT 1 FROM upload WHERE state='uploading' AND lease_until>?", (now().isoformat(),)).fetchone():
                raise HTTPException(409, 'Wait for the active upload before disconnecting.')
            token = read_key(f'refresh:{channel_id}')
            if token:
                response = request('POST', REVOKE, data={'token': token})
                if response.status_code != 400:
                    check(response)
            remove_key(f'refresh:{channel_id}')
            connection.execute('DELETE FROM account')
    except PublishError as error:
        raise as_http(error) from None
    return {'connected': False}


@youtube_router.get('/uploads')
def list_uploads(request_obj: Request):
    local_origin(request_obj)
    with database(request_obj.app) as connection:
        rows = connection.execute("""
            SELECT id,job_id,created_at,publish_at,privacy,state,remote_id,error,warnings,confirmed_offset
            FROM upload ORDER BY created_at DESC LIMIT 500
        """).fetchall()
    return [dict(row) | {'warnings': json.loads(row['warnings'])} for row in rows]


@youtube_router.post('/uploads', status_code=202)
def create_upload(request_obj: Request, entry: UploadInput):
    local_origin(request_obj)
    try:
        return {'id': queue_upload(request_obj.app, entry)}
    except PublishError as error:
        raise as_http(error) from None


@youtube_router.post('/uploads/{upload_id}/retry')
def retry_upload(request_obj: Request, upload_id: str):
    local_origin(request_obj)
    with database(request_obj.app) as connection:
        result = connection.execute("""
            UPDATE upload SET state='queued', attempts=0, error=NULL, next_attempt=?, lease_until=NULL
            WHERE id=? AND state IN ('failed', 'retry_wait')
        """, (now().isoformat(), upload_id))
        if result.rowcount != 1:
            raise HTTPException(409, 'This upload cannot be retried in its current state.')
    return {'id': upload_id, 'state': 'queued'}


def claim_upload(app):
    timestamp = now().isoformat()
    with database(app) as connection:
        connection.execute('BEGIN IMMEDIATE')
        row = connection.execute("""
            SELECT u.* FROM upload u JOIN account a ON a.channel_id=u.channel_id
            WHERE (u.state IN ('queued', 'retry_wait') AND u.next_attempt <= ?)
               OR (u.state='uploading' AND u.lease_until < ?)
            ORDER BY u.created_at LIMIT 1
        """, (timestamp, timestamp)).fetchone()
        if row:
            connection.execute("""
                UPDATE upload SET state='uploading', lease_until=?, attempts=attempts+1 WHERE id=?
            """, ((now() + timedelta(minutes=5)).isoformat(), row['id']))
        return dict(row) if row else None


def save_progress(app, upload_id, **fields):
    fields['lease_until'] = (now() + timedelta(minutes=5)).isoformat()
    names = ','.join(f'{field}=?' for field in fields)
    with database(app) as connection:
        connection.execute(f'UPDATE upload SET {names} WHERE id=?', (*fields.values(), upload_id))


def stopped(app, shutdown):
    emergency = getattr(app.state, 'emergency_stopped', lambda: False)
    return shutdown.is_set() or emergency()


def ensure_running(app, shutdown):
    if stopped(app, shutdown):
        raise PublishError('Publishing is paused by the studio stop control.', transient=True)


def validate_session_url(url):
    address = urlparse(url or '')
    if address.scheme != 'https' or address.hostname not in {'www.googleapis.com', 'youtube.googleapis.com'} or address.port not in (None, 443):
        raise PublishError('Google returned an invalid resumable upload endpoint.')
    if address.username or address.password or address.path != '/upload/youtube/v3/videos':
        raise PublishError('Google returned an invalid resumable upload endpoint.')
    return url


def upload_result(response, size):
    if response.status_code in (404, 410):
        raise PublishError(
            'The resumable upload session expired. Check YouTube Studio for a completed upload before starting over.'
        )
    check(response, (200, 201, 308))
    if response.status_code == 308:
        header = response.headers.get('Range')
        if not header:
            return None, 0
        match = re.fullmatch(r'bytes=0-(\d+)', header)
        if not match or int(match[1]) >= size:
            raise PublishError('Google returned an invalid resumable upload offset.')
        return None, int(match[1]) + 1
    video_id = response.json().get('id')
    if not video_id:
        raise PublishError('Google did not return a video ID. Check YouTube Studio before repeating this operation.')
    return video_id, size


def transfer_video(app, row, path, auth, shutdown):
    upload_id = row['id']
    key = f'upload-session:{upload_id}'
    size = path.stat().st_size
    if size > 256 * 1024 ** 3:
        raise PublishError('YouTube uploads are limited to 256 GiB.')
    url = read_key(key)
    offset = 0
    if url:
        if not row['session_started']:
            save_progress(app, upload_id, session_started=1)
        ensure_running(app, shutdown)
        response = request('PUT', validate_session_url(url), headers={
            **auth, 'Content-Length': '0', 'Content-Range': f'bytes */{size}',
        }, data=b'')
        remote_id, offset = upload_result(response, size)
        if remote_id:
            save_progress(app, upload_id, remote_id=remote_id, confirmed_offset=offset)
            remove_key(key)
            return remote_id
    else:
        if row['session_started'] or row['confirmed_offset']:
            raise PublishError('The upload session key is missing. Check YouTube Studio before starting over.')
        if row['publish_at'] and datetime.fromisoformat(row['publish_at']) <= now():
            raise PublishError('The publish time has passed. Choose a new time in YouTube Studio.')
        ensure_running(app, shutdown)
        charge(app, 1, bucket='uploads')
        response = check(request('POST', UPLOAD_API + '/videos', headers={
            **auth, 'X-Upload-Content-Length': str(size), 'X-Upload-Content-Type': 'video/mp4',
        }, params={'uploadType': 'resumable', 'part': 'snippet,status'}, json=json.loads(row['metadata'])),
            (200, 201))
        url = validate_session_url(response.headers.get('Location'))
        write_key(key, url)
        save_progress(app, upload_id, session_started=1)
    with path.open('rb') as source:
        while offset < size:
            ensure_running(app, shutdown)
            source.seek(offset)
            data = source.read(CHUNK)
            if not data:
                raise PublishError('The rendered video changed during upload.')
            end = offset + len(data) - 1
            if end >= size:
                raise PublishError('The rendered video changed during upload.')
            response = request('PUT', url, headers={
                **auth, 'Content-Type': 'video/mp4', 'Content-Length': str(len(data)),
                'Content-Range': f'bytes {offset}-{end}/{size}',
            }, data=data)
            remote_id, confirmed = upload_result(response, size)
            if confirmed <= offset or confirmed > end + 1:
                raise PublishError('Google did not confirm the requested byte range.', transient=True)
            save_progress(app, upload_id, remote_id=remote_id, confirmed_offset=confirmed)
            offset = confirmed
            if remote_id:
                remove_key(key)
                return remote_id
    raise PublishError('Google has not confirmed the uploaded video ID.', transient=True)


def api_path(directory, name):
    path = directory / name
    return path if path.is_file() and path.resolve().parent == directory else None


def attach_assets(app, row, directory, video_id, auth, shutdown):
    done = set(json.loads(row['extras_done']))
    warnings = json.loads(row['warnings'])

    def finish(asset, warning=None):
        done.add(asset)
        if warning:
            warnings.append(warning)
        save_progress(app, row['id'], extras_done=json.dumps(sorted(done)), warnings=json.dumps(warnings))

    for filename in sorted(directory.glob('captions_*.srt')):
        match = re.fullmatch(r'captions_([A-Za-z]{2,3}(?:-[A-Za-z]{2})?)\.srt', filename.name)
        if not match or not api_path(directory, filename.name) or filename.name in done:
            continue
        ensure_running(app, shutdown)
        language = match[1]
        try:
            charge(app, 400)
            boundary = f'chaoticclips_{secrets.token_hex(12)}'
            snippet = json.dumps({'snippet': {
                'videoId': video_id, 'language': language, 'name': f'ChaoticClips {language}', 'isDraft': False,
            }}).encode()
            payload = (f'--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n'.encode()
                       + snippet + f'\r\n--{boundary}\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
                       + filename.read_bytes() + f'\r\n--{boundary}--\r\n'.encode())
            check(request('POST', UPLOAD_API + '/captions', headers={
                **auth, 'Content-Type': f'multipart/related; boundary={boundary}',
            }, params={'part': 'snippet', 'uploadType': 'multipart'}, data=payload), (200, 201))
            finish(filename.name)
        except PublishError as error:
            if 'captionExists' in str(error):
                finish(filename.name)
            elif error.transient:
                raise
            else:
                finish(filename.name, f'Upload {filename.name} in YouTube Studio. {error}')
    if 'thumbnail' in done:
        return warnings
    if row['format'] in {'short', 'shorts'}:
        finish('thumbnail', MANUAL[0])
        return warnings
    thumbnail = api_path(directory, f"thumbnail_{row['thumbnail']}.png")
    if thumbnail is None or thumbnail.stat().st_size >= 2_000_000:
        finish('thumbnail', 'The selected thumbnail is missing or exceeds 2 MB. Set it in YouTube Studio.')
        return warnings
    ensure_running(app, shutdown)
    try:
        charge(app, 50)
        check(request('POST', UPLOAD_API + '/thumbnails/set', headers={
            **auth, 'Content-Type': 'image/png',
        }, params={'videoId': video_id, 'uploadType': 'media'}, data=thumbnail.read_bytes()))
        finish('thumbnail')
    except PublishError as error:
        if error.transient:
            raise
        finish('thumbnail', f'Set the thumbnail in YouTube Studio. {error}')
    return warnings


def apply_upload(app, row, shutdown):
    ensure_running(app, shutdown)
    directory = job_directory(app, row['job_id'])
    token = google_access(row['channel_id'])
    auth = authorization_for(token)
    remote_id = row['remote_id']
    if not remote_id:
        path = video_path(directory)
        if file_hash(path) != row['digest']:
            raise PublishError('The video changed after approval. Approve the new render separately.')
        remote_id = transfer_video(app, row, path, auth, shutdown)
    warnings = attach_assets(app, row, directory, remote_id, auth, shutdown)
    if row['publish_at'] or row['privacy'] != 'private':
        ensure_running(app, shutdown)
        charge(app, 1)
        statuses = check(request('GET', API + '/videos', headers=auth,
                                 params={'id': remote_id, 'part': 'status'})).json().get('items', [])
        if not statuses:
            warnings.append('Verify visibility and schedule in YouTube Studio.')
        else:
            remote = statuses[0].get('status', {})
            actual = remote.get('privacyStatus')
            published = actual == 'public' and row['publish_at']
            missing_schedule = row['publish_at'] and not (remote.get('publishAt') or published)
            if (not row['publish_at'] and actual != row['privacy']) or missing_schedule:
                warnings.append('Google applied different visibility or schedule settings. Verify the video in YouTube Studio.')
    save_progress(app, row['id'], state='completed_with_warnings' if warnings else 'completed',
                  error=None, remote_id=remote_id, warnings=json.dumps(warnings))


def upload_failed(app, row, error, shutdown):
    retry = error.transient and (row['attempts'] < 8 or stopped(app, shutdown) or error.quota)
    delay = min(1800, 15 * 2 ** min(row['attempts'], 7))
    retry_at = now() + timedelta(seconds=delay)
    if error.quota:
        pacific = ZoneInfo('America/Los_Angeles')
        tomorrow = now().astimezone(pacific).date() + timedelta(days=1)
        retry_at = datetime.combine(tomorrow, datetime.min.time(), pacific).astimezone(timezone.utc)
    save_progress(app, row['id'], state='retry_wait' if retry else 'failed', error=str(error),
                  next_attempt=retry_at.isoformat())


def process_next_upload(app, shutdown):
    if stopped(app, shutdown):
        return False
    row = claim_upload(app)
    if row is None:
        return False
    try:
        apply_upload(app, row, shutdown)
    except PublishError as error:
        upload_failed(app, row, error, shutdown)
    except (ValueError, KeyError, OSError):
        upload_failed(app, row, PublishError('An upload file or Google response could not be processed.'), shutdown)
    return True


def start_youtube_worker(app):
    shutdown = Event()

    def loop():
        while not shutdown.is_set():
            try:
                if process_next_upload(app, shutdown):
                    continue
            except sqlite3.Error:
                # A locked or briefly unavailable drive can recover without losing the queue.
                pass
            shutdown.wait(3)

    Thread(target=loop, name='youtube-upload-worker', daemon=True).start()
    return shutdown
