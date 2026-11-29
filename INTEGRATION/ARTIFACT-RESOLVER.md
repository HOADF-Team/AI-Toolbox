# Host artifact resolver interface

**Status: interface and deterministic in-memory resolver implemented; live runtime and archive integration not implemented.**

This module defines the boundary between the orchestrator and a trusted host-supplied artifact resolver. It contains no filesystem, URL, cloud-storage, or network client.

## Resolver contract

A resolver implements `resolve(ref) -> ResolvedArtifact`. The result contains:

- the exact opaque reference;
- immutable `bytes` payload;
- media type;
- immutable storage generation/version.

The host computes SHA-256 and byte length from the returned bytes. `verify_resolved_artifact` compares those computed values with the expected content binding and returns the same immutable result. The caller must pass `result.data` directly to the downstream stage; it must not resolve the ref again or substitute a path, summary, or separately fetched payload.

The in-memory implementation:

- accepts only configured reference prefixes;
- requires an explicit immutable storage version and rejects `latest`;
- permits each ref to be registered exactly once;
- enforces byte-size and optional media-type allowlists;
- returns the same immutable byte object on resolution.

## Example

```python
from scripts.artifact_resolver import (
    InMemoryArtifactResolver,
    verify_resolved_artifact,
)

resolver = InMemoryArtifactResolver(
    allowed_ref_prefixes=("artifact:",),
    max_size_bytes=1_048_576,
)
resolver.put(
    "artifact:report-1",
    b'{"ok":true}',
    media_type="application/json",
    storage_version="generation-1",
)
verified = verify_resolved_artifact(resolver, expected_binding)
# Deliver these exact bytes; do not resolve the ref again.
stage_input_bytes = verified.data
```

## Security boundary

This is a deterministic resolver implementation for tests, not a production storage backend. A production host must supply its own resolver and guarantee immutable object identity between resolution and consumption. The interface does not itself protect a compromised host or prove semantic truthfulness of the payload.

The resolver is not yet wired into live handoff execution or offline archive verification. Those integrations must use the same byte-verification semantics and preserve v1 compatibility when content binding is not opted into.
