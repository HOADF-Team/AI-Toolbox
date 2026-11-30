# Artifact provenance envelope

The versioned envelope is the common wrapper for artifacts emitted by a future host AI runtime or its Skills. It preserves artifact identity, type, producer/Skill version, immutable source revision, creation time, input references, payload, evidence references, and verification state.

## Contract

The machine-readable field contract is [artifact-provenance.schema.json](../CATALOG/artifact-provenance.schema.json). The deterministic validator is `scripts/artifact_provenance.py`; regression tests are in `TESTS/test_artifact_provenance.py`.

### Envelope v1.0

Version 1.0 remains reference-based for compatibility. It requires the common provenance fields and typed input references, but it does not bind those references to actual artifact bytes.

### Envelope v2.0 (content-binding profile 1)

Version 2.0 is an explicit opt-in contract; it does not silently change v1 behavior. It requires `content_binding_version: "1"`.

Each input record contains:
- `ref` and `artifact_type`;
- `content_binding` with `ref`, lowercase SHA-256, exact non-negative byte length, media type, and optional immutable `storage_version`.

The input record's `ref` must equal `content_binding.ref`.

The signed provenance `payload` contains `output_ref`, `output_sha256`, `output_size_bytes`, and `output_media_type`, with optional `output_storage_version`. These fields bind the declared output reference to its claimed content metadata and must be covered by the producer's signature.

The validator checks these fields structurally only. It does not resolve a reference, hash artifact bytes, or prove that a downstream stage received those bytes. The host must compute the digest and size from the exact immutable bytes delivered to the stage; it must not resolve the reference a second time after verification. Live handoff and offline archive enforcement are separate integration steps and are not implied by this schema/validator change.

### Common fields

- `artifact_id`, `artifact_type`: stable identifier and namespaced type.
- Within one workflow run, every stage result must use a distinct `artifact_id`; reuse is rejected by live runtime execution and offline archive verification. This is run-scoped uniqueness, not a claim of global uniqueness across repositories or systems.
- `producer`: producer kind, ID, version, and full 40-character Git revision.
- `source`: canonical repository and full 40-character source revision.
- `created_at`: ISO 8601 timestamp including timezone.
- `inputs`: typed references to inputs consumed; v2 additionally requires each input's content binding.
- `payload`: artifact data object; v2 additionally requires output content-binding fields.
- `evidence`: references to evidence; references are not evidence validation.
- `verification`: status, method, timestamp, and explicit limitations.
- Optional `payload_sha256`: lowercase SHA-256 digest of canonical payload bytes.

Verification states are deliberately distinct:
- `unverified`: no validation claim.
- `structurally_validated`: envelope shape and field constraints passed.
- `independently_verified`: requires evidence references and a named verifier; the host must still establish that the verifier and evidence are trustworthy.

## Validate

```bash
python -m unittest TESTS.test_artifact_provenance -v
```

The validator is offline and deterministic. It does not fetch Git revisions or references, authenticate producer identity, execute Skills/LLMs, inspect payload semantics, verify evidence, calculate payload digests, or guarantee secret redaction. The host runtime must resolve revisions from trusted checkouts, bind references to actual artifacts, compute digests over a documented canonical serialization, and enforce secret-handling policy.

## Cryptographic integrity profile (Ed25519)

The optional verifier in `scripts/artifact_integrity.py` adds three checks:

1. SHA-256 of the complete provenance envelope using the documented canonical JSON encoding (`sort_keys`, compact separators, UTF-8, no NaN/Infinity).
2. SHA-256 of each evidence file, resolved only beneath an explicitly configured local evidence root. Absolute paths, parent traversal, symlinks, missing files, and non-files are rejected. The verifier also requires unique evidence references and exact manifest-entry fields (`ref`, `path`, `sha256`) with lowercase 64-character SHA-256 digests.
3. Ed25519 signature over a statement containing the envelope digest and the evidence reference/path/digest manifest. OpenSSL is invoked with fixed arguments and without a shell.

A bundle has this logical shape:

```json
{
  "bundle_version": "1.0",
  "algorithm": "Ed25519",
  "key_id": "approved-key-identifier",
  "statement": {
    "statement_version": "1.0",
    "envelope_sha256": "<64 lowercase hex characters>",
    "evidence": [
      {
        "ref": "evidence:scan",
        "path": "reports/scan.txt",
        "sha256": "<64 lowercase hex characters>"
      }
    ]
  },
  "signature": "<base64 Ed25519 signature of canonical statement JSON>"
}
```

The `key_id` and public key are trust anchors supplied by the host runtime, not by the artifact. Never trust a public key merely because it is embedded beside the signature. Keep private signing keys outside this repository and outside artifacts/logs. This repository does not generate or store a production signing key.

### Runtime enforcement

Pass an explicit host policy to `execute_with_adapter(..., integrity_policy=...)`:

- `trusted_public_key`: path to the host-managed trusted Ed25519 public key.
- `trusted_key_id`: exact key identifier approved by host policy.
- `evidence_root`: local directory containing the evidence files referenced by the signed bundle.

