# Artifact signing helper

The helper in `scripts/artifact_signing.py` creates Ed25519 bundles compatible with `scripts/artifact_integrity.py`. It signs the canonical provenance-envelope digest and a manifest of evidence references, confined relative paths, and SHA-256 file digests.

## Host-side use

Resolve the intended active key through the authenticated host trust registry first. Then pass the resolved public key and registered fingerprint alongside the host-held private-key path:

```python
import base64
from pathlib import Path
from artifact_signing import create_integrity_bundle
from trust_registry import resolve_trusted_key

resolved = resolve_trusted_key(
    Path("/host/policy/trust-registry.json"),
    Path("/host/policy/public-keys"),
    "runtime-signing-2026-01",
    "crypto-security",
    "security.review",
)
bundle = create_integrity_bundle(
    envelope=artifact_provenance,
    key_id=resolved["trusted_key_id"],
    private_key=Path("/host/secret-store/runtime-signing.pem"),
    # Use the exact bytes whose fingerprint resolve_trusted_key checked.
    # Do not reopen resolved["trusted_public_key"] by path here.
    trusted_public_key=base64.b64decode(
        resolved["trusted_public_key_base64"], validate=True
    ),
    expected_public_key_sha256=resolved["public_key_sha256"],
    evidence_root=Path("/host/evidence"),
    evidence_paths={"evidence:scan": "reports/scan.txt"},
)
```

The returned object is the `integrity_bundle` expected by the runtime verifier. The host attaches it to the stage result; the helper does not upload or transmit it.

## Safety and limitations

- The helper never creates, copies, logs, or stores private keys. Private-key custody, access control, backups, HSM integration, and authenticated registry distribution remain host responsibilities.
- On POSIX, the private-key file must not grant group or other permissions. Symlinked private-key files are rejected.
- Before signing, the helper derives the public key from the private key and compares its SHA-256 SPKI fingerprint with the registry-resolved trusted public key.
- The signing helper accepts either a path or immutable public-key bytes. **Host integrations that call `resolve_trusted_key` must pass `trusted_public_key_base64` decoded to bytes**, as shown above. Passing `Path(resolved["trusted_public_key"])` reopens the file after the registry check and reintroduces a time-of-check/time-of-use race if the file can be replaced.
- The host must keep the decoded bytes from one resolution operation and use those same bytes for the fingerprint comparison and signing operation. Do not resolve the key, then independently read the path again.
- Evidence paths must be relative, remain beneath the configured evidence root, and contain no symlink component. The mapping must exactly cover the envelope's evidence references.
- OpenSSL is invoked with fixed argument arrays and no shell. No network or paid service is used.
- A successful signature proves integrity and possession of the matching private key, not real-world signer identity or evidence truthfulness. The host must enforce producer and artifact scopes through the trust registry before invoking this helper.
- This helper does not prevent replay of a previously signed artifact in a different workflow run. Run/stage binding and historical-key verification are separate follow-up controls; do not treat this signing profile as replay protection.

Tests use ephemeral local keys only. No production key or credential belongs in this repository.

Run:

```bash
python -m unittest TESTS.test_artifact_signing TESTS.test_artifact_integrity -v
```


## Replay-resistant execution binding

For a workflow stage, pass the five expected identifiers to `create_integrity_bundle(..., execution_context=...)`:

```python
execution_context = {
    "run_id": host_generated_unique_run_id,
    "workflow_id": stage_envelope["workflow_id"],
    "stage_id": stage_envelope["stage"]["id"],
    "skill_id": stage_envelope["stage"]["skill_id"],
    "input_ref": stage_envelope["input_ref"],
}
bundle = create_integrity_bundle(
    ...,
    execution_context=execution_context,
    ttl_seconds=300,
)
```

This produces statement version `1.1`, with signed `issued_at` and `expires_at` timestamps. The host must generate a new, non-reused run ID for every workflow execution. A bundle signed for another run, workflow, stage, Skill, or input reference will fail when the runtime checks the expected context. Expired and future-dated bundles are rejected. The maximum permitted signature lifetime is one day; the verifier policy may impose a shorter maximum.

Enable enforcement in the runtime policy:

