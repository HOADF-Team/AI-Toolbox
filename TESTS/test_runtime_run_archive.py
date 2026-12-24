from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from safe_archive_io import SafeFileError, read_regular_file, write_regular_file  # noqa: E402
from runtime_run_archive import (  # noqa: E402
    RuntimeArchiveError,
    create_runtime_archive,
    verify_runtime_archive,
)


class RuntimeRunArchiveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "report.json").write_text('{"status":"synthetic"}\n', encoding="utf-8")
        (self.source / "stage.json").write_text('{"stage":"stage-a"}\n', encoding="utf-8")
        self.destination = self.root / "archive"
        self.metadata = {
            "run_id": "run-fixture-001",
            "workflow_id": "workflow-fixture",
            "stage_ids": ["stage-a"],
            "skill_ids": ["fixture-skill"],
            "personal_ai_library_revision": "a" * 40,
            "ai_toolbox_revision": "b" * 40,
            "created_at": "2026-11-28T12:00:00Z",
            "run_status": "completed",
            "verification_policy": {
                "require_trusted_timestamps": True,
                "require_registry_history": True,
            },
        }
        self.files = {
            "report/runtime-report.json": "report.json",
            "stages/000-stage-a/artifact.json": "stage.json",
        }

    def tearDown(self) -> None:
        self.temp.cleanup()

    def create(self) -> dict:
        return create_runtime_archive(
            self.source, self.destination, self.metadata, self.files
        )

    def test_archive_directory_replacement_with_symlink_is_rejected(self) -> None:
        import runtime_run_archive

        scan_root = self.root / "scan-root"
        nested = scan_root / "nested"
        nested.mkdir(parents=True)
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "outside.txt").write_text("outside", encoding="utf-8")
        original_open = runtime_run_archive._open_archive_directory
        swapped = False

        def swap_before_open(path, flags, *, dir_fd=None):
            nonlocal swapped
            if path == "nested" and dir_fd is not None and not swapped:
                nested.rename(scan_root / "nested-original")
                nested.symlink_to(outside, target_is_directory=True)
                swapped = True
            return original_open(path, flags, dir_fd=dir_fd)

        with patch(
            "runtime_run_archive._open_archive_directory",
            side_effect=swap_before_open,
        ):
            with self.assertRaisesRegex(
                RuntimeArchiveError, "archive_tree_unavailable"
            ):
                runtime_run_archive._archive_files(scan_root)
        self.assertTrue(swapped)

    def test_archive_root_rejects_symlinked_parent_component(self) -> None:
        import runtime_run_archive

        outside = self.root / "outside-root"
        nested = outside / "nested"
        nested.mkdir(parents=True)
        (nested / "report.json").write_text("outside", encoding="utf-8")
        alias = self.root / "root-alias"
        try:
            alias.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable on this platform")

        with self.assertRaisesRegex(
            RuntimeArchiveError, "archive_tree_unavailable"
        ):
            runtime_run_archive._archive_files(alias / "nested")

    def test_verify_rejects_archive_path_with_symlinked_parent_component(self) -> None:
        self.create()
        alias = self.root / "archive-parent-alias"
        try:
            alias.symlink_to(self.root, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable on this platform")

        with self.assertRaisesRegex(
            RuntimeArchiveError, "archive_tree_unavailable"
        ):
            verify_runtime_archive(alias / self.destination.name)

    def test_export_does_not_create_destination_parent_through_symlink(self) -> None:
        outside = self.root / "outside-parent"
        outside.mkdir()
        alias = self.root / "destination-alias"
        try:
            alias.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable on this platform")
        destination = alias / "new-parent" / "archive"
        with self.assertRaisesRegex(
            RuntimeArchiveError, "archive_destination_parent_unavailable_or_unsafe"
        ):
            create_runtime_archive(
                self.source, destination, self.metadata, self.files
            )
        self.assertFalse((outside / "new-parent").exists())
    def test_export_rejects_symlinked_destination_parent(self) -> None:
        outside = self.root / "outside-existing-parent"
        outside.mkdir()
        alias = self.root / "destination-parent-alias"
        try:
            alias.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable on this platform")
        destination = alias / "archive"
        with self.assertRaisesRegex(
            RuntimeArchiveError, "archive_destination_parent_unavailable_or_unsafe"
        ):
            create_runtime_archive(
                self.source, destination, self.metadata, self.files
            )
        self.assertEqual(list(outside.iterdir()), [])

    @unittest.skipUnless(sys.platform == "linux", "Linux directory permission semantics are required")
    def test_shared_writable_destination_parent_without_sticky_bit_is_rejected(self) -> None:
        shared_parent = self.root / "shared-parent"
        shared_parent.mkdir()
        os.chmod(shared_parent, 0o777)
        destination = shared_parent / "archive"

        with self.assertRaisesRegex(
            RuntimeArchiveError, "archive_destination_parent_shared_writable"
        ):
            create_runtime_archive(
                self.source, destination, self.metadata, self.files
            )
        self.assertEqual(list(shared_parent.iterdir()), [])

    @unittest.skipUnless(sys.platform == "linux", "Linux sticky-bit semantics are required")
    def test_sticky_shared_destination_parent_is_accepted(self) -> None:
        shared_parent = self.root / "sticky-parent"
        shared_parent.mkdir()
        os.chmod(shared_parent, 0o1777)
        destination = shared_parent / "archive"

        report = create_runtime_archive(
            self.source, destination, self.metadata, self.files
        )

        self.assertEqual(report["status"], "archive_integrity_verified")
        self.assertTrue((destination / "MANIFEST.json").is_file())

    @unittest.skipUnless(sys.platform == "linux", "Linux directory ownership semantics are required")
    def test_sticky_shared_destination_parent_with_untrusted_owner_is_rejected(self) -> None:
        import runtime_run_archive

        shared_parent = self.root / "untrusted-sticky-parent"
        shared_parent.mkdir()
        os.chmod(shared_parent, 0o1777)
        parent_fd = os.open(shared_parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            actual = os.fstat(parent_fd)
            values = list(actual)
            untrusted_uid = 12345
            if untrusted_uid in {os.geteuid(), 0}:
                untrusted_uid = 12346
            values[4] = untrusted_uid
            untrusted_stat = os.stat_result(values)
            with patch("runtime_run_archive.os.fstat", return_value=untrusted_stat):
                with self.assertRaisesRegex(
                    RuntimeArchiveError, "archive_destination_parent_shared_writable"
                ):
                    runtime_run_archive._validate_destination_parent_permissions(parent_fd)
        finally:
            os.close(parent_fd)

    def test_create_and_verify_archive(self) -> None:
        report = self.create()
        self.assertEqual(report["status"], "archive_integrity_verified")
        self.assertEqual(report["file_count"], 3)
        self.assertEqual(report["run_id"], "run-fixture-001")
        self.assertEqual(report["verification_scope"], "file_integrity_only")

    def test_create_prechecks_archive_directory_count(self) -> None:
        with patch("runtime_run_archive.MAX_ARCHIVE_DIRECTORIES", 1):
            with self.assertRaisesRegex(
                RuntimeArchiveError, "archive_directory_count_limit_exceeded"
            ):
                self.create()
        self.assertFalse(self.destination.exists())

    def test_create_rejects_excessive_stage_metadata_count(self) -> None:
        metadata = dict(self.metadata)
        metadata["stage_ids"] = ["stage-a", "stage-b", "stage-c"]
        metadata["skill_ids"] = ["skill-a", "skill-b", "skill-c"]
        with patch("runtime_run_archive.MAX_ARCHIVE_FILES", 2):
            with self.assertRaisesRegex(
                RuntimeArchiveError, "archive_stage_count_limit_exceeded"
            ):
                create_runtime_archive(
                    self.source, self.destination, metadata, self.files
                )
        self.assertFalse(self.destination.exists())

    def test_create_enforces_archive_file_count_limit(self) -> None:
        import runtime_run_archive

        with patch("runtime_run_archive.MAX_ARCHIVE_FILES", 2):
            with self.assertRaisesRegex(
                RuntimeArchiveError, "archive_file_count_limit_exceeded"
            ):
                self.create()
        self.assertFalse(self.destination.exists())

    def test_create_enforces_aggregate_archive_size_limit(self) -> None:
        import runtime_run_archive

        metadata_bytes = runtime_run_archive._json_bytes({
            "archive_format": runtime_run_archive.ARCHIVE_FORMAT,
            "archive_version": runtime_run_archive.ARCHIVE_VERSION,
            **self.metadata,
        })
        with patch(
            "runtime_run_archive.MAX_ARCHIVE_TOTAL_BYTES", len(metadata_bytes) + 1
        ):
            with self.assertRaisesRegex(
                RuntimeArchiveError, "archive_total_size_limit_exceeded"
            ):
                self.create()
        self.assertFalse(self.destination.exists())

    def test_verify_rejects_manifest_entry_count_over_limit(self) -> None:
        import runtime_run_archive

        create_runtime_archive(
            self.source, self.destination, self.metadata,
            {"report/runtime-report.json": "report.json"},
        )
        manifest_path = self.destination / "MANIFEST.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["entries"].append(dict(manifest["entries"][0]))
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with patch("runtime_run_archive.MAX_ARCHIVE_FILES", 2):
            with self.assertRaisesRegex(
                RuntimeArchiveError, "archive_file_count_limit_exceeded"
            ):
                verify_runtime_archive(self.destination)

    def test_verify_enforces_archive_file_count_limit(self) -> None:
        import runtime_run_archive

        self.create()
        with patch("runtime_run_archive.MAX_ARCHIVE_FILES", 2):
            with self.assertRaisesRegex(
                RuntimeArchiveError, "archive_file_count_limit_exceeded"
            ):
                verify_runtime_archive(self.destination)

    def test_verify_rejects_excessive_aggregate_json_bytes_before_payload_parsing(self) -> None:
        import runtime_run_archive

        self.create()
        original_loader = runtime_run_archive.loads_strict
        with (
            patch("runtime_run_archive.MAX_ARCHIVE_JSON_BYTES", 0),
            patch("runtime_run_archive.loads_strict", wraps=original_loader) as json_loader,
        ):
            with self.assertRaisesRegex(
                RuntimeArchiveError, "archive_json_size_limit_exceeded"
            ):
                verify_runtime_archive(self.destination)
        # Only the bounded manifest has been parsed; archive.json and other
        # JSON payloads are rejected before their parser is invoked.
        self.assertEqual(json_loader.call_count, 1)

    def test_verify_enforces_aggregate_archive_size_limit(self) -> None:
        import runtime_run_archive

        self.create()
        total_size = sum(
            path.stat().st_size
            for path in self.destination.rglob("*")
            if path.is_file()
        )
        with patch("runtime_run_archive.MAX_ARCHIVE_TOTAL_BYTES", total_size - 1):
            with self.assertRaisesRegex(
                RuntimeArchiveError, "archive_total_size_limit_exceeded"
            ):
                verify_runtime_archive(self.destination)

    def test_create_rejects_unhashable_run_status_without_crashing(self) -> None:
        for invalid_status in ([], {}):
            with self.subTest(run_status=invalid_status):
                metadata = dict(self.metadata)
                metadata["run_status"] = invalid_status
                with self.assertRaisesRegex(RuntimeArchiveError, "invalid_run_status"):
                    create_runtime_archive(
                        self.source, self.destination, metadata, self.files
                    )
                self.assertFalse(self.destination.exists())

    def test_create_rejects_missing_or_blank_run_id(self) -> None:
        for invalid_run_id in ("", "   ", None, 123):
            with self.subTest(run_id=invalid_run_id):
                metadata = dict(self.metadata)
                metadata["run_id"] = invalid_run_id
                with self.assertRaisesRegex(RuntimeArchiveError, "archive_run_id_required"):
                    create_runtime_archive(
                        self.source, self.destination, metadata, self.files
                    )

    def test_verify_rejects_blank_run_id_even_with_rebuilt_manifest(self) -> None:
        import hashlib

        self.create()
        metadata_path = self.destination / "archive.json"
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        metadata["run_id"] = " "
        metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
        manifest_path = self.destination / "MANIFEST.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entry = next(item for item in manifest["entries"] if item["path"] == "archive.json")
        data = metadata_path.read_bytes()
        entry["size"] = len(data)
        entry["sha256"] = hashlib.sha256(data).hexdigest()
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeArchiveError, "archive_run_id_required"):
            verify_runtime_archive(self.destination)

    def test_manifest_is_deterministically_sorted(self) -> None:
        self.create()
        manifest = json.loads((self.destination / "MANIFEST.json").read_text(encoding="utf-8"))
        paths = [entry["path"] for entry in manifest["entries"]]
        self.assertEqual(paths, sorted(paths))
        self.assertEqual(paths, [
            "archive.json",
            "report/runtime-report.json",
            "stages/000-stage-a/artifact.json",
        ])

    def test_tampered_file_is_rejected(self) -> None:
        self.create()
        target = self.destination / "report/runtime-report.json"
        target.write_text("tampered", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeArchiveError, "size_mismatch|digest_mismatch"):
            verify_runtime_archive(self.destination)

    def test_unlisted_file_is_rejected(self) -> None:
        self.create()
        (self.destination / "unexpected.txt").write_text("extra", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeArchiveError, "file_set_mismatch"):
            verify_runtime_archive(self.destination)

    def test_missing_file_is_rejected(self) -> None:
        self.create()
        (self.destination / "stages/000-stage-a/artifact.json").unlink()
        with self.assertRaisesRegex(RuntimeArchiveError, "file_set_mismatch"):
            verify_runtime_archive(self.destination)

    def test_symlink_in_source_is_rejected(self) -> None:
        outside = self.root / "outside.txt"
        outside.write_text("outside", encoding="utf-8")
        link = self.source / "linked.txt"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable on this platform")
        files = dict(self.files)
        files["evidence/linked.txt"] = "linked.txt"
        with self.assertRaisesRegex(RuntimeArchiveError, "source_file_unavailable_or_unsafe"):
            create_runtime_archive(self.source, self.destination, self.metadata, files)

    def test_read_regular_file_rejects_hard_link_when_policy_requires_it(self) -> None:
        outside = self.root / "outside-report.json"
        outside.write_bytes((self.source / "report.json").read_bytes())
        linked = self.source / "linked-report.json"
        try:
            os.link(outside, linked)
        except (OSError, NotImplementedError):
            self.skipTest("hard links are unavailable on this filesystem")

        with self.assertRaisesRegex(SafeFileError, "hard_link_not_allowed"):
            read_regular_file(
                self.source, "linked-report.json", require_single_link=True
            )
        # The default reader remains compatible for non-archive callers.
        self.assertEqual(read_regular_file(self.source, "linked-report.json"), outside.read_bytes())

    def test_create_rejects_hard_linked_source_file(self) -> None:
        outside = self.root / "outside-source.json"
        outside.write_bytes((self.source / "report.json").read_bytes())
        linked = self.source / "linked-source.json"
        try:
            os.link(outside, linked)
        except (OSError, NotImplementedError):
            self.skipTest("hard links are unavailable on this filesystem")

        files = {"report/runtime-report.json": "linked-source.json"}
        with self.assertRaisesRegex(
            RuntimeArchiveError, "source_hard_link_not_allowed"
        ):
            create_runtime_archive(self.source, self.destination, self.metadata, files)
        self.assertFalse(self.destination.exists())

    def test_verify_rejects_hard_linked_archive_file(self) -> None:
        self.create()
        target = self.destination / "report/runtime-report.json"
        outside = self.root / "outside-archive-file.json"
        outside.write_bytes(target.read_bytes())
        target.unlink()
        try:
            os.link(outside, target)
        except (OSError, NotImplementedError):
            self.skipTest("hard links are unavailable on this filesystem")

        with self.assertRaisesRegex(
            RuntimeArchiveError, "archive_hard_link_not_allowed"
        ):
            verify_runtime_archive(self.destination)

    def test_unsafe_archive_path_is_rejected(self) -> None:
        files = dict(self.files)
        files["../escape.txt"] = "report.json"
        with self.assertRaisesRegex(RuntimeArchiveError, "unsafe_archive_path"):
            create_runtime_archive(self.source, self.destination, self.metadata, files)

    def test_duplicate_stage_id_is_rejected(self) -> None:
        metadata = dict(self.metadata)
        metadata["stage_ids"] = ["stage-a", "stage-a"]
        metadata["skill_ids"] = ["fixture-skill", "fixture-skill"]
        with self.assertRaisesRegex(RuntimeArchiveError, "duplicate_archive_stage_id"):
            create_runtime_archive(self.source, self.destination, metadata, self.files)

    @unittest.skipUnless(sys.platform == "linux", "Linux renameat2 publication is required")
    def test_destination_created_before_publish_is_never_replaced(self) -> None:
        import runtime_run_archive

        original_publish = runtime_run_archive._publish_directory_noreplace

        def create_destination_then_publish(parent_fd, staging_name, destination_name):
            self.destination.mkdir()
            marker = self.destination / "preserve.txt"
            marker.write_text("created concurrently", encoding="utf-8")
            original_publish(parent_fd, staging_name, destination_name)

        with patch(
            "runtime_run_archive._publish_directory_noreplace",
            side_effect=create_destination_then_publish,
        ):
            with self.assertRaisesRegex(
                RuntimeArchiveError, "archive_destination_already_exists"
            ):
                self.create()
        self.assertEqual(
            (self.destination / "preserve.txt").read_text(encoding="utf-8"),
            "created concurrently",
        )
        self.assertEqual(
            [path.name for path in self.root.iterdir() if path.name.startswith(".runtime-archive-")],
            [],
        )

    @unittest.skipUnless(sys.platform == "linux", "Linux descriptor-relative staging is required")
    def test_parent_path_swap_does_not_redirect_staging_or_publication(self) -> None:
        import runtime_run_archive

        destination_parent = self.root / "destination-parent"
        destination_parent.mkdir()
        moved_parent = self.root / "destination-parent-moved"
        outside = self.root / "outside-parent"
        outside.mkdir()
        destination = destination_parent / "archive"
        real_mkdir = os.mkdir
        swapped = False

        def swap_parent_before_staging(name, mode=0o777, *, dir_fd=None):
            nonlocal swapped
            if (
                not swapped and dir_fd is not None
                and isinstance(name, str) and name.startswith(".runtime-archive-")
            ):
                destination_parent.rename(moved_parent)
                destination_parent.symlink_to(outside, target_is_directory=True)
                swapped = True
            return real_mkdir(name, mode=mode, dir_fd=dir_fd)

        with patch("runtime_run_archive.os.mkdir", side_effect=swap_parent_before_staging):
            report = create_runtime_archive(
                self.source, destination, self.metadata, self.files
            )

        self.assertTrue(swapped)
        self.assertEqual(report["status"], "archive_integrity_verified")
        self.assertTrue((moved_parent / "archive" / "MANIFEST.json").is_file())
        self.assertEqual(list(outside.iterdir()), [])

    @unittest.skipUnless(sys.platform == "linux", "Linux descriptor-rooted publication is required")
    def test_replaced_staging_name_is_not_published(self) -> None:
        import runtime_run_archive

        original_assert = runtime_run_archive._assert_staging_identity
        replacement_name = ".runtime-archive-renamed"

        def replace_then_assert(parent_fd, staging_name, expected_identity):
            os.rename(
                staging_name, replacement_name,
                src_dir_fd=parent_fd, dst_dir_fd=parent_fd,
            )
            os.symlink("attacker-target", staging_name, dir_fd=parent_fd)
            original_assert(parent_fd, staging_name, expected_identity)

        with patch(
            "runtime_run_archive._assert_staging_identity",
            side_effect=replace_then_assert,
        ):
            with self.assertRaisesRegex(
                RuntimeArchiveError, "archive_staging_directory_replaced"
            ):
                self.create()

        self.assertFalse(self.destination.exists())
        self.assertFalse(self.destination.is_symlink())
        self.assertTrue((self.root / replacement_name).is_dir())

    @unittest.skipUnless(sys.platform == "linux", "Linux descriptor cleanup is required")
    def test_validator_failure_removes_only_private_staging_tree(self) -> None:
        import runtime_run_archive

        def reject_file(_path: str, _data: bytes) -> None:
            raise RuntimeArchiveError("synthetic_validator_rejection")

        with self.assertRaisesRegex(RuntimeArchiveError, "synthetic_validator_rejection"):
            create_runtime_archive(
                self.source, self.destination, self.metadata, self.files,
                file_validator=reject_file,
            )
        self.assertFalse(self.destination.exists())
        self.assertEqual(
            [path.name for path in self.root.iterdir() if path.name.startswith(".runtime-archive-")],
            [],
        )

    @unittest.skipUnless(sys.platform == "linux", "Linux no-replace publication is required")
    def test_concurrent_publishers_have_exactly_one_winner(self) -> None:
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        import runtime_run_archive

        barrier = Barrier(2)
        original_publish = runtime_run_archive._publish_directory_noreplace

        def synchronized_publish(parent_fd, staging_name, destination_name):
            barrier.wait(timeout=10)
            return original_publish(parent_fd, staging_name, destination_name)

        def publish():
            try:
                return create_runtime_archive(
                    self.source, self.destination, self.metadata, self.files
                )
            except RuntimeArchiveError as exc:
                return exc

        with patch(
            "runtime_run_archive._publish_directory_noreplace",
            side_effect=synchronized_publish,
        ):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _index: publish(), range(2)))

        successes = [item for item in results if isinstance(item, dict)]
        failures = [item for item in results if isinstance(item, RuntimeArchiveError)]
        self.assertEqual(len(successes), 1)
        self.assertEqual(len(failures), 1)
        self.assertIn("archive_destination_already_exists", str(failures[0]))
        self.assertEqual(verify_runtime_archive(self.destination)["status"], "archive_integrity_verified")
        self.assertEqual(
            [path.name for path in self.root.iterdir() if path.name.startswith(".runtime-archive-")],
            [],
        )

    @unittest.skipUnless(sys.platform == "linux", "Linux descriptor cleanup is required")
    def test_cleanup_does_not_remove_replacement_at_staging_name(self) -> None:
        import runtime_run_archive

        parent_fd = runtime_run_archive._open_root_directory(
            self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        )
        original = self.root / ".runtime-archive-original"
        replacement = self.root / ".runtime-archive-replacement"
        original.mkdir()
        original_identity = (original.stat().st_dev, original.stat().st_ino)
        original.rename(replacement)
        original.mkdir()
        try:
            runtime_run_archive._remove_staging_tree(
                parent_fd, original.name, original_identity
            )
            self.assertTrue(original.is_dir())
            self.assertTrue(replacement.is_dir())
        finally:
            os.close(parent_fd)

    @unittest.skipUnless(sys.platform == "linux", "Linux publisher is required")
    def test_unsupported_publication_primitive_fails_closed_and_cleans_staging(self) -> None:
        import runtime_run_archive

        with patch(
            "runtime_run_archive._publish_directory_noreplace",
            side_effect=RuntimeArchiveError("archive_noreplace_rename_unsupported"),
        ):
            with self.assertRaisesRegex(
                RuntimeArchiveError, "archive_noreplace_rename_unsupported"
            ):
                self.create()
        self.assertFalse(self.destination.exists())
        self.assertEqual(
            [path.name for path in self.root.iterdir() if path.name.startswith(".runtime-archive-")],
            [],
        )

    def test_existing_destination_is_not_overwritten(self) -> None:
        self.destination.mkdir()
        with self.assertRaisesRegex(RuntimeArchiveError, "destination_already_exists"):
            self.create()

    def test_manifest_path_traversal_is_rejected(self) -> None:
        self.create()
        manifest_path = self.destination / "MANIFEST.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["entries"][0]["path"] = "../escape"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeArchiveError, "unsafe_archive_path"):
            verify_runtime_archive(self.destination)


    def test_duplicate_manifest_key_is_rejected(self) -> None:
        self.create()
        (self.destination / "MANIFEST.json").write_text(
            '{"manifest_version":"1.0","manifest_version":"1.0",'
            '"canonicalization":"python-json-sort-keys-compact-utf8-v1","entries":[]}',
            encoding="utf-8",
        )
        with self.assertRaisesRegex(RuntimeArchiveError, "archive_manifest_invalid_json"):
            verify_runtime_archive(self.destination)

    def test_metadata_report_uses_manifest_verified_bytes_without_reopening(self) -> None:
        self.create()
        original_read = read_regular_file
        metadata_reads = 0
        substituted = json.dumps({
            **self.metadata,
            "archive_format": "hoadf.runtime-run-archive",
            "archive_version": "1.0",
            "run_id": "attacker-selected-run",
        }).encode("utf-8")

        def substitute_on_second_metadata_read(root, relative, *, max_bytes=64 * 1024 * 1024, require_single_link=False):
            nonlocal metadata_reads
            data = original_read(root, relative, max_bytes=max_bytes, require_single_link=require_single_link)
            if relative == "archive.json":
                metadata_reads += 1
                if metadata_reads == 2:
                    return substituted
            return data

        with patch(
            "runtime_run_archive.read_regular_file",
            side_effect=substitute_on_second_metadata_read,
        ):
            report = verify_runtime_archive(self.destination)

        self.assertEqual(metadata_reads, 1)
        self.assertEqual(report["run_id"], self.metadata["run_id"])

    def test_duplicate_metadata_key_is_rejected_after_manifest_integrity_passes(self) -> None:
        import hashlib

        self.create()
        metadata_path = self.destination / "archive.json"
        metadata_path.write_text(
            '{"archive_format":"hoadf.runtime-run-archive",'
            '"archive_format":"hoadf.runtime-run-archive",'
            '"archive_version":"1.0","run_id":"run-fixture-001",'
            '"workflow_id":"workflow-fixture","stage_ids":["stage-a"],'
            '"skill_ids":["fixture-skill"],"personal_ai_library_revision":"' + "a" * 40 + '",'
            '"ai_toolbox_revision":"' + "b" * 40 + '",'
            '"created_at":"2026-11-28T12:00:00Z","run_status":"completed",'
            '"verification_policy":{"require_trusted_timestamps":true}}',
            encoding="utf-8",
        )
        manifest_path = self.destination / "MANIFEST.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entry = next(item for item in manifest["entries"] if item["path"] == "archive.json")
        data = metadata_path.read_bytes()
        entry["size"] = len(data)
        entry["sha256"] = hashlib.sha256(data).hexdigest()
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeArchiveError, "archive_metadata_invalid_json"):
            verify_runtime_archive(self.destination)


    def test_archive_scan_rejects_unix_socket_entries(self) -> None:
        import socket
        import runtime_run_archive

        socket_path = self.source / "local.sock"
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            try:
                listener.bind(str(socket_path))
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"Unix-domain sockets are unavailable: {exc}")
            with self.assertRaisesRegex(
                RuntimeArchiveError, "archive_non_regular_file"
            ):
                runtime_run_archive._archive_files(self.source)

    def test_descriptor_reader_rejects_fifo_without_blocking(self) -> None:
        if not hasattr(os, "mkfifo") or not hasattr(os, "O_NONBLOCK"):
            self.skipTest("FIFO and nonblocking open flags are unavailable")
        fifo = self.source / "named-pipe"
        os.mkfifo(fifo)
        with self.assertRaisesRegex(SafeFileError, "not_a_regular_file"):
            read_regular_file(self.source, "named-pipe")

    def test_descriptor_reader_rejects_symlinked_final_component(self) -> None:
        outside = self.root / "outside.txt"
        outside.write_text("outside", encoding="utf-8")
        link = self.source / "linked.txt"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable on this platform")
        with self.assertRaises(SafeFileError):
            read_regular_file(self.source, "linked.txt")

    def test_descriptor_reader_rejects_symlink_in_root_path_components(self) -> None:
        outside = self.root / "outside-root"
        nested = outside / "nested"
        nested.mkdir(parents=True)
        (nested / "report.json").write_text('{"status":"outside"}', encoding="utf-8")
        alias = self.root / "root-alias"
        try:
            alias.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable on this platform")
        with self.assertRaises(SafeFileError):
            read_regular_file(alias / "nested", "report.json")

    def test_descriptor_reader_rejects_symlinked_parent_component(self) -> None:
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("outside", encoding="utf-8")
        link = self.source / "linked-dir"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable on this platform")
        with self.assertRaises(SafeFileError):
            read_regular_file(self.source, "linked-dir/secret.txt")

    def test_descriptor_reader_rejects_null_byte_in_relative_path(self) -> None:
        with self.assertRaisesRegex(SafeFileError, "unsafe_relative_path"):
            read_regular_file(self.source, "report.json\x00/other")

    def test_descriptor_reader_normalizes_invalid_root_path_errors(self) -> None:
        invalid_root = Path(str(self.source) + "\x00")
        with self.assertRaisesRegex(SafeFileError, "secure_file_read_failed"):
            read_regular_file(invalid_root, "report.json")

    def test_descriptor_reader_reads_regular_file_bytes(self) -> None:
        self.assertEqual(
            read_regular_file(self.source, "report.json"),
            b'{"status":"synthetic"}\n',
        )

    def test_descriptor_reader_keeps_open_file_when_path_is_replaced(self) -> None:
        target = self.source / "report.json"
        original = self.source / "report.original"
        real_read = os.read
        replaced = False

        def replace_path_then_read(fd: int, size: int) -> bytes:
            nonlocal replaced
            if not replaced:
                target.rename(original)
                target.write_bytes(b'{"status":"attacker"}\n')
                replaced = True
            return real_read(fd, size)

        with patch("safe_archive_io.os.read", side_effect=replace_path_then_read):
            actual = read_regular_file(self.source, "report.json")

        self.assertTrue(replaced)
        self.assertEqual(actual, b'{"status":"synthetic"}\n')
        self.assertEqual(target.read_bytes(), b'{"status":"attacker"}\n')


    def test_descriptor_reader_accepts_file_at_size_limit(self) -> None:
        target = self.source / "bounded.bin"
        target.write_bytes(b"12345")
        self.assertEqual(
            read_regular_file(self.source, "bounded.bin", max_bytes=5),
            b"12345",
        )

    def test_descriptor_reader_rejects_file_over_size_limit(self) -> None:
        target = self.source / "bounded.bin"
        target.write_bytes(b"123456")
        with self.assertRaisesRegex(SafeFileError, "file_size_limit_exceeded"):
            read_regular_file(self.source, "bounded.bin", max_bytes=5)

    def test_descriptor_reader_rejects_growth_after_open(self) -> None:
        target = self.source / "bounded.bin"
        target.write_bytes(b"1234")
        real_read = os.read
        grown = False

        def grow_open_file_then_read(fd: int, size: int) -> bytes:
            nonlocal grown
            if not grown:
                with target.open("ab") as stream:
                    stream.write(b"56")
                grown = True
            return real_read(fd, size)

        with patch("safe_archive_io.os.read", side_effect=grow_open_file_then_read):
            with self.assertRaisesRegex(SafeFileError, "file_size_limit_exceeded"):
                read_regular_file(self.source, "bounded.bin", max_bytes=5)
        self.assertTrue(grown)

    def test_writer_atomically_replaces_symlink_without_following_it(self) -> None:
        target = self.source / "outside.txt"
        target.write_bytes(b"keep-original")
        link = self.source / "report-link.txt"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable on this platform")
        write_regular_file(self.source, "report-link.txt", b"replacement")
        self.assertFalse(link.is_symlink())
        self.assertEqual(link.read_bytes(), b"replacement")
        self.assertEqual(target.read_bytes(), b"keep-original")

    def test_writer_rejects_symlink_in_root_path_components(self) -> None:
        outside = self.root / "outside-write-root"
        nested = outside / "nested"
        nested.mkdir(parents=True)
        alias = self.root / "write-root-alias"
        try:
            alias.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable on this platform")
        with self.assertRaises(SafeFileError):
            write_regular_file(alias / "nested", "report.txt", b"data")

    def test_writer_rejects_symlinked_relative_parent_component(self) -> None:
        outside = self.root / "outside-relative-write"
        outside.mkdir()
        link = self.source / "linked-dir"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable on this platform")

        with self.assertRaises(SafeFileError):
            write_regular_file(
                self.source, "linked-dir/created.txt", b"must-not-escape"
            )

        self.assertEqual(list(outside.iterdir()), [])

    def test_writer_can_refuse_overwrite(self) -> None:
        target = self.source / "existing-report.txt"
        target.write_bytes(b"original")
        with self.assertRaises(FileExistsError):
            write_regular_file(
                self.source, "existing-report.txt", b"replacement", overwrite=False
            )
        self.assertEqual(target.read_bytes(), b"original")

    def test_writer_enforces_size_limit(self) -> None:
        with self.assertRaisesRegex(SafeFileError, "file_size_limit_exceeded"):
            write_regular_file(
                self.source, "oversized-report.txt", b"123456", max_bytes=5
            )
        self.assertFalse((self.source / "oversized-report.txt").exists())

    def test_descriptor_reader_rejects_invalid_size_limit(self) -> None:
        with self.assertRaisesRegex(SafeFileError, "invalid_file_size_limit"):
            read_regular_file(self.source, "report.json", max_bytes=True)

if __name__ == "__main__":
    unittest.main()
