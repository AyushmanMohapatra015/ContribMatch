"""Signed anonymous sessions and bounded process-local request limits."""
from collections import deque
import hashlib
import hmac
import math
import re
import secrets
import sqlite3
import time
from threading import Lock
from urllib.parse import urlsplit

from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from contribmatch.database import connect

COOKIE = 'cm_session'
IDLE_SECONDS = 7*86400
MAX_SECONDS = 30*86400


class InvalidSession(ValueError):
    pass


class SessionStore:
    def __init__(self, path, secret, *, clock=time.time):
        self.path, self.secret, self.clock = path, secret.encode(), clock

    def sign(self, session_id):
        signature=hmac.new(self.secret,session_id.encode(),hashlib.sha256).hexdigest()
        return session_id+'.'+signature

    def resolve(self, cookie):
        session_id=None
        if cookie:
            if not re.fullmatch(r'[0-9a-f]{64}\.[0-9a-f]{64}',cookie):
                raise InvalidSession('Invalid or expired session')
            session_id=cookie[:64]
            if not hmac.compare_digest(cookie,self.sign(session_id)):
                raise InvalidSession('Invalid or expired session')
        now=self.clock()
        db=connect(self.path)
        try:
            with db:
                db.execute('DELETE FROM sessions WHERE expires_at<=? OR absolute_expires_at<=?',(now,now))
                if session_id:
                    row=db.execute('SELECT absolute_expires_at FROM sessions WHERE id=?',(session_id,)).fetchone()
                    if row is None:
                        raise InvalidSession('Invalid or expired session')
                    expiry=min(now+IDLE_SECONDS,row['absolute_expires_at'])
                    db.execute('UPDATE sessions SET last_seen_at=?,expires_at=? WHERE id=?',(now,expiry,session_id))
                else:
                    session_id=secrets.token_hex(32)
                    expiry=now+IDLE_SECONDS
                    db.execute('INSERT INTO sessions VALUES(?,?,?,?,?)',
                               (session_id,now,now,expiry,now+MAX_SECONDS))
            return session_id, max(1,math.ceil(expiry-now))
        finally:
            db.close()

    def prune(self):
        db=connect(self.path)
        try:
            with db:
                db.execute('DELETE FROM sessions WHERE expires_at<=? OR absolute_expires_at<=?',
                           (self.clock(),self.clock()))
        finally:
            db.close()

    def reset(self, session_id):
        db=connect(self.path)
        try:
            with db:
                db.execute('DELETE FROM sessions WHERE id=?',(session_id,))
        finally:
            db.close()


class RateLimiter:
    """Single-process limits, monotonic clock, bounded key count; ignores forwarded headers."""
    def __init__(self, *, clock=time.monotonic, max_keys=10000):
        self.clock, self.max_keys = clock,max_keys
        self.windows={}
        self.lock=Lock()

    def check(self, key, limit):
        now=self.clock()
        with self.lock:
            if key not in self.windows:
                self.windows={item:values for item,values in self.windows.items()
                              if values and values[-1]>now-60}
                if len(self.windows)>=self.max_keys:
                    return 60
                self.windows[key]=deque()
            window=self.windows[key]
            while window and window[0]<=now-60:
                window.popleft()
            if len(window)>=limit:
                return max(1,math.ceil(window[0]+60-now))
            window.append(now)
            return None


def session_id(request):
    return request.state.session_id


def group_for(path):
    if path in ('/api/v1/search', '/api/v1/workshops') or path.startswith('/api/v1/search/'):
        return 'search'
    if path in ('/api/v1/profiles', '/api/v1/session/reset', '/api/v1/contributions') or path.startswith(
        ('/api/v1/recommend/', '/api/v1/contributions/')
    ):
        return 'profile'
    if path=='/api/v1/agent/chat':
        return 'agent'
    return None


async def session_boundary(request, call_next):
    path=request.url.path
    group=group_for(path)
    if group is None:
        return await call_next(request)
    config=request.app.state.settings
    limit=getattr(config,f'rate_limit_{group}_rpm')
    # Uvicorn may normalize trusted proxy peers; arbitrary X-Forwarded-For is not read here.
    peer=request.client.host if request.client else 'unknown'
    retry=request.app.state.rate_limiter.check((peer,group),limit)
    if retry:
        return JSONResponse(status_code=429,content={'detail':'Request limit reached'},
                            headers={'Retry-After':str(retry),'Cache-Control':'no-store'})
    needs_session=group!='search'
    if needs_session and request.method not in ('GET','HEAD','OPTIONS'):
        origin=request.headers.get('origin')
        try:
            parsed=urlsplit(origin) if origin else None
            invalid_origin=bool(parsed and (parsed.scheme.lower()!=request.url.scheme.lower()
                or parsed.netloc.lower()!=request.url.netloc.lower() or parsed.username
                or parsed.path not in ('','/') or parsed.query or parsed.fragment))
        except ValueError:
            invalid_origin=True
        if (invalid_origin
                or request.headers.get('sec-fetch-site')=='cross-site'):
            return JSONResponse(status_code=403,content={'detail':'Cross-origin mutation refused'},
                                headers={'Cache-Control':'no-store'})
    if not needs_session:
        return await call_next(request)
    store=request.app.state.sessions
    try:
        owner,max_age=await run_in_threadpool(store.resolve,request.cookies.get(COOKIE))
    except InvalidSession:
        response=JSONResponse(status_code=401,content={'detail':'Invalid or expired session; retry to start a new session'},
                              headers={'Cache-Control':'no-store'})
        response.delete_cookie(COOKIE,path='/',secure=config.cookie_secure,httponly=True,samesite='lax')
        return response
    except sqlite3.Error:
        return JSONResponse(status_code=503,content={'detail':'Session storage unavailable'},
                            headers={'Cache-Control':'no-store'})
    request.state.session_id=owner
    response=await call_next(request)
    response.headers['Cache-Control']='no-store'
    if path=='/api/v1/session/reset' and response.status_code==204:
        response.delete_cookie(COOKIE,path='/',secure=config.cookie_secure,httponly=True,samesite='lax')
    else:
        response.set_cookie(COOKIE,store.sign(owner),max_age=max_age,httponly=True,
                            secure=config.cookie_secure,samesite='lax',path='/')
    return response
