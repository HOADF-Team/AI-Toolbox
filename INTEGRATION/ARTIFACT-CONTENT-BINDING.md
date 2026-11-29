# Artifact content-binding profile v1

**Status: structural contract and pure validator implemented; resolver/runtime enforcement not implemented.**

This profile is separate from provenance envelope v1. It does not change existing v1 schemas, signed statements, runtime behavior, or archived runs.

## Binding record

A content-binding record has exactly these required fields:

- ref: non-empty opaque artifact reference;
- sha256: 64-character lowercase SHA-256 digest;
- size_bytes: exact non-negative integer byte length (a JSON/Python boolean is not an integer here);
- media_type: lowercase MIME type with a type and subtype.

The optional storage_version field identifies an immutable object generation/version when the backing store exposes one. The literal mutable alias latest is rejected as a storage version. References and version tokens with surrounding whitespace are rejected to avoid ambiguous identifiers.

Example:

\`\`\`json
{
  "ref": "artifact:report-001",
  "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "size_bytes": 17,
  "media_type": "application/json",
  "storage_version": "generation-42"
}
\`\`\`

The version is negotiated separately as artifact_content_binding_version: "1". A host must not infer that a v1 provenance envelope opted into this profile.

## Validation

\`\`\`python
from scripts.artifact_content_binding import (
    validate_content_binding,
    validate_content_binding_pair,
)

output_binding = validate_content_binding(host_computed_output_binding)
input_binding = validate_content_binding(host_resolved_input_binding)
validate_content_binding_pair(output_binding, input_binding)
\`\`\`

The pair validator checks equality of the declared reference, digest, size, media type, and storage version. It is a structural/consistency check only.

## Security boundary

The trusted host must resolve the object, compute SHA-256 and size from the exact byte buffer, and deliver those same verified bytes (or a read-only handle to the same immutable object version) to the stage. A caller-supplied digest is not trusted. The resolver must reject mutable aliases such as latest, enforce its configured namespace/scheme allowlist, and prevent time-of-check/time-of-use substitution.

A reference without a storage version is acceptable to the structural validator because content-addressed resolvers may not expose a separate generation. The host resolver must independently prove that such a reference is content-addressed and immutable. This repository does not yet implement that resolver, live handoff enforcement, output signing, or offline archive enforcement.

A matching digest proves byte identity, not truthfulness, semantic correctness, safety, or producer identity. The next implementation step is a host-supplied resolver interface and deterministic in-memory test resolver; no cloud client or network access is required.
