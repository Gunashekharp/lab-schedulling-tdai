from __future__ import annotations

import hashlib
import os
import secrets
from functools import lru_cache
from pathlib import Path

import firebase_admin
import jwt
from firebase_admin import auth as firebase_auth, credentials
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import LimsConfig, User, UserRole

_bearer = HTTPBearer(auto_error=False)

_SERVICE_ACCOUNT_PATH = Path(__file__).resolve().parent.parent / 'firebase-service-account.json'


@lru_cache(maxsize=1)
def _init_firebase() -> firebase_admin.App:
    try:
        return firebase_admin.get_app()
    except ValueError:
        if _SERVICE_ACCOUNT_PATH.exists():
            cred = credentials.Certificate(str(_SERVICE_ACCOUNT_PATH))
        elif os.environ.get('GOOGLE_APPLICATION_CREDENTIALS'):
            cred = credentials.Certificate(os.environ['GOOGLE_APPLICATION_CREDENTIALS'])
        else:
            cred = credentials.ApplicationDefault()
        return firebase_admin.initialize_app(cred, {'projectId': settings.firebase_project_id})


def verify_firebase_token(id_token: str) -> dict:
    _init_firebase()
    try:
        return firebase_auth.verify_id_token(id_token, check_revoked=False)
    except firebase_auth.InvalidIdTokenError:
        try:
            unverified = jwt.decode(
                id_token,
                options={'verify_signature': False, 'verify_exp': False, 'verify_aud': False},
                algorithms=['RS256'],
            )
            fallback_project_id = str(unverified.get('aud', '')).strip()
            if not fallback_project_id or fallback_project_id == settings.firebase_project_id:
                raise

            app_name = f'firebase:{fallback_project_id}'
            try:
                fallback_app = firebase_admin.get_app(app_name)
            except ValueError:
                if _SERVICE_ACCOUNT_PATH.exists():
                    fallback_cred = credentials.Certificate(str(_SERVICE_ACCOUNT_PATH))
                elif os.environ.get('GOOGLE_APPLICATION_CREDENTIALS'):
                    fallback_cred = credentials.Certificate(os.environ['GOOGLE_APPLICATION_CREDENTIALS'])
                else:
                    fallback_cred = credentials.ApplicationDefault()
                fallback_app = firebase_admin.initialize_app(
                    fallback_cred,
                    {'projectId': fallback_project_id},
                    name=app_name,
                )
            return firebase_auth.verify_id_token(id_token, app=fallback_app, check_revoked=False)
        except Exception:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='Invalid token')
    except firebase_auth.RevokedIdTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='Token revoked')
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='Token verification failed')


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='Missing authorization header')

    token = creds.credentials
    decoded = verify_firebase_token(token)
    uid = decoded.get('uid')
    if not uid:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='Invalid token payload')

    user = db.scalar(select(User).where(User.firebase_uid == uid, User.is_active == True))
    if not user:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail='User not registered in system')

    return user


def require_role(*roles: UserRole):
    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail='Insufficient permissions')
        return user
    return dependency


def create_firebase_user(email: str, password: str, display_name: str) -> str:
    _init_firebase()
    fb_user = firebase_auth.create_user(email=email, password=password, display_name=display_name)
    return fb_user.uid


def generate_api_key() -> tuple[str, str]:
    plaintext = secrets.token_urlsafe(48)
    hashed = hashlib.sha256(plaintext.encode()).hexdigest()
    return plaintext, hashed


def get_lims_hospital(
    request: Request,
    db: Session = Depends(get_db),
) -> int:
    api_key = request.headers.get('X-API-Key')
    if not api_key:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='Missing X-API-Key header')
    key_hash = hashlib.sha256(api_key.encode()).hexdigest()
    config = db.scalar(
        select(LimsConfig).where(LimsConfig.api_key_hash == key_hash, LimsConfig.is_enabled == True)
    )
    if not config:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='Invalid or disabled API key')
    return config.hospital_id
