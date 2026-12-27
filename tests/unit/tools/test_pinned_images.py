"""Every external image a Dockerfile builds from has a version and a digest (#523)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
_DOCKERFILES = ("_docker/docker.Dockerfile", "deploy/aws-lambda/Dockerfile")
_PINNED = re.compile(r"\S+:[\w][\w.-]*@sha256:[0-9a-f]{64}")
# Built from this repository, and passed in by whoever builds the Lambda image.
_OWN_IMAGE = "${APP_IMAGE}"


@pytest.mark.parametrize("dockerfile", _DOCKERFILES)
def test_external_images_are_pinned(dockerfile: str) -> None:
    text = (_ROOT / dockerfile).read_text()
    stages = re.findall(r"^FROM\s+\S+\s+AS\s+(\S+)", text, re.M | re.I)
    images = re.findall(r"^FROM\s+(?:--platform=\S+\s+)?(\S+)", text, re.M | re.I)
    images += re.findall(r"^COPY\s+--from=(\S+)", text, re.M | re.I)

    external = [image for image in images if image not in (*stages, _OWN_IMAGE)]
    assert external
    assert [image for image in external if not _PINNED.fullmatch(image)] == []
    assert not [image for image in external if ":latest@" in image]
