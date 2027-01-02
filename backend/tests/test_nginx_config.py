"""Static checks on the production nginx configuration."""

from __future__ import annotations

import re
from pathlib import Path

NGINX_CONF = Path(__file__).resolve().parents[2] / "docker" / "nginx.conf"


def test_no_location_drops_the_server_level_security_headers():
    """nginx inherits ``add_header`` only when a block declares none of its own.

    A single ``add_header`` inside a ``location`` therefore silently removes the
    CSP, ``X-Frame-Options`` and every other server-level header from it.
    """
    config = re.sub(r"#.*", "", NGINX_CONF.read_text(encoding="utf-8"))
    locations = re.findall(r"location\s+([^{]+?)\s*\{([^}]*)\}", config)
    assert {name for name, _ in locations} >= {"/", "/assets/", "/api/"}
    offenders = [name for name, body in locations if "add_header" in body]
    assert offenders == []
