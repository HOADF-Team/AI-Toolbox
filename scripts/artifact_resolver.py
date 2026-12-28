"""Host-supplied artifact resolution with byte-level content verification.

The resolver is an integration boundary, not a storage client. The in-memory
implementation is deterministic and intended for tests and local validation.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Protocol

from artifact_content_binding import (
    ArtifactContentBindingError,
    validate_content_binding,
)


class ArtifactResolutionError(ValueError):
    """Raised when an artifact cannot be safely resolved or verified."""


@dataclass(frozen=True)
class ResolvedArtifact:
    """Immutable resolution result; bytes are the exact payload to hand downstream."""

    ref: str
    data: bytes
    media_type: str
    storage_version: str

    def content_binding(self) -> dict[str, object]:
        """Compute binding metadata from this exact immutable byte sequence."""
        return {
            "ref": self.ref,
            "sha256": hashlib.sha256(self.data).hexdigest(),
            "size_bytes": len(self.data),
            "media_type": self.media_type,
            "storage_version": self.storage_version,
        }


class ArtifactResolver(Protocol):
    """Minimal host-supplied resolver contract."""

    def resolve(self, ref: str) -> ResolvedArtifact:
        """Return bytes and immutable-version metadata for an opaque reference."""


def verify_resolved_artifact(
    resolver: ArtifactResolver, expected_binding: object
) -> ResolvedArtifact:
    """Resolve, hash, and verify the exact bytes returned for downstream delivery.

    The caller must pass the returned object's data to the stage; it must
    not resolve the reference a second time or substitute a path/summary.
    """
    try:
        expected = validate_content_binding(expected_binding)
    except ArtifactContentBindingError as exc:
        raise ArtifactResolutionError(f"invalid_expected_binding:{exc}") from exc

    resolved = resolver.resolve(str(expected["ref"]))
    # Do not accept subclasses here: they can override content_binding() and
    # claim a digest that does not describe the bytes returned to the caller.
    if type(resolved) is not ResolvedArtifact:
        raise ArtifactResolutionError("resolver_returned_invalid_result")
    # A frozen dataclass does not freeze a mutable object stored in one of its
    # fields. Require exact bytes before hashing or exposing the payload.
    if type(resolved.data) is not bytes:
        raise ArtifactResolutionError("resolver_payload_must_be_immutable_bytes")

    try:
        actual = validate_content_binding(resolved.content_binding())
    except ArtifactContentBindingError as exc:
        raise ArtifactResolutionError(f"resolver_returned_invalid_binding:{exc}") from exc

    fields = ("ref", "sha256", "size_bytes", "media_type")
    for field in fields:
        if actual[field] != expected[field]:
            raise ArtifactResolutionError(f"content_binding_mismatch:{field}")
    # The resolver must always identify an immutable version, even when the
    # negotiated binding profile does not include that optional field.
    if "storage_version" in expected and (
        actual["storage_version"] != expected["storage_version"]
    ):
        raise ArtifactResolutionError("content_binding_mismatch:storage_version")
    return resolved


class InMemoryArtifactResolver:
    """Deterministic immutable resolver for tests; an object ref can be stored once."""

    def __init__(
        self,
        *,
        allowed_ref_prefixes: tuple[str, ...],
        max_size_bytes: int = 1_048_576,
        allowed_media_types: frozenset[str] | None = None,
    ) -> None:
        if isinstance(allowed_ref_prefixes, (str, bytes)):
            raise ArtifactResolutionError("resolver_allowlist_required")
        try:
            ref_prefixes = tuple(allowed_ref_prefixes)
        except TypeError as exc:
            raise ArtifactResolutionError("resolver_allowlist_required") from exc
        if (
            not ref_prefixes
            or any(not isinstance(prefix, str) or not prefix for prefix in ref_prefixes)
        ):
            raise ArtifactResolutionError("resolver_allowlist_required")

        if type(max_size_bytes) is not int or max_size_bytes < 0:
            raise ArtifactResolutionError("invalid_resolver_size_limit")

        if allowed_media_types is None:
            media_types = None
        else:
            if isinstance(allowed_media_types, (str, bytes)):
                raise ArtifactResolutionError("invalid_media_type_allowlist")
            try:
                media_types = frozenset(allowed_media_types)
            except TypeError as exc:
                raise ArtifactResolutionError("invalid_media_type_allowlist") from exc
            if any(not isinstance(media_type, str) for media_type in media_types):
                raise ArtifactResolutionError("invalid_media_type_allowlist")

        # Snapshot caller-owned configuration so later mutation cannot widen
        # this resolver's reference or media-type policy.
        self._allowed_ref_prefixes = ref_prefixes
        self._max_size_bytes = max_size_bytes
        self._allowed_media_types = media_types
        self._objects: dict[str, ResolvedArtifact] = {}

    def _check_ref(self, ref: str) -> None:
        if not isinstance(ref, str) or not ref or ref != ref.strip():
            raise ArtifactResolutionError("invalid_artifact_ref")
        if not any(ref.startswith(prefix) for prefix in self._allowed_ref_prefixes):
            raise ArtifactResolutionError("artifact_ref_outside_allowlist")

    def put(
        self, ref: str, data: bytes, *, media_type: str, storage_version: str
    ) -> ResolvedArtifact:
        """Register one immutable object. Replacing an existing ref is forbidden."""
        self._check_ref(ref)
        if ref in self._objects:
            raise ArtifactResolutionError("immutable_ref_already_registered")
        if type(data) is not bytes:
            raise ArtifactResolutionError("artifact_payload_must_be_bytes")
        if len(data) > self._max_size_bytes:
            raise ArtifactResolutionError("artifact_size_limit_exceeded")
        if self._allowed_media_types is not None and media_type not in self._allowed_media_types:
            raise ArtifactResolutionError("artifact_media_type_not_allowed")
        if (
            not isinstance(storage_version, str)
            or not storage_version
            or storage_version != storage_version.strip()
            or storage_version.casefold() == "latest"
        ):
            raise ArtifactResolutionError("immutable_storage_version_required")
        try:
            validate_content_binding({
                "ref": ref,
                "sha256": hashlib.sha256(data).hexdigest(),
                "size_bytes": len(data),
                "media_type": media_type,
                "storage_version": storage_version,
            })
        except ArtifactContentBindingError as exc:
            raise ArtifactResolutionError(f"invalid_artifact_metadata:{exc}") from exc
        artifact = ResolvedArtifact(ref, data, media_type, storage_version)
        self._objects[ref] = artifact
        return artifact

    def resolve(self, ref: str) -> ResolvedArtifact:
        """Resolve only allowlisted refs registered as immutable objects."""
        self._check_ref(ref)
        try:
            return self._objects[ref]
        except KeyError as exc:
            raise ArtifactResolutionError("artifact_not_found") from exc
