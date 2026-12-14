"""S3-compatible object storage adapter.

Unit tests use botocore's Stubber so they run in CI without a network service.
The opt-in integration test runs against a real S3-compatible service (MinIO in
the Compose stack) when ``UNMIST_S3_TEST_ENDPOINT`` is set.
"""

from __future__ import annotations

import hashlib
import os
import uuid
from dataclasses import replace

import pytest
from app.config import load_settings
from app.errors import ConflictError, NotFoundError, ValidationError
from app.services.storage import ObjectStoreError, S3ObjectStore
from botocore.exceptions import ClientError
from botocore.stub import Stubber


def _s3_settings(**overrides):
    base = replace(
        load_settings(),
        storage_backend="s3",
        storage_s3_bucket="unmist-private",
        storage_s3_region="us-east-1",
        storage_s3_access_key_id="AKIAEXAMPLE",
        storage_s3_secret_access_key="example-secret",
        storage_s3_use_ssl=True,
        storage_s3_addressing_style="virtual",
        storage_s3_server_side_encryption="",
        storage_s3_kms_key_id="",
        storage_s3_max_attempts=1,
    )
    return replace(base, **overrides)


@pytest.fixture()
def store_and_stubber():
    store = S3ObjectStore(_s3_settings())
    stubber = Stubber(store.client)
    stubber.activate()
    try:
        yield store, stubber
    finally:
        stubber.deactivate()


def test_put_writes_immutably_with_integrity_metadata(store_and_stubber):
    store, stubber = store_and_stubber
    data = b"original bytes"
    digest = hashlib.sha256(data).hexdigest()
    stubber.add_client_error(
        "head_object",
        service_error_code="404",
        http_status_code=404,
        expected_params={"Bucket": "unmist-private", "Key": "documents/abc/original"},
    )
    stubber.add_response(
        "put_object",
        {},
        {
            "Bucket": "unmist-private",
            "Key": "documents/abc/original",
            "Body": data,
            "ContentType": "application/octet-stream",
            "Metadata": {"sha256": digest},
            "IfNoneMatch": "*",
        },
    )
    store.put("documents/abc/original", data, expected_hash=digest)
    stubber.assert_no_pending_responses()


def test_put_applies_server_side_encryption_when_configured():
    store = S3ObjectStore(
        _s3_settings(
            storage_s3_server_side_encryption="aws:kms",
            storage_s3_kms_key_id="arn:aws:kms:us-east-1:1:key/abc",
        )
    )
    kwargs = store._put_kwargs("documents/abc/original", b"x")
    assert kwargs["ServerSideEncryption"] == "aws:kms"
    assert kwargs["SSEKMSKeyId"] == "arn:aws:kms:us-east-1:1:key/abc"


def test_put_refuses_overwrite(store_and_stubber):
    store, stubber = store_and_stubber
    data = b"bytes"
    digest = hashlib.sha256(data).hexdigest()
    stubber.add_client_error(
        "head_object",
        service_error_code="404",
        http_status_code=404,
        expected_params={"Bucket": "unmist-private", "Key": "documents/abc/original"},
    )
    stubber.add_client_error(
        "put_object",
        service_error_code="PreconditionFailed",
        service_message="exists",
        http_status_code=412,
        expected_params={
            "Bucket": "unmist-private",
            "Key": "documents/abc/original",
            "Body": data,
            "ContentType": "application/octet-stream",
            "Metadata": {"sha256": digest},
            "IfNoneMatch": "*",
        },
    )
    with pytest.raises(ConflictError):
        store.put("documents/abc/original", data)


def test_put_refuses_existing_object_without_writing(store_and_stubber):
    store, stubber = store_and_stubber
    stubber.add_response(
        "head_object",
        {"ContentLength": 1},
        {"Bucket": "unmist-private", "Key": "documents/abc/original"},
    )
    with pytest.raises(ConflictError):
        store.put("documents/abc/original", b"new bytes")
    stubber.assert_no_pending_responses()


def test_put_rejects_hash_mismatch_before_network(store_and_stubber):
    store, stubber = store_and_stubber
    with pytest.raises(ObjectStoreError):
        store.put("documents/abc/original", b"bytes", expected_hash="0" * 64)
    stubber.assert_no_pending_responses()


def test_get_returns_bytes(store_and_stubber):
    store, stubber = store_and_stubber
    body = b"payload"

    class _Body:
        def read(self):
            return body

    stubber.add_response(
        "get_object",
        {"Body": _Body()},
        {"Bucket": "unmist-private", "Key": "documents/abc/original"},
    )
    assert store.get("documents/abc/original") == body


