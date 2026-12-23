import pytest
import requests
from pydantic import ValidationError

from hrtech_etl.core.auth import (
    ApiKeyAuth,
    BearerAuth,
    LoginAuth,
    NoAuth,
    OAuth1Auth,
    OAuth2Auth,
    TokenAuth,
    build_auth_from_payload,
)

URL = "https://dummy"


@pytest.mark.parametrize(
    "auth, headers",
    [
        (ApiKeyAuth(base_url=URL, header_name="X-Key", api_key="k"), {"X-Key": "k"}),
        (TokenAuth(base_url=URL, token="t"), {"Authorization": "Token t"}),
        (BearerAuth(base_url=URL, token="t"), {"Authorization": "Bearer t"}),
        (NoAuth(base_url=URL), {}),
    ],
)
def test_static_auth_headers(auth, headers):
    assert auth.build_headers() == headers


def test_extra_headers_are_merged_in_order():
    auth = NoAuth(base_url=URL, extra_headers={"A": "static", "B": "static"})

    assert auth.build_headers({"B": "request"}) == {"A": "static", "B": "request"}


def test_build_url_joins_with_a_single_slash():
    assert NoAuth(base_url="https://dummy/v1/").build_url("/jobs") == (
        "https://dummy/v1/jobs"
    )


def fake_post(monkeypatch, body: bytes):
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        response = requests.Response()
        response.status_code = 200
        response._content = body
        return response

    monkeypatch.setattr(requests, "post", post)
    return calls


def test_oauth2_fetches_its_token_once(monkeypatch):
    calls = fake_post(monkeypatch, b'{"access_token": "abc"}')
    auth = OAuth2Auth(
        base_url=URL,
        client_id="id",
        client_secret="secret",
        token_url="https://dummy/token",
        scope="read",
    )

    assert auth.build_headers() == {"Authorization": "Bearer abc"}
    assert auth.build_headers() == {"Authorization": "Bearer abc"}
    assert len(calls) == 1
    url, kwargs = calls[0]
    assert url == "https://dummy/token"
    assert kwargs["data"]["scope"] == "read"


def test_login_auth_logs_in_once(monkeypatch):
    calls = fake_post(monkeypatch, b'{"session_token": "abc"}')
    auth = LoginAuth(base_url="https://dummy/", username="u", password="p")

    assert auth.build_headers() == {"Authorization": "Bearer abc"}
    assert auth.build_headers() == {"Authorization": "Bearer abc"}
    assert calls == [
        ("https://dummy/login", {"json": {"username": "u", "password": "p"}})
    ]


def test_build_auth_keeps_the_default_without_payload():
    default = NoAuth(base_url=URL)

    assert build_auth_from_payload({}, default) is default


def test_build_auth_uses_the_default_class_without_auth_type():
    default = BearerAuth(base_url=URL, token="old")
    auth = build_auth_from_payload({"base_url": URL, "token": "new"}, default)

    assert auth == BearerAuth(base_url=URL, token="new")


def test_build_auth_rejects_unknown_types():
    with pytest.raises(ValueError, match="Unknown auth_type"):
        build_auth_from_payload({"auth_type": "magic"}, NoAuth(base_url=URL))


@pytest.mark.parametrize(
    "auth_cls, fields, secrets",
    [
        (ApiKeyAuth, {"header_name": "X-Key"}, ["api_key"]),
        (TokenAuth, {}, ["token"]),
        (BearerAuth, {}, ["token"]),
        (
            OAuth1Auth,
            {"client_key": "id"},
            ["client_secret", "resource_owner_key", "resource_owner_secret"],
        ),
        (OAuth2Auth, {"client_id": "id", "token_url": URL}, ["client_secret"]),
        (LoginAuth, {"username": "u"}, ["password"]),
    ],
)
def test_secrets_are_not_printed(auth_cls, fields, secrets):
    payload = {
        **fields,
        **{name: "hidden" for name in secrets},
        "extra_headers": {"X-Other-Key": "hidden"},
    }

    assert "hidden" not in repr(auth_cls(base_url=URL, **payload))
    with pytest.raises(ValidationError) as error:
        auth_cls(**payload)
    assert "hidden" not in str(error.value)
