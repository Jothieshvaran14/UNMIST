"""End-to-end deployment smoke test against a running Unmist stack.

Uses disposable data only: a fresh user, a synthetic image, and a personal
topic. Never point this at real user data.

Usage::

    python scripts/smoke_deployment.py --base-url http://localhost:18082
    python scripts/smoke_deployment.py --base-url http://localhost:18082 \
        --ready-url http://localhost:8000/readyz

The stack must be configured with a working OCR provider for the OCR and
segmentation checks. The Compose smoke override uses ``OCR_PROVIDER=fake``,
which is a deterministic test double refused in production.
"""

from __future__ import annotations

import argparse
import io
import secrets
import sys
import time
import uuid

import httpx

PASSWORD = "smoke-test-password-0123456789"


def _png_with_text_lines() -> bytes:
    """Synthetic page with ink bands, so the real line extractor finds text."""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (600, 420), "white")
    draw = ImageDraw.Draw(image)
    y = 40
    for _ in range(6):
        draw.rectangle((60, y, 540, y + 16), fill="black")
        y += 52
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class Smoke:
    def __init__(self, base_url: str, timeout: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.client = httpx.Client(
            base_url=self.base_url, timeout=timeout, follow_redirects=False
        )
        self.token: str | None = None
        self.email = f"smoke-{uuid.uuid4().hex}@example.com"
        self.document_id: str | None = None

    def headers(self) -> dict[str, str]:
        assert self.token is not None
        return {"Authorization": f"Bearer {self.token}"}

    def check(self, name: str, response: httpx.Response, expected: int | set[int]) -> dict:
        allowed = {expected} if isinstance(expected, int) else expected
        if response.status_code not in allowed:
            raise AssertionError(
                f"{name}: expected {sorted(allowed)}, got {response.status_code}: "
                f"{response.text[:500]}"
            )
        print(f"PASS  {name}")
        if response.content:
            try:
                return response.json()
            except ValueError:
                return {}
        return {}

    def wait_for(
        self,
        name: str,
        url: str,
        predicate,
        *,
        timeout_seconds: float = 180.0,
        interval_seconds: float = 1.0,
    ) -> dict:
        deadline = time.monotonic() + timeout_seconds
        last: dict = {}
        while time.monotonic() < deadline:
            response = self.client.get(url, headers=self.headers())
            if response.status_code == 404 and name.startswith("deletion"):
                print(f"PASS  {name}")
                return {"status": "deleted"}
            last = self.check(f"{name} (poll)", response, 200)
            if predicate(last):
                print(f"PASS  {name}")
                return last
            time.sleep(interval_seconds)
        raise AssertionError(f"{name}: timed out; last state: {last}")

    def run(self, ready_url: str | None) -> None:
        health = self.check(
            "health", self.client.get("/api/v1/health"), 200
        )
        assert health.get("status") == "ok"

        # nginx drops inherited headers from any location that sets its own.
        page = self.client.get("/")
        self.check("frontend page", page, 200)
        for header in ("Content-Security-Policy", "X-Frame-Options"):
            assert header in page.headers, f"the frontend page has no {header}"

        if ready_url:
            ready = self.client.get(ready_url, timeout=10)
            self.check("readiness", ready, 200)
            assert ready.json().get("status") == "ready"

        self.check(
            "unauthenticated request rejected",
            self.client.get("/api/v1/overview"),
            401,
        )

        self.check(
            "register",
            self.client.post(
                "/api/v1/auth/register",
                json={"email": self.email, "password": PASSWORD},
            ),
            201,
        )
        login = self.check(
            "login",
            self.client.post(
                "/api/v1/auth/login",
                json={"email": self.email, "password": PASSWORD},
            ),
            200,
        )
        self.token = login["access_token"]

        self.check("overview", self.client.get("/api/v1/overview", headers=self.headers()), 200)
        self.check("graph retrieval", self.client.get("/api/v1/graph", headers=self.headers()), 200)

        uploaded = self.check(
            "upload",
            self.client.post(
                "/api/v1/documents/uploads",
                headers=self.headers(),
                files={"file": ("smoke.png", _png_with_text_lines(), "image/png")},
            ),
            201,
        )
        self.document_id = uploaded["id"]
        document_url = f"/api/v1/documents/{self.document_id}"

        self.wait_for(
            "preprocessing",
            f"{document_url}/processing",
            lambda body: body.get("processing_state") in {"preprocessed", "failed"},
        )
        state = self.client.get(
            f"{document_url}/processing", headers=self.headers()
        ).json()
        assert state["processing_state"] == "preprocessed", state

        self.check(
            "OCR enqueue",
            self.client.post(f"{document_url}/ocr", headers=self.headers()),
            202,
        )
        ocr = self.wait_for(
            "OCR completion",
            f"{document_url}/processing",
            lambda body: body.get("processing_state")
            in {"completed", "review_required", "failed"},
        )
        assert ocr["processing_state"] in {"completed", "review_required"}, ocr
        regions = self.check(
            "OCR regions",
            self.client.get(f"{document_url}/regions", headers=self.headers()),
            200,
        )
        assert regions.get("total", 0) >= 1, regions

        self.check(
            "segmentation enqueue",
            self.client.post(f"{document_url}/segment", headers=self.headers()),
            202,
        )
        segmentation = self.wait_for(
            "segmentation completion",
            f"{document_url}/segmentation",
            lambda body: body.get("segmentation_status")
            in {"completed", "partial", "failed"},
        )
        assert segmentation["segmentation_status"] == "completed", segmentation
        assert segmentation["total_segments"] >= 1, segmentation
        self.check(
            "segments",
            self.client.get(f"{document_url}/segments", headers=self.headers()),
            200,
        )

        topic = self.check(
            "create topic",
            self.client.post(
                "/api/v1/topics",
                headers=self.headers(),
                json={"name": f"Smoke topic {secrets.token_hex(4)}"},
            ),
            201,
        )
        question = self.check(
            "create question",
            self.client.post(
                "/api/v1/questions",
                headers=self.headers(),
                json={
                    "topic_id": topic["id"],
                    "prompt": "Explain why the smoke test is deterministic.",
                    "question_type": "essay",
                },
            ),
            201,
        )
        self.check(
            "create rubric",
            self.client.post(
                f"/api/v1/questions/{question['id']}/rubrics",
                headers=self.headers(),
                json={
                    "criteria": [
                        {
                            "id": "analysis",
                            "description": "Explains the reasoning",
                            "max_points": 4.0,
                            "check": {
                                "kind": "prose_evidence",
                                "required_evidence": ["because"],
                            },
                            "partial_credit": False,
                            "acceptable_alternatives": [],
                        }
                    ]
                },
            ),
            201,
        )
        attempt = self.check(
            "start assessment",
            self.client.post(
                "/api/v1/assessments",
                headers=self.headers(),
                json={"question_id": question["id"]},
            ),
            201,
        )
        graded = self.check(
            "submit assessment",
            self.client.post(
                f"/api/v1/assessments/{attempt['id']}/submit",
                headers=self.headers(),
                json={
                    "response_text": "It is deterministic because every input is fixed."
                },
            ),
            200,
        )
        assert graded.get("criterion_results"), graded

        queue = self.check(
            "review queue",
            self.client.get("/api/v1/reviews?status=pending", headers=self.headers()),
            200,
        )
        assert queue.get("total", 0) >= 1, queue
        item = queue["items"][0]
        self.check(
            "resolve review",
            self.client.post(
                f"/api/v1/reviews/{item['id']}/resolve",
                headers=self.headers(),
                json={"decision": "accept", "expected_revision": 0},
            ),
            200,
        )

        self.check(
            "delete document",
            self.client.delete(document_url, headers=self.headers()),
            202,
        )
        self.wait_for(
            "deletion completes",
            f"{document_url}/processing",
            lambda body: body.get("processing_state") == "deleted",
            timeout_seconds=120,
        )
        self.check(
            "deleted document is not readable",
            self.client.get(document_url, headers=self.headers()),
            404,
        )

    def close(self) -> None:
        self.client.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Unmist deployment smoke test")
    parser.add_argument(
        "--base-url",
        default="http://localhost:8080",
        help="Public frontend origin (default: http://localhost:8080)",
    )
    parser.add_argument(
        "--ready-url",
        default=None,
        help="Optional direct readiness URL, e.g. http://localhost:8000/readyz",
    )
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args(argv)

    smoke = Smoke(args.base_url, args.timeout)
    try:
        smoke.run(args.ready_url)
    except Exception as exc:  # noqa: BLE001 - a smoke failure must be loud
        print(f"FAIL  {exc}", file=sys.stderr)
        return 1
    finally:
        smoke.close()
    print("SMOKE PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