def test_get_missing_object_raises_not_found(store_and_stubber):
    store, stubber = store_and_stubber
    stubber.add_client_error(
        "get_object",
        service_error_code="NoSuchKey",
        http_status_code=404,
        expected_params={"Bucket": "unmist-private", "Key": "documents/abc/missing"},
    )
    with pytest.raises(NotFoundError):
        store.get("documents/abc/missing")


def test_exists_is_false_for_missing(store_and_stubber):
    store, stubber = store_and_stubber
    stubber.add_client_error(
        "head_object",
        service_error_code="404",
        http_status_code=404,
        expected_params={"Bucket": "unmist-private", "Key": "documents/abc/missing"},
    )
    assert store.exists("documents/abc/missing") is False


def test_stat_reports_stored_hash(store_and_stubber):
    store, stubber = store_and_stubber
    digest = hashlib.sha256(b"payload").hexdigest()
    stubber.add_response(
        "head_object",
        {"ContentLength": 7, "Metadata": {"sha256": digest}},
        {"Bucket": "unmist-private", "Key": "documents/abc/original"},
    )
    stat = store.stat("documents/abc/original")
    assert stat.size_bytes == 7
    assert stat.content_hash == digest


def test_delete_missing_object_raises_not_found(store_and_stubber):
    store, stubber = store_and_stubber
    stubber.add_client_error(
        "head_object",
        service_error_code="404",
        http_status_code=404,
        expected_params={"Bucket": "unmist-private", "Key": "documents/abc/missing"},
    )
    with pytest.raises(NotFoundError):
        store.delete("documents/abc/missing")


def test_delete_removes_object(store_and_stubber):
    store, stubber = store_and_stubber
    key = "documents/abc/original"
    stubber.add_response(
        "head_object", {}, {"Bucket": "unmist-private", "Key": key}
    )
    stubber.add_response(
        "delete_object", {}, {"Bucket": "unmist-private", "Key": key}
    )
    store.delete(key)
    stubber.assert_no_pending_responses()


def test_healthcheck_is_read_only(store_and_stubber):
    store, stubber = store_and_stubber
    stubber.add_response(
        "head_bucket", {}, {"Bucket": "unmist-private"}
    )
    store.healthcheck()
    stubber.assert_no_pending_responses()


@pytest.mark.parametrize(
    "key", ["../etc/passwd", "documents/../../x", "/absolute", "a//b", ""]
)
def test_unsafe_keys_rejected_before_network(store_and_stubber, key):
    store, _stubber = store_and_stubber
    with pytest.raises(ValidationError):
        store.put(key, b"x")


# --- opt-in integration test against a real S3-compatible service ----------


def _integration_settings():
    endpoint = os.environ.get("UNMIST_S3_TEST_ENDPOINT")
    if not endpoint:
        pytest.skip("Set UNMIST_S3_TEST_ENDPOINT to run the S3 integration test")
    bucket = os.environ.get("UNMIST_S3_TEST_BUCKET", "unmist-test")
    settings = _s3_settings(
        storage_s3_endpoint_url=endpoint,
        storage_s3_bucket=bucket,
        storage_s3_access_key_id=os.environ.get(
            "UNMIST_S3_TEST_ACCESS_KEY", "minioadmin"
        ),
        storage_s3_secret_access_key=os.environ.get(
            "UNMIST_S3_TEST_SECRET_KEY", "minioadmin"
        ),
        storage_s3_use_ssl=endpoint.startswith("https"),
        storage_s3_addressing_style="path",
        storage_s3_region=os.environ.get("UNMIST_S3_TEST_REGION", "us-east-1"),
        storage_s3_max_attempts=1,
        storage_s3_connect_timeout_seconds=5,
        storage_s3_read_timeout_seconds=10,
    )
    return settings


@pytest.mark.integration
def test_real_s3_round_trip_and_immutability():
    settings = _integration_settings()
    store = S3ObjectStore(settings)

    # Create the private bucket if the service has no init job.
    try:
        store.client.create_bucket(Bucket=settings.storage_s3_bucket)
    except ClientError as exc:
        code = (exc.response.get("Error") or {}).get("Code")
        if code not in {"BucketAlreadyOwnedByYou", "BucketAlreadyExists"}:
            raise

    store.healthcheck()
    key = f"integration/{uuid.uuid4().hex}/original"
    data = b"real round trip"
    digest = hashlib.sha256(data).hexdigest()
    store.put(key, data, expected_hash=digest)
    try:
        assert store.exists(key) is True
        assert store.get(key) == data
        assert store.get_verified(key, digest) == data
        stat = store.stat(key)
        assert stat.size_bytes == len(data)
        assert stat.content_hash == digest
        with pytest.raises(ConflictError):
            store.put(key, data, expected_hash=digest)
    finally:
        store.delete(key)
    assert store.exists(key) is False
    with pytest.raises(NotFoundError):
        store.delete(key)
