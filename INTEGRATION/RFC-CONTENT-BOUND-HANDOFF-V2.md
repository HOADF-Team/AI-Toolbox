# RFC: Content-bound artifact handoffs (proposed v2)

- Status: **Proposed; design only**
- Scope: host-runtime artifact resolution and stage-to-stage handoff
- Compatibility: no existing v1 schema or runtime behavior is changed by this RFC

## 1. Problem statement

The current runtime enforces reference continuity: a stage's signed provenance input reference must equal the preceding stage's output reference. It also verifies the signature over the provenance envelope and verifies the hashes of evidence files listed in the signed integrity statement.

These checks establish integrity of the supplied references and listed evidence bytes. They do not establish that the next stage actually consumed the bytes represented by the preceding `output_ref`. The reference runtime delegates Skill execution and artifact loading to an external host adapter; no artifact resolver is implemented in this repository.

A host could therefore pass a correct reference while supplying different content to the next agent. Reference equality alone does not close this boundary.

## 2. Security objective

For every non-root stage input, the host must demonstrate that:

1. the previous stage produced a concrete byte sequence;
2. the host computed its digest from those exact bytes;
3. the digest and immutable reference were bound into the previous stage's signed output statement;
4. the resolver fetched the same immutable object for the next stage;
5. the next stage received those verified bytes, not a separately supplied text summary or substituted path.

The protocol must fail closed when any binding is missing, ambiguous, stale, mutable, or inconsistent.

## 3. Proposed versioned contract

Do not silently add mandatory fields to v1. Introduce a separately versioned content-binding profile (candidate name: `artifact_content_binding_version: 1`) and require explicit opt-in by the host and workflow contract.

For each produced artifact, the host-side resolver returns:

- `ref`: immutable artifact identifier;
- `media_type`: declared content type;
- `size_bytes`: exact byte length;
- `sha256`: lowercase SHA-256 of the exact byte sequence;
- `storage_version`: immutable object version / generation, where the backing store supports it.

The signed provenance output payload binds `output_ref`, `output_sha256`, `output_size_bytes`, and `output_media_type`. The next stage's signed input record binds the exact `input_ref`, `input_sha256`, `input_size_bytes`, `input_media_type`, and `storage_version` (when applicable). The runtime requires the input binding to equal the immediately preceding verified output binding.

The resolver must return bytes plus metadata as one result. The host computes SHA-256 and size itself after resolution; it must not trust a caller-supplied digest. The stage receives those same verified bytes (or a read-only handle to the verified immutable object) only after the comparison succeeds.

Root inputs use the same content-binding format and must be resolved and hashed before the first stage. A plain task reference is not a content digest.

## 4. Required host adapter behavior

The repository's reference adapter remains an orchestration validator, not a storage implementation. A conforming host adapter must:

1. Resolve references only through an explicitly configured resolver.
2. Enforce an allowlist of schemes, tenants, buckets, and namespaces; reject arbitrary filesystem paths and arbitrary URLs by default.
3. Require immutable object versions or copy the object into host-controlled immutable staging before verification.
4. Avoid time-of-check/time-of-use races: hash the exact byte buffer or immutable object version that is subsequently supplied to the stage.
5. Enforce maximum byte size, media-type policy, decoding limits, and safe handling of archives before parsing.
6. Never silently replace missing content with a summary, cached alternate, empty value, or a newly fetched mutable "latest" object.
7. Record resolver identity, object version, digest, byte length, and resolution time in the host audit record.
8. Treat an artifact reference as data, never as an instruction to fetch arbitrary network locations or execute content.

For local filesystem resolvers, reject symlinks and path traversal, open files without following links where the platform supports it, and verify file identity/metadata around reads. Prefer immutable content-addressed storage over path-based mutable files.

## 5. Runtime verification rules

A future implementation should enforce all of the following before invoking the next adapter:

- exactly one content binding for the single-input linear handoff contract;
- input reference equals the previous stage output reference;
- input digest, size, media type, and immutable storage version equal the verified previous output binding;
- digest is recomputed from the exact bytes delivered to the stage;
- root input is content-bound under the same rules;
- output binding is present before a stage can be accepted as completed;
- signed statement and stage-result digest cover the content-binding fields;
- duplicate or conflicting bindings are rejected;
- content-binding policy cannot be weakened by a per-run artifact or untrusted adapter response.

A mismatch must stop the chain before the next stage is called. The report should distinguish `reference_mismatch`, `content_digest_mismatch`, `content_size_mismatch`, `media_type_mismatch`, and `immutable_version_missing` without exposing sensitive content.

## 6. Threat model and non-goals

This design addresses accidental or malicious substitution between a declared artifact reference and the bytes delivered to a downstream stage.

It does not prove that the producer's content is true, complete, safe, or relevant. A digest proves byte identity, not semantic correctness. A valid signature proves possession of a trusted signing key and integrity of the signed statement, not the real-world identity or honesty of the producer. Host compromise, malicious trusted adapters, compromised signing keys, and compromised storage administrators remain separate threats requiring host controls.

The resolver must not gain permission to perform arbitrary network requests or external side effects. Remote object stores are optional host integrations, not a dependency of this repository.

## 7. Required regression tests before implementation

Add deterministic tests for:

- correct bytes and matching output/input digest;
- same reference with substituted bytes;
- correct digest but wrong immutable object version;
- changed byte length;
- media-type substitution;
- missing root-input digest;
- missing output binding on a completed stage;
- mutable "latest" reference rejected under strict policy;
- TOCTOU attempt between hashing and delivery;
- symlink/path traversal in a local resolver;
- oversized payload rejected before parsing;
- tampered signed content-binding fields;
- offline archive verification of all content-binding metadata;
- v1 compatibility unchanged when the v2 profile is not enabled.

Use synthetic local fixtures and ephemeral keys. No live storage service, paid provider, network access, or production credential is required for the regression suite.

## 8. Implementation sequence

1. Review this design against current provenance, signing, live runtime, and offline archive contracts.
2. Finalize field names, canonical serialization, and version negotiation.
3. Add schemas and pure validation helpers first.
4. Add a host-supplied resolver interface with a deterministic in-memory test implementation; do not embed cloud or network clients.
5. Enforce identical semantics in live runtime and offline archive verification.
6. Add adversarial tests and compatibility tests.
7. Document clearly that the repository validates host-supplied bytes and metadata but does not itself execute Skills or provide storage.

## 9. Current implementation boundary

As of this RFC, current v1 checks bind stage-result JSON and provenance references, and the optional integrity bundle verifies evidence files listed by the signer. The current reference runtime does **not** resolve `output_ref` into artifact bytes or prove that those bytes were delivered to the next Skill. This RFC is a proposed design, not an implemented security guarantee.
