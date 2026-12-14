"""If-Match derrière un proxy qui compresse : l'ETag suffixé désigne la même version."""

import re
from pathlib import Path

import pytest

from app.core.errors import AppError
from app.core.http import etag, require_if_match

DEPLOY = Path(__file__).resolve().parents[2] / "infra" / "deploy"


@pytest.mark.parametrize("value", ['"7"', 'W/"7"', '"7-zstd"', '"7-gzip"', 'W/"7-gzip"', '"7-br"', etag(7)])
def test_etag_compressed_by_proxy_keeps_version(value: str) -> None:
    assert require_if_match(value) == 7


@pytest.mark.parametrize(
    "value", ["7", '"7-"', '"7-autre"', '"7-zstd-gzip"', '"-zstd"', '"a-zstd"', '"7zstd"', "*", ""]
)
def test_other_formats_stay_refused(value: str) -> None:
    with pytest.raises(AppError) as exc:
        require_if_match(value)
    assert exc.value.code == "VALIDATION_ERROR"


@pytest.mark.parametrize("name", ["Caddyfile", "vps-proxy-minefleet.caddy"])
def test_deploy_proxies_never_compress_api(name: str) -> None:
    text = (DEPLOY / name).read_text(encoding="utf-8")
    assert "@hors_api not path /api/*" in text
    assert re.findall(r"^\s*encode\s+(\S+)", text, re.M) == ["@hors_api"]
