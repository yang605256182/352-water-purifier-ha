"""Signature regression tests for the Aliyun API Gateway."""

from __future__ import annotations

from datetime import UTC, datetime

from custom_components.water_352.api import build_gateway_headers

_CONTENT_TYPE = "application/octet-stream; charset=utf-8"
_ACCEPT = "application/json; charset=utf-8"
_NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def _headers(**overrides):
    kwargs = {
        "path": "/thing/properties/get",
        "query": {"x-ca-request-id": "req-1"},
        "body": b'{"a":1}',
        "content_type": _CONTENT_TYPE,
        "now": _NOW,
        "nonce": "nonce",
    }
    kwargs.update(overrides)
    return build_gateway_headers(**kwargs)


def test_known_signature_vector() -> None:
    headers = _headers()

    assert headers["date"] == "Fri, 02 Jan 2026 03:04:05 GMT"
    assert headers["x-ca-timestamp"] == "1767323045000"
    assert headers["content-md5"] == "u2y1xo30ZSlByvZSo2by2A=="
    assert headers["x-ca-signature"] == "W95ygJsXBq3T3Z0jV7a+sDV4MAk="
    assert headers["x-ca-signature-headers"] == (
        "x-ca-key,x-ca-nonce,x-ca-timestamp"
    )
    assert headers["x-ca-key"] == "27554844"
    assert headers["X-Ca-Signature-Method"] == "HmacSHA1"


def test_signature_changes_with_body_and_query() -> None:
    base = _headers()
    other_body = _headers(body=b'{"a":2}')
    other_query = _headers(query={"x-ca-request-id": "req-2"})

    assert base["x-ca-signature"] != other_body["x-ca-signature"]
    assert base["x-ca-signature"] != other_query["x-ca-signature"]


def test_query_is_signed_in_raw_decoded_form() -> None:
    raw_space = _headers(query={"q": "x y"})
    encoded_space = _headers(query={"q": "x%20y"})

    assert raw_space["x-ca-signature"] != encoded_space["x-ca-signature"]


def test_empty_body_has_no_content_md5() -> None:
    headers = _headers(body=None)

    assert "content-md5" not in headers
    assert headers["x-ca-signature"]
    assert headers["x-ca-signature"] != _headers()["x-ca-signature"]
