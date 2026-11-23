"""FCM HTTP v1 transport. Never log tokens, credentials or provider response bodies."""

import asyncio
import json
import time
from pathlib import Path

import httpx
import jwt


class PushFailure(Exception):
    def __init__(self, code, *, retryable=False, invalid_token=False):
        super().__init__(code)
        self.code = code
        self.retryable = retryable
        self.invalid_token = invalid_token


def compact(value, maximum):
    return value.encode("utf-8")[:maximum].decode("utf-8", errors="ignore")


def message_payload(token, notification):
    category = notification.category
    return {
        "message": {
            "fid": token,
            "notification": {
                "title": compact(notification.title, 100),
                "body": compact(notification.body, 400),
            },
            "data": {
                "notification_id": str(notification.id),
                "category": category,
                "route": "/notifications",
            },
            "android": {
                "priority": "HIGH" if category == "transactional" else "NORMAL",
                "ttl": "3600s" if category == "transactional" else "86400s",
                "notification": {
                    "channel_id": "quickbuddy_" + category,
                    "tag": str(notification.id),
                },
            },
            "apns": {
                "headers": {
                    "apns-push-type": "alert",
                    "apns-priority": "10",
                    "apns-expiration": str(
                        int(time.time()) + (3600 if category == "transactional" else 86400)
                    ),
                    "apns-collapse-id": str(notification.id),
                },
                "payload": {
                    "aps": {
                        "sound": "default",
                        "category": category,
                        "thread-id": category,
                        "alert": {
                            "title": compact(notification.title, 100),
                            "body": compact(notification.body, 400),
                        },
                    }
                },
            },
        }
    }


class FcmSender:
    def __init__(self, settings):
        self.project = settings.firebase_project_id
        self.account_path = settings.firebase_service_account_path
        self._access = None
        self._expires = 0
        self._lock = asyncio.Lock()

    async def _bearer(self, client):
        async with self._lock:
            if self._access and self._expires > time.time() + 60:
                return self._access
            try:
                account = json.loads(Path(self.account_path).read_text(encoding="utf-8"))
                if (
                    account.get("project_id") != self.project
                    or account.get("type") != "service_account"
                ):
                    raise ValueError("Invalid service-account project")
                instant = int(time.time())
                assertion = jwt.encode(
                    {
                        "iss": account["client_email"],
                        "scope": "https://www.googleapis.com/auth/firebase.messaging",
                        "aud": "https://oauth2.googleapis.com/token",
                        "iat": instant,
                        "exp": instant + 3600,
                    },
                    account["private_key"],
                    algorithm="RS256",
                )
                response = await client.post(
                    "https://oauth2.googleapis.com/token",
                    data={
                        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                        "assertion": assertion,
                    },
                )
                if response.status_code != 200:
                    raise PushFailure("provider_auth", retryable=True)
                payload = response.json()
                self._access = payload["access_token"]
                self._expires = time.time() + int(payload.get("expires_in", 3600))
                return self._access
            except (OSError, ValueError, KeyError, jwt.PyJWTError) as exc:
                raise PushFailure("provider_configuration") from exc

    async def send(self, token, notification):
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                bearer = await self._bearer(client)
                response = await client.post(
                    f"https://fcm.googleapis.com/v1/projects/{self.project}/messages:send",
                    headers={"Authorization": "Bearer " + bearer},
                    json=message_payload(token, notification),
                )
                if response.status_code == 200:
                    return response.json()["name"]
                if response.status_code == 401:
                    self._expires = 0
                try:
                    error = response.json().get("error", {})
                    codes = [
                        detail.get("errorCode")
                        for detail in error.get("details", [])
                        if detail.get("@type", "").endswith("FcmError")
                    ]
                except (ValueError, AttributeError):
                    codes = []
                if "UNREGISTERED" in codes:
                    raise PushFailure("unregistered", invalid_token=True)
                if "SENDER_ID_MISMATCH" in codes:
                    raise PushFailure("sender_mismatch")
                raise PushFailure(
                    "fcm_http_" + str(response.status_code),
                    retryable=response.status_code in (401, 429, 500, 502, 503, 504),
                )
        except httpx.HTTPError as exc:
            raise PushFailure("provider_network", retryable=True) from exc
