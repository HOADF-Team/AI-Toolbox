from __future__ import annotations

import hashlib
import unittest

from scripts.artifact_resolver import (
    ArtifactResolutionError,
    InMemoryArtifactResolver,
    ResolvedArtifact,
    verify_resolved_artifact,
)


class FixedResolver:
    def __init__(self, artifact: ResolvedArtifact) -> None:
        self.artifact = artifact

    def resolve(self, ref: str) -> ResolvedArtifact:
        return self.artifact


class InMemoryArtifactResolverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.resolver = InMemoryArtifactResolver(
            allowed_ref_prefixes=("artifact:",),
            max_size_bytes=32,
            allowed_media_types=frozenset({"application/json", "text/plain"}),
        )
        self.payload = b'{"ok":true}'
        self.resolver.put(
            "artifact:report-1",
            self.payload,
            media_type="application/json",
            storage_version="generation-1",
        )

    def binding(self) -> dict[str, object]:
        return {
            "ref": "artifact:report-1",
            "sha256": hashlib.sha256(self.payload).hexdigest(),
            "size_bytes": len(self.payload),
            "media_type": "application/json",
            "storage_version": "generation-1",
        }

    def test_resolve_returns_exact_registered_bytes(self) -> None:
        resolved = self.resolver.resolve("artifact:report-1")
        self.assertIs(resolved.data, self.payload)
        self.assertEqual(resolved.content_binding(), self.binding())

    def test_verify_returns_the_same_bytes_that_were_hashed(self) -> None:
        resolved = verify_resolved_artifact(self.resolver, self.binding())
        self.assertIs(resolved.data, self.payload)
        self.assertEqual(hashlib.sha256(resolved.data).hexdigest(), self.binding()["sha256"])

    def test_verify_rejects_substituted_bytes(self) -> None:
        wrong = {
            **self.binding(),
            "sha256": hashlib.sha256(b'{"ok":false}').hexdigest(),
        }
        with self.assertRaisesRegex(ArtifactResolutionError, "mismatch:sha256"):
            verify_resolved_artifact(self.resolver, wrong)

    def test_verify_rejects_subclass_that_can_override_content_binding(self) -> None:
        expected = self.binding()

        class ForgedBindingArtifact(ResolvedArtifact):
            def content_binding(self) -> dict[str, object]:
                return expected

        forged = ForgedBindingArtifact(
            "artifact:report-1",
            b'{"ok":false}',
            "application/json",
            "generation-1",
        )
        with self.assertRaisesRegex(
            ArtifactResolutionError, "resolver_returned_invalid_result"
        ):
            verify_resolved_artifact(FixedResolver(forged), expected)

    def test_verify_rejects_wrong_immutable_version(self) -> None:
        wrong = {**self.binding(), "storage_version": "generation-2"}
        with self.assertRaisesRegex(ArtifactResolutionError, "mismatch:storage_version"):
            verify_resolved_artifact(self.resolver, wrong)

    def test_verify_rejects_size_and_media_type_mismatch(self) -> None:
        with self.assertRaisesRegex(ArtifactResolutionError, "mismatch:size_bytes"):
            verify_resolved_artifact(self.resolver, {**self.binding(), "size_bytes": 1})
        with self.assertRaisesRegex(ArtifactResolutionError, "mismatch:media_type"):
            verify_resolved_artifact(self.resolver, {**self.binding(), "media_type": "text/plain"})

    def test_storage_version_may_be_omitted_from_profile(self) -> None:
        binding = self.binding()
        del binding["storage_version"]
        resolved = verify_resolved_artifact(self.resolver, binding)
        self.assertEqual(resolved.data, self.payload)

    def test_verify_rejects_mutable_bytearray_from_host_resolver(self) -> None:
        artifact = ResolvedArtifact(
            "artifact:report-1",
            bytearray(self.payload),  # type: ignore[arg-type]
            "application/json",
            "generation-1",
        )
        with self.assertRaisesRegex(ArtifactResolutionError, "immutable_bytes"):
            verify_resolved_artifact(FixedResolver(artifact), self.binding())

    def test_verify_rejects_mutable_storage_alias_from_host_resolver(self) -> None:
        artifact = ResolvedArtifact(
            "artifact:report-1", self.payload, "application/json", "latest"
        )
        with self.assertRaisesRegex(ArtifactResolutionError, "invalid_binding"):
            verify_resolved_artifact(FixedResolver(artifact), self.binding())

    def test_verify_rejects_invalid_media_type_from_host_resolver(self) -> None:
        artifact = ResolvedArtifact(
            "artifact:report-1", self.payload, "not-a-media-type", "generation-1"
        )
        with self.assertRaisesRegex(ArtifactResolutionError, "invalid_binding"):
            verify_resolved_artifact(FixedResolver(artifact), self.binding())

    def test_ref_cannot_be_overwritten(self) -> None:
        with self.assertRaisesRegex(ArtifactResolutionError, "already_registered"):
            self.resolver.put(
                "artifact:report-1", b"changed",
                media_type="application/json", storage_version="generation-2",
            )

    def test_rejects_refs_outside_allowlist(self) -> None:
        with self.assertRaisesRegex(ArtifactResolutionError, "allowlist"):
            self.resolver.resolve("https://example.invalid/object")

    def test_rejects_mutable_latest_version(self) -> None:
        with self.assertRaisesRegex(ArtifactResolutionError, "immutable_storage_version"):
            self.resolver.put(
                "artifact:mutable", b"x",
                media_type="text/plain", storage_version="latest",
            )

    def test_enforces_size_limit_before_registration(self) -> None:
        with self.assertRaisesRegex(ArtifactResolutionError, "size_limit"):
            self.resolver.put(
                "artifact:too-large", b"x" * 33,
                media_type="text/plain", storage_version="generation-1",
            )

    def test_enforces_media_type_allowlist(self) -> None:
        with self.assertRaisesRegex(ArtifactResolutionError, "media_type_not_allowed"):
            self.resolver.put(
                "artifact:html", b"<script>",
                media_type="text/html", storage_version="generation-1",
            )

    def test_rejects_non_bytes_payload(self) -> None:
        with self.assertRaisesRegex(ArtifactResolutionError, "must_be_bytes"):
            self.resolver.put(
                "artifact:mutable", bytearray(b"x"),  # type: ignore[arg-type]
                media_type="text/plain", storage_version="generation-1",
            )

    def test_ref_prefix_allowlist_is_snapshotted(self) -> None:
        prefixes = ["artifact:"]
        resolver = InMemoryArtifactResolver(allowed_ref_prefixes=prefixes)  # type: ignore[arg-type]
        prefixes.append("https://")
        with self.assertRaisesRegex(ArtifactResolutionError, "allowlist"):
            resolver.resolve("https://example.invalid/object")

    def test_media_type_allowlist_is_snapshotted(self) -> None:
        media_types = {"text/plain"}
        resolver = InMemoryArtifactResolver(
            allowed_ref_prefixes=("artifact:",),
            allowed_media_types=media_types,  # type: ignore[arg-type]
        )
        media_types.add("text/html")
        with self.assertRaisesRegex(ArtifactResolutionError, "media_type_not_allowed"):
            resolver.put(
                "artifact:html", b"<script>",
                media_type="text/html", storage_version="generation-1",
            )

    def test_rejects_string_as_ref_prefix_container(self) -> None:
        with self.assertRaisesRegex(ArtifactResolutionError, "allowlist_required"):
            InMemoryArtifactResolver(allowed_ref_prefixes="artifact:")  # type: ignore[arg-type]

    def test_rejects_string_as_media_type_container(self) -> None:
        with self.assertRaisesRegex(ArtifactResolutionError, "invalid_media_type_allowlist"):
            InMemoryArtifactResolver(
                allowed_ref_prefixes=("artifact:",),
                allowed_media_types="text/plain",  # type: ignore[arg-type]
            )


if __name__ == "__main__":
    unittest.main()