When this policy is supplied, a missing bundle, bad signature, changed envelope, mismatched evidence reference, or changed evidence file blocks that stage and stops the chain. Without a policy, legacy structural checks continue and the report explicitly does not claim cryptographic verification. The policy is deliberately opt-in until a host has provisioned and reviewed its trust anchor. Content-bound live handoff additionally refuses to run without this policy: the v2 input/output bindings must be covered by a verified Ed25519 integrity bundle before artifact resolution can advance the chain.

### Limits

A valid signature proves that the signed bytes have not changed since signing and that the signer possessed the corresponding private key. It does **not** prove who the signer is unless the host independently trusts the public key, and it does not prove that evidence is truthful, complete, relevant, or captured from a real system. Evidence files are local inputs supplied by the host; this verifier does not fetch URLs or access remote systems. No live VPS, production system, external service, or paid provider is contacted.

### Trusted timestamp enforcement

The artifact verifier optionally accepts `timestamp_response` and `timestamp_ca_file`; when `require_trusted_timestamp=True`, both are mandatory. It decodes the bundle's Ed25519 signature and verifies the RFC 3161 message imprint against those exact raw signature bytes. It does this only after the Ed25519 signature has passed verification. The report includes the TSA-authenticated `gen_time`; the host's `issued_at`, `created_at`, and the history anchor's `anchored_at` remain self-asserted timestamps.

At the runtime boundary, configure `require_trusted_timestamp=True`, a host-controlled `timestamp_responses` mapping keyed by stage ID, and `timestamp_ca_file`. Each stage needs its own retained response. The runtime does not accept a response path from the artifact. A mandatory trusted-time policy also requires the host trust registry; it rejects a missing response, failed TSA verification, future `genTime`, and a `genTime` outside the registered signing key's validity window. Existing current-use trust resolution rejects revoked and retired keys before artifact verification.

The timestamp response and CA bundle are external host policy/evidence inputs and must be retained independently. The optional intermediate chain is untrusted chain material, not a root. No TSA request, provider selection, remote service, or paid call is performed by this repository. A trusted timestamp proves that the exact signature bytes existed no later than TSA-authenticated `genTime`; it does not establish evidence truthfulness, signer real-world identity, or TSA honesty. Local RFC 3161 end-to-end tests use an ephemeral local TSA and do not claim public-provider interoperability.

Run the tests with:

```bash
python -m unittest TESTS.test_artifact_integrity TESTS.test_artifact_provenance TESTS.test_handoff_runtime -v
```

## Host trust registry and key lifecycle

The optional host-managed registry resolver is implemented in `scripts/trust_registry.py`. A minimal example is [trust-registry.example.json](../SECURITY/trust-registry.example.json).

Each entry binds:
- a unique `key_id` and the `Ed25519` algorithm;
- a public-key file confined beneath a host-managed key directory;
- SHA-256 of the DER-encoded SubjectPublicKeyInfo public key;
- lifecycle status (`active`, `revoked`, or `retired`);
- timezone-aware `not_before` and `not_after` timestamps;
- explicit allowed producer IDs and artifact types.

The resolver rejects duplicate IDs, unknown IDs, inactive/revoked/retired keys, keys outside their validity window, scope mismatches, changed key bytes, symlinks, and paths outside the key directory. A revoked key is rejected immediately regardless of signature validity. A retired key is also rejected for new verification; if historical verification is required, it should use a separate archival policy and must not silently reuse the active-key path.

### Runtime configuration

For registry-based verification, the host passes this policy to `execute_with_adapter`:

```python
integrity_policy = {
    "trust_registry_path": "/host/policy/trust-registry.json",
    "key_root": "/host/policy/public-keys",
    "evidence_root": "/host/evidence",
}
```

The runtime selects the key by the bundle's `key_id`, then checks the producer ID and artifact type from the provenance envelope against the registry entry before verifying the signature. The older explicit single-key policy remains supported for controlled compatibility, but a registry is the recommended host integration.

### Rotation and revocation procedure

1. Generate a new Ed25519 key pair in the host's approved secret-management environment; never commit the private key.
2. Install the new public key in the host-managed key directory and calculate its DER public-key fingerprint.
3. Add a registry entry with a unique `key_id`, the public-key fingerprint, scope, and validity window.
4. Verify a synthetic artifact using the new key before switching producers.
5. Mark the old key `retired` after rotation; use `revoked` immediately if compromise is suspected.
6. Retain historical registry snapshots and signed lifecycle events according to the host's audit policy.


## Offline runtime archive verification for content-bound runs

For provenance envelope v2.0 (content_binding_version: "1"), the cryptographic archive exporter requires each bound artifact to be explicitly included at workflow/artifacts/<sha256>. The exporter checks the archived source bytes against the signed binding's exact SHA-256 and byte length before packaging. The offline verifier repeats those checks from the archive itself; it does not contact a resolver or producer workspace.

The first stage input binding must reference the workflow contract's root_input_ref. Each later stage input binding must exactly match the preceding stage output binding, including reference, digest, byte length, media type, and optional immutable storage version. Every stage must provide an output binding. Mixed v1/v2 provenance within one run is rejected. Existing v1 archives retain their previous verification path.

The archive package manifest protects the packaged bytes against modification, while the signed provenance envelope authenticates the binding metadata. This establishes byte identity and declared media type, not semantic correctness, safety, or truthfulness of artifact contents. Media type remains a signed declaration; the verifier does not infer a MIME type from arbitrary bytes.