```python
integrity_policy = {
    "trust_registry_path": "/host/policy/trust-registry.json",
    "key_root": "/host/policy/public-keys",
    "evidence_root": "/host/evidence",
    "require_execution_context": True,
    "run_id": host_generated_unique_run_id,
    "max_signature_age_seconds": 300,
}
```

If `require_execution_context` is omitted or false, compatibility verification accepts the earlier statement format and does not claim replay protection. The host must persist run IDs and ensure they are never reused. This mechanism binds signatures to a host-declared run context; it is not a globally distributed nonce database and cannot stop a compromised host from deliberately reusing its own run ID. Content-bound live handoff is stricter: it rejects a missing/false `require_execution_context` or a missing/blank `run_id`, because replay protection is mandatory whenever exact artifact bytes are handed between stages.


## RFC 3161 trusted time for artifact signatures

The verifier can require an RFC 3161 timestamp response for the **raw Ed25519 signature bytes**. This is intentionally not a timestamp over the public statement or the whole JSON bundle: the timestamp message imprint must bind the exact signature value that verifies the statement.

A host obtains a timestamp response through its independently selected TSA process, then retains the response and TSA CA trust bundle outside the artifact's editable storage. This repository does not contact a TSA or choose a provider.

For a multi-stage workflow, the host configures one response file per stage. Paths come only from trusted runtime policy, never from artifact-controlled fields:

```python
integrity_policy = {
    "trust_registry_path": "/host/policy/trust-registry.json",
    "key_root": "/host/policy/public-keys",
    "evidence_root": "/host/evidence",
    "require_execution_context": True,
    "run_id": host_generated_unique_run_id,
    "max_signature_age_seconds": 300,
    "require_trusted_timestamp": True,
    "timestamp_responses": {
        "crypto-security": "/host/timestamps/run-123/crypto-security.tsr",
        "code-audit": "/host/timestamps/run-123/code-audit.tsr",
        "python-development": "/host/timestamps/run-123/python-development.tsr",
        "devops-vps": "/host/timestamps/run-123/devops-vps.tsr",
    },
    "timestamp_ca_file": "/host/policy/tsa-trust-roots.pem",
    # Optional untrusted intermediates; never treated as a trust root:
    "timestamp_untrusted_chain_file": "/host/policy/tsa-intermediates.pem",
}
```

When required, every stage must have its own configured timestamp response and the runtime fails closed if one is missing or invalid. The RFC 3161 verifier checks the response's message imprint against the decoded raw signature bytes and verifies the TSA certificate chain against the host-supplied CA bundle. It rejects a generation time later than the verifier's current clock.

The host may additionally require TSA certificate revocation checks during live handoff:

```python
{
    "require_trusted_timestamp": True,
    "require_tsa_revocation": True,
    "historical_tsa_crl_file": "/host/policy/tsa-historical.crl",
    "current_tsa_crl_file": "/host/policy/tsa-current.crl",
}
```

Both CRL bundles must be provisioned independently by the host. The historical CRL must cover the authenticated timestamp generation time; the current CRL must be fresh at verification time. The verifier checks the TSA signer and supplied non-root intermediates against the issuer CRLs. A currently revoked TSA certificate is rejected even when the revocation date is later than the timestamp (the conservative compromise-response policy). Enabling this option without both CRL files, trusted timestamps, registry-backed keys, and run-bound execution context blocks the handoff before the adapter is invoked. The option defaults to false for compatibility; hosts requiring this protection must explicitly enable it.

For registry-backed keys, the runtime also requires the TSA-authenticated `genTime` to fall within the signing key's registered `not_before` / `not_after` window. Mandatory trusted-time policy therefore requires the host trust registry; a bare public-key path has no revocation or key-validity lifecycle to check. Current handoff verification continues to reject revoked or retired signing keys through the existing registry policy.

A timestamp proves that the exact signature bytes were presented to the trusted TSA no later than its authenticated `genTime`. It does not prove that the signer’s claims are true, that the evidence is truthful, or that the TSA is honest. The TSA response and trust bundle must be preserved and authenticated independently. The local RFC 3161 end-to-end regression test uses an ephemeral local CA/TSA only; no public TSA interoperability is claimed.
