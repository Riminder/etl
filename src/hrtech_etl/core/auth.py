# hrtech_etl/core/auth.py
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional

import requests
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr


class BaseAuth(BaseModel, ABC):
    # keep secrets out of logs and validation errors
    model_config = ConfigDict(hide_input_in_errors=True)

    base_url: str
    extra_headers: Dict[str, str] = Field(default_factory=dict, repr=False)

    @abstractmethod
    def as_headers(self) -> Dict[str, str]:
        """
        Return the *auth-specific* HTTP headers (e.g. Authorization, X-API-Key, ...).
        """
        ...

    def build_headers(self, more: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        """
        Merge:
          - auth headers
          - static extra headers (passed at init)
          - per-request headers (more)
        """
        headers = dict(self.as_headers())
        headers.update(self.extra_headers)
        if more:
            headers.update(more)
        return headers

    def build_url(self, path: str) -> str:
        return f"{self.base_url.rstrip('/')}/{path.lstrip('/')}"


class ApiKeyAuth(BaseAuth):
    header_name: str
    api_key: str = Field(repr=False)

    def as_headers(self) -> Dict[str, str]:
        return {self.header_name: self.api_key}


class TokenAuth(BaseAuth):
    token: str = Field(repr=False)
    scheme: str = "Token"

    def as_headers(self) -> Dict[str, str]:
        return {"Authorization": f"{self.scheme} {self.token}"}


class BearerAuth(BaseAuth):
    token: str = Field(repr=False)

    def as_headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}


class OAuth1Auth(BaseAuth):
    client_key: str
    client_secret: str = Field(repr=False)
    resource_owner_key: str = Field(repr=False)
    resource_owner_secret: str = Field(repr=False)

    def as_headers(self) -> Dict[str, str]:
        # OAuth1 typically uses an Authorization header with a specific format.
        # Here we just return an empty dict as a placeholder.
        return {}


class OAuth2Auth(BaseAuth):
    client_id: str
    client_secret: str = Field(repr=False)
    token_url: str
    scope: Optional[str] = None
    _access_token: Optional[str] = PrivateAttr(default=None)

    def _fetch_access_token(self) -> str:
        data = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }
        if self.scope:
            data["scope"] = self.scope

        resp = requests.post(self.token_url, data=data)
        resp.raise_for_status()
        token_data = resp.json()
        return token_data["access_token"]

    def as_headers(self) -> Dict[str, str]:
        if not self._access_token:
            self._access_token = self._fetch_access_token()
        return {"Authorization": f"Bearer {self._access_token}"}


class LoginAuth(BaseAuth):
    username: str
    password: str = Field(repr=False)
    _session_token: Optional[str] = PrivateAttr(default=None)

    def _login(self) -> str:
        resp = requests.post(
            f"{self.base_url.rstrip('/')}/login",
            json={"username": self.username, "password": self.password},
        )
        resp.raise_for_status()
        data = resp.json()
        return data["session_token"]

    def as_headers(self) -> Dict[str, str]:
        if not self._session_token:
            self._session_token = self._login()
        return {"Authorization": f"Bearer {self._session_token}"}


class NoAuth(BaseAuth):
    def as_headers(self) -> Dict[str, str]:
        return {}


# Optional: you can add more specialized auth classes here (OAuth, etc.)


# -------- Registry + factory helper --------

_AUTH_KINDS: Dict[str, type[BaseAuth]] = {
    "api_key": ApiKeyAuth,
    "bearer": BearerAuth,
    "token": TokenAuth,
    "oauth1": OAuth1Auth,
    "oauth2": OAuth2Auth,
    "login": LoginAuth,
    "none": NoAuth,
}


def build_auth_from_payload(
    auth_payload: dict[str, Any],
    default_auth: BaseAuth,
) -> BaseAuth:
    """
    Build a concrete auth object from JSON payload.

    If 'auth_type' is present, we use it to select the subclass.
    Otherwise we fall back to the default_auth's class.
    """
    if not auth_payload:
        return default_auth

    auth_type = auth_payload.get("auth_type") or auth_payload.get("type")
    if auth_type:
        auth_cls = _AUTH_KINDS.get(auth_type)
        if auth_cls is None:
            raise ValueError(f"Unknown auth_type: {auth_type!r}")
    else:
        auth_cls = type(default_auth)

    # Pydantic v2
    return auth_cls.model_validate(auth_payload)


"""
auth = ApiKeyAuth(
    base_url="https://api.warehouse-a.example",
    header_name="X-API-Key",
    api_key="secret",
    extra_headers={
        "X-Tenant-ID": "tenant-123",
        "X-Correlation-ID": "my-corr-id",
    },
)

headers = auth.build_headers()
# or per-request:
headers = auth.build_headers({"X-Request-ID": "req-42"})

# Then in WarehouseAActions:

resp = requests.get(
    auth.build_url("/jobs"),
    headers=auth.build_headers(),   # or build_headers({...})
    params=params,
)

# Or with signature:
headers = auth.build_headers({
    "X-Signature": compute_signature(params),
})



"""
