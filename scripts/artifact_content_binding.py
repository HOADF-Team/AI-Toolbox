"""Structural validation for versioned artifact content-binding metadata.

This module deliberately does not resolve references or claim that storage is
immutable. A trusted host resolver must compute the digest and byte length from
the exact bytes subsequently delivered to the stage.
"""
from __future__ import annotations

import re
from typing import Any

CONTENT_BINDING_VERSION = "1"
_REQUIRED_FIELDS = {"ref", "sha256", "size_bytes", "media_type"}
_OPTIONAL_FIELDS = {"storage_version"}
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_MIME_TOKEN = r"[a-z0-9!#$%&'*+.^_`|~-]+"
_MIME_TYPE = re.compile(rf"^{_MIME_TOKEN}/{_MIME_TOKEN}$")


class ArtifactContentBindingError(ValueError):
    """Raised when content-binding metadata violates the v1 structural contract."""


def validate_content_binding(
    binding: Any, *, version: str = CONTENT_BINDING_VERSION
) -> dict[str, Any]:
    """Validate one content-binding record and return a shallow copy.

    storage_version is optional because content-addressed resolvers need not
    expose a separate object generation. Resolver policy must independently
    establish that ref cannot resolve to different bytes over time.
    """
    if version != CONTENT_BINDING_VERSION:
        raise ArtifactContentBindingError("unsupported_content_binding_version")
    if not isinstance(binding, dict):
        raise ArtifactContentBindingError("content_binding_must_be_object")

    if any(not isinstance(key, str) for key in binding):
        raise ArtifactContentBindingError("content_binding_object_keys_must_be_strings")

    keys = set(binding)
    missing = _REQUIRED_FIELDS - keys
    unexpected = keys - _REQUIRED_FIELDS - _OPTIONAL_FIELDS
    if missing:
        raise ArtifactContentBindingError(
            "content_binding_missing_fields:" + ",".join(sorted(missing))
        )
    if unexpected:
        raise ArtifactContentBindingError(
            "content_binding_unexpected_fields:" + ",".join(sorted(unexpected))
        )

    ref = binding["ref"]
    if not isinstance(ref, str) or not ref or ref != ref.strip():
        raise ArtifactContentBindingError("content_binding_invalid_ref")

    digest = binding["sha256"]
    if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
        raise ArtifactContentBindingError("content_binding_invalid_sha256")

    size = binding["size_bytes"]
    if type(size) is not int or size < 0:
        raise ArtifactContentBindingError("content_binding_invalid_size_bytes")

    media_type = binding["media_type"]
    if not isinstance(media_type, str) or not _MIME_TYPE.fullmatch(media_type):
        raise ArtifactContentBindingError("content_binding_invalid_media_type")

    if "storage_version" in binding:
        storage_version = binding["storage_version"]
        if (
            not isinstance(storage_version, str)
            or not storage_version
            or storage_version != storage_version.strip()
        ):
            raise ArtifactContentBindingError("content_binding_invalid_storage_version")
        if storage_version.casefold() == "latest":
            raise ArtifactContentBindingError("content_binding_mutable_storage_version")

    return dict(binding)


def validate_content_binding_pair(
    output_binding: Any,
    input_binding: Any,
    *,
    version: str = CONTENT_BINDING_VERSION,
) -> dict[str, Any]:
    """Validate output/input binding structure and equality for a linear handoff.

    This compares declarations only. It does not resolve either reference or
    prove that a downstream stage received the verified bytes.
    """
    output = validate_content_binding(output_binding, version=version)
    incoming = validate_content_binding(input_binding, version=version)
    for field in ("ref", "sha256", "size_bytes", "media_type", "storage_version"):
        if output.get(field) != incoming.get(field):
            raise ArtifactContentBindingError(
                "content_binding_mismatch:" + field
            )
    return {"status": "passed", "binding": output}
