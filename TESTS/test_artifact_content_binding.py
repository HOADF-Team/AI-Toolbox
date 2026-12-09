from __future__ import annotations

import copy
import unittest

from scripts.artifact_content_binding import (
    ArtifactContentBindingError,
    validate_content_binding,
    validate_content_binding_pair,
)


class ArtifactContentBindingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.binding = {
            "ref": "artifact:report-001",
            "sha256": "a" * 64,
            "size_bytes": 17,
            "media_type": "application/json",
        }

    def assert_invalid(self, binding, error: str) -> None:
        with self.assertRaisesRegex(ArtifactContentBindingError, error):
            validate_content_binding(binding)

    def test_valid_minimal_binding(self) -> None:
        self.assertEqual(validate_content_binding(self.binding), self.binding)

    def test_valid_versioned_storage_binding(self) -> None:
        binding = {**self.binding, "storage_version": "generation-42"}
        self.assertEqual(validate_content_binding(binding), binding)

    def test_rejects_non_object(self) -> None:
        self.assert_invalid([], "must_be_object")

    def test_rejects_missing_field(self) -> None:
        binding = copy.deepcopy(self.binding)
        del binding["sha256"]
        self.assert_invalid(binding, "missing_fields")

    def test_rejects_unexpected_field(self) -> None:
        binding = {**self.binding, "immutable": True}
        self.assert_invalid(binding, "unexpected_fields")

    def test_rejects_non_string_object_keys(self) -> None:
        binding = {**self.binding, 1: "unexpected"}
        self.assert_invalid(binding, "object_keys_must_be_strings")

    def test_rejects_empty_or_whitespace_padded_reference(self) -> None:
        self.assert_invalid({**self.binding, "ref": ""}, "invalid_ref")
        self.assert_invalid({**self.binding, "ref": "  "}, "invalid_ref")
        self.assert_invalid({**self.binding, "ref": " artifact:report-001"}, "invalid_ref")

    def test_rejects_uppercase_or_malformed_digest(self) -> None:
        self.assert_invalid({**self.binding, "sha256": "A" * 64}, "invalid_sha256")
        self.assert_invalid({**self.binding, "sha256": "f" * 63}, "invalid_sha256")

    def test_rejects_boolean_size(self) -> None:
        self.assert_invalid({**self.binding, "size_bytes": True}, "invalid_size_bytes")

    def test_rejects_negative_or_non_integer_size(self) -> None:
        self.assert_invalid({**self.binding, "size_bytes": -1}, "invalid_size_bytes")
        self.assert_invalid({**self.binding, "size_bytes": 1.5}, "invalid_size_bytes")

    def test_accepts_zero_size(self) -> None:
        self.assertEqual(
            validate_content_binding({**self.binding, "size_bytes": 0})["size_bytes"],
            0,
        )

    def test_accepts_registered_mime_token_characters(self) -> None:
        binding = {**self.binding, "media_type": "application/vnd.example+json"}
        self.assertEqual(validate_content_binding(binding), binding)

    def test_rejects_invalid_media_type(self) -> None:
        self.assert_invalid({**self.binding, "media_type": ""}, "invalid_media_type")
        self.assert_invalid({**self.binding, "media_type": "application"}, "invalid_media_type")
        self.assert_invalid({**self.binding, "media_type": "Application/JSON"}, "invalid_media_type")

    def test_rejects_empty_or_mutable_storage_version(self) -> None:
        self.assert_invalid(
            {**self.binding, "storage_version": " "}, "invalid_storage_version"
        )
        self.assert_invalid(
            {**self.binding, "storage_version": " latest "},
            "invalid_storage_version",
        )
        self.assert_invalid(
            {**self.binding, "storage_version": "latest"},
            "mutable_storage_version",
        )

    def test_rejects_unsupported_profile_version(self) -> None:
        with self.assertRaisesRegex(ArtifactContentBindingError, "unsupported"):
            validate_content_binding(self.binding, version="2")

    def test_matching_pair_passes(self) -> None:
        self.assertEqual(
            validate_content_binding_pair(self.binding, self.binding)["status"],
            "passed",
        )

    def test_pair_rejects_reference_substitution(self) -> None:
        incoming = {**self.binding, "ref": "artifact:other"}
        with self.assertRaisesRegex(ArtifactContentBindingError, "mismatch:ref"):
            validate_content_binding_pair(self.binding, incoming)

    def test_pair_rejects_digest_size_media_and_version_mismatch(self) -> None:
        output = {**self.binding, "storage_version": "generation-42"}
        variants = [
            {**self.binding, "storage_version": "generation-42", "sha256": "b" * 64},
            {**self.binding, "storage_version": "generation-42", "size_bytes": 18},
            {**self.binding, "storage_version": "generation-42", "media_type": "text/plain"},
            {**self.binding, "storage_version": "generation-43"},
        ]
        for incoming in variants:
            with self.subTest(incoming=incoming):
                with self.assertRaisesRegex(ArtifactContentBindingError, "mismatch"):
                    validate_content_binding_pair(output, incoming)


if __name__ == "__main__":
    unittest.main()
