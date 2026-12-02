# Cryptographic verification of portable runtime archives

## Purpose

`scripts/runtime_archive_verification.py` adds an offline, audit-only verification layer on top of the portable package verifier in `runtime_run_archive.py`. It reuses the existing Ed25519/RFC 3161 and historical trust-registry verifier in `archival_verification.py`, the signed registry-history anchor verifier, and the declarative handoff-chain validator. It does not create a second signature format or trust registry.

## Trust boundary

The archive is untrusted input. Its embedded public keys, registry, history, snapshots, stage records, and timestamp responses are evidence to be checked; they are not trust anchors by themselves.

The verifier host must supply:
- `history_anchor_public_key`: independently provisioned public key that authenticates the registry-history checkpoint;
- `history_anchor_key_id`: expected key identifier for that anchor;
- `expected_history_log_id`: stable journal identifier expected by host policy; the signed anchor must match it exactly;
- `expected_archive_verification_policy_version`: host-selected archive policy version (integer `1` or `2`); the archive metadata must match this independently configured value. Version 2 requires all three trust pins and TSA revocation checks;
- `timestamp_ca_file`: independently provisioned TSA trust bundle;
- for version-2 archives, three independently provisioned SHA-256 pins are mandatory:
  `registry_sha256` (raw bytes of the archived `trust/registry.json`),
  `timestamp_ca_sha256` (raw bytes of the host TSA PEM bundle), and
  `history_anchor_public_key_spki_sha256` (DER SubjectPublicKeyInfo bytes of the
  host history-anchor public key).
- optionally `timestamp_untrusted_chain_file`: intermediate/TSA certificates, never a trust root.

Trusted RFC 3161 timestamps are required by default for both the registry-history anchor and every stage signature. Setting `require_trusted_timestamps=False` is an explicit weaker audit policy and must not be used where trusted time is required.

## Archive layout

The archive must contain the following paths (plus `archive.json` and `MANIFEST.json`):

```text
workflow/
  contract.json
  stages/
    <stage-id>.json
    <stage-id>/
      timestamp.tsr
      evidence/
        <evidence files referenced by the signed bundle>
trust/
  registry.json
  keys/
    <public keys named by registry.json>
  history.json
  history-checkpoint.json
  history-anchor.json
  history-anchor.tsr
  registry-snapshots/
    <registry snapshot SHA-256>.json
```

The archive metadata's `stage_ids`, `skill_ids`, `workflow_id`, and `run_id` must match the workflow contract and signed stage contexts. Only completed runs are accepted as fully verified. Each stage JSON is the complete stage result emitted by the runtime adapter and includes `artifact_provenance` and `integrity_bundle`.

## API

```python
from pathlib import Path
from runtime_archive_verification import verify_runtime_archive_cryptographically

report = verify_runtime_archive_cryptographically(
    Path("portable-run"),
    {
        "history_anchor_public_key": Path("/host-trust/registry-anchor.pub"),
        "history_anchor_key_id": "registry-anchor-2026",
        "expected_history_log_id": "security-key-lifecycle",
        "expected_archive_verification_policy_version": 2,
        "timestamp_ca_file": Path("/host-trust/tsa-roots.pem"),
        "historical_tsa_crl_file": Path("/host-trust/tsa-historical.crl"),
        "current_tsa_crl_file": Path("/host-trust/tsa-current.crl"),
        "registry_sha256": "<independently computed registry pin>",
        "timestamp_ca_sha256": "<independently computed TSA bundle pin>",
        "history_anchor_public_key_spki_sha256": "<independently computed anchor SPKI pin>",
        # Optional: require this exact run identity from the verifier host.
        "expected_run_id": "run-2026-001",
        # Optional:
        # "timestamp_untrusted_chain_file": Path("/host-trust/tsa-chain.pem"),
    },
)
```

The verifier performs these checks in order:
1. exact archive file set, file sizes, SHA-256 digests, and safe paths;
2. signed registry-history anchor against the host-supplied anchor public key;
3. RFC 3161 timestamp of the exact registry-anchor signature bytes;
4. every stage's signed run/workflow/stage/Skill/input context and result digest binding;
5. Ed25519 signature, evidence digests, TSA timestamp of the exact stage signature bytes, historical key validity, and registry lifecycle history;
6. four-stage (or contract-declared) order, required fields, evidence, and input/output reference continuity.

Missing anchors, invalid signatures, missing timestamps under strict policy, revoked keys, changed snapshots, tampering, or broken handoff references fail closed.

## Verifier-side expected run identity

A verifier host may set the optional `expected_run_id` trust-policy field (or the
same field in the CLI trust configuration). When configured, the verifier compares
it with `archive.json` before accepting the archive and rejects a mismatch with
`archive_run_id_mismatch`. Blank or non-string values are invalid.

This binds an audit request to the run the caller intended to inspect and prevents
an older, otherwise valid archive from being substituted for that expected run.
The field is optional for backward compatibility; deployments that need this
protection must provision it from an independently trusted workflow/request
context, not copy it from the archive being checked.

This is not global one-time replay prevention. An offline verifier with no
persistent acceptance ledger cannot know whether the same correctly identified
archive was verified or accepted previously. Preventing duplicate acceptance
requires caller-managed durable state (for example, recording accepted run IDs
and refusing duplicates).

## Security limitations

- The history anchor key and TSA CA bundle must be provisioned independently by the verifier host. Copying them from the archive would defeat the trust boundary.
- A signed history proves integrity relative to the trusted anchor; it does not prove that lifecycle events were truthful when recorded.
- Evidence hashes authenticate the archived bytes, not the truth of observations contained in those bytes.
- This is retrospective offline audit only. A successful report never authorizes live runtime handoff, Skill execution, production changes, or external actions.
- Stage signatures bind the recorded `actions_taken` claims, including approval IDs and scopes, but the host approval records used by live `handoff_runtime` are not archived or independently authenticated. Offline verification therefore cannot prove that a referenced approval existed, was unexpired, or matched the action scope at execution time. The live runtime still checks those host-supplied records before accepting the stage result.
- If independent retrospective proof of authorization is required, a future archive format must include a host-authenticated approval attestation bound to the run, stage, action, exact scope and expiry. A Skill-signed action claim alone is not such an attestation.
- The verifier accepts optional host policy field `expected_ai_toolbox_revision` (a full 40-character lowercase Git commit SHA). When supplied, it rejects archives whose `archive.json` revision differs and reports the comparison. This only checks a metadata claim against the host pin; it does not prove that the runtime actually executed that revision. Independent execution provenance still requires a host-authenticated runtime attestation bound to the run and stage.
- The verifier does not contact a public TSA, registry service, server, or external runtime.


## Exporting a verifier-compatible archive

Use `scripts/runtime_archive_export.py` when the run result and its evidence files have already been written to a staging directory. Supply an explicit archive-path-to-source-path map; the exporter derives and enforces the required paths from the contract, stage integrity bundles, registry key references, and registry history.

```python
from pathlib import Path
from runtime_archive_export import create_cryptographic_runtime_archive

report = create_cryptographic_runtime_archive(
    source_root=Path("run-staging"),
    destination=Path("portable-run"),
    metadata=run_metadata,
    files=explicit_archive_file_map,
)
```

The exporter rejects missing stage timestamps, missing evidence, unexpected files, path traversal, symlinks, incomplete stages, mismatched signed run contexts, and private-key material. It does not discover files recursively or create signatures/timestamps; those must already exist and be explicitly supplied. The returned report confirms package file integrity only. Run `verify_runtime_archive_cryptographically` separately with host-provisioned trust roots to authenticate the archive.


## End-to-end verification test

`TESTS/test_runtime_archive_end_to_end.py` exercises the complete local pipeline with temporary Ed25519 signer and history-anchor keys plus an ephemeral local RFC 3161 TSA:

1. Execute the four-stage workflow through the adapter protocol.
2. Sign each stage result and evidence manifest; timestamp each exact signature.
3. Build and sign a registry-history checkpoint; timestamp the anchor signature.
4. Export the explicit evidence set into the portable archive layout.
5. Verify the archive using only host-supplied history-anchor and TSA trust roots.
6. Alter a stage signature while updating the package manifest and confirm that cryptographic verification still fails.

The test uses synthetic stage fixtures and local OpenSSL-generated keys/certificates. It does not call a public TSA, use production keys, perform real Skill/LLM actions, or require a server. A passing test demonstrates protocol and cryptographic integration in this controlled fixture; it does not establish that the synthetic evidence is truthful or that an arbitrary machine already trusts the supplied roots.


## Local command-line workflow

The local CLI wraps the existing exporter and cryptographic verifier; it does not introduce another archive format or trust mechanism. It requires Python 3.12 and the repository's existing runtime dependencies.

### 1. Prepare an explicit export request

Create a JSON file such as `export-request.json`:

```json
{
  "source_root": "./run-staging",
  "destination": "./portable-run",
  "metadata": {
    "run_id": "run-2026-001",
    "workflow_id": "four-stage-workflow",
    "stage_ids": ["stage-one", "stage-two", "stage-three", "stage-four"],
    "skill_ids": ["skill-one", "skill-two", "skill-three", "skill-four"],
    "personal_ai_library_revision": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "ai_toolbox_revision": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "created_at": "2026-11-28T10:00:00Z",
    "run_status": "completed",
    "verification_policy": {"require_trusted_timestamp": true}
  },
  "files": {
    "workflow/contract.json": "workflow/contract.json",
    "workflow/stages/stage-one.json": "workflow/stages/stage-one.json"
  }
}
```

The example file map is intentionally abbreviated: the request must explicitly map every required stage result, stage timestamp, evidence file, registry key, registry snapshot, history record, checkpoint, anchor, and anchor timestamp. Use the actual stage and Skill IDs from the contract. The exporter rejects incomplete or extra mappings and never scans the staging directory. It applies the runtime archive resource limits: at most 10,000 data files, 10,000 directories, 64 MiB per file, and 512 MiB total archive size. The exporter also caps cumulative preflight reads (including repeated JSON inspection and the full source scan) at 1 GiB. These limits are enforced during preflight, packaging, and offline verification.

Run:

```bash
python scripts/runtime_archive_cli.py export --request export-request.json
```

The export report confirms package integrity only; it is not cryptographic verification.

### 2. Provision trust roots on the verifier machine

Copy the history-anchor **public** key and TSA CA certificate bundle to a trusted location on the verifier machine through an independent, authenticated process. Do not copy trust roots out of the archive and do not place private keys in the trust configuration.

Create `host-trust/trust-config.json`:

```json
{
  "history_anchor_public_key": "history-anchor-public.pem",
  "history_anchor_key_id": "registry-anchor-2026",
  "expected_history_log_id": "security-key-lifecycle",
  "expected_archive_verification_policy_version": 2,
  "timestamp_ca_file": "tsa-roots.pem",
  "timestamp_untrusted_chain_file": "tsa-intermediates.pem",
  "historical_tsa_crl_file": "tsa-historical.crl",
  "current_tsa_crl_file": "tsa-current.crl",
  "require_trusted_timestamps": true,
  "require_tsa_revocation": true,
  "expected_run_id": "run-2026-001"
}
```

Trust file paths may be absolute or relative to the trust configuration file. The CLI rejects missing files, symlinks, unknown configuration fields, invalid policy types, and private-key PEM material. The TSA intermediate chain is optional; the anchor public key and TSA CA bundle are required.

### 3. Compute the version-2 host pins

Before configuring a version-2 verifier, compute the three pins from independently authenticated files. The registry input must be a trusted copy obtained through a separate authenticated channel and confirmed to be byte-for-byte identical to the registry that the verifier will audit. Do not treat a registry copied only from an unverified archive as trusted.

Run on the verifier host (or another trusted provisioning workstation):

```bash
python scripts/runtime_archive_cli.py pins \\\
  --registry-file ./trusted-source/registry.json \\\
  --timestamp-ca-file ./host-trust/tsa-roots.pem \\\
  --history-anchor-public-key ./host-trust/history-anchor-public.pem
```

The command prints JSON fields ready to copy into `trust-config.json`. The registry and TSA pins cover exact file bytes; the history-anchor pin covers the SHA-256 digest of the public key's DER SubjectPublicKeyInfo (SPKI). The command accepts public trust material only and never exports or reads a private key. It performs local hashing and uses the existing OpenSSL executable for SPKI conversion; it makes no network requests.

Add the resulting fields to `trust-config.json`:

```json
{
  "registry_sha256": "<computed registry pin>",
  "timestamp_ca_sha256": "<computed TSA bundle pin>",
  "history_anchor_public_key_spki_sha256": "<computed SPKI pin>"
}
```

Keep the provisioning source and the verifier's actual trust files under the same change-control process. Recompute and review pins whenever a trust root, TSA bundle, or registry version is intentionally rotated.

### 4. Transfer and verify offline

Transfer only the completed archive directory and the independently provisioned verifier trust material. On the verifier machine run:

```bash
python scripts/runtime_archive_cli.py verify \\
  --archive ./portable-run \\
  --trust-config ./host-trust/trust-config.json \\
  --report ./verification-report.json
```

Exit code `0` means the requested operation completed and the report was written. A nonzero exit code means the request or verification failed; treat the archive as unverified. Without `--report`, the JSON report is printed to standard output. Error messages go to standard error.

### Operational boundaries

- Export and verification are local filesystem operations; the CLI does not contact a public TSA, registry, server, or external runtime.
- The export request's file map is an explicit allowlist, not a discovery pattern.
- Trust roots come from the verifier host, never from the archive.
- Successful cryptographic verification is retrospective `offline_audit_only`; it does not authorize Skill execution, live runtime handoff, or external actions.
- The CLI provides explicit export, pin-computation, and offline verification commands. It does not provide automatic run-staging discovery, trust-root rotation, or a full revocation/expiry policy manager.


## RFC 3161 TSA certificate-time validation

RFC 3161 verification extracts the token's candidate `genTime`, converts it to a Unix
timestamp, and passes it to OpenSSL `ts -verify -attime`. The time is used only as
the certificate-chain validation instant; it is not trusted until OpenSSL verifies
the token signature and confirms that the token's message imprint matches the exact
archived signature bytes. A modified or forged `genTime` therefore cannot pass
verification merely by selecting a convenient historical date.

The verifier checks the TSA signer certificate chain against the independently
provisioned host trust bundle at that historical instant. The optional untrusted
certificate file may provide the TSA signer and intermediate certificates, but it
cannot establish trust by itself. OpenSSL's timestamp verification also enforces
the timestamp-signing certificate purpose/EKU requirements.

### TSA certificate revocation checks

The offline verifier supports two independently provisioned PEM CRLs when the host
sets `require_tsa_revocation: true`:

- `historical_tsa_crl_file` must be signed by the TSA certificate issuer and its
  validity interval must cover the token's authenticated `genTime`. OpenSSL checks
  the CRL signature, issuer chain, CRL validity window, and whether the TSA signer
  was revoked at that historical instant.
- `current_tsa_crl_file` must be signed by the issuer and be fresh at audit time:
  `thisUpdate <= audit_time < nextUpdate`. Its signature and the TSA certificate's
  current revocation status are checked against the host trust bundle. This is a
  conservative compromise policy: a currently revoked TSA certificate is rejected
  even if its revocation date is later than the archived timestamp.

The TSA signer certificate is extracted from the signed CMS timestamp token; the
verifier does not accept a caller-selected certificate as the revocation subject.
The verifier also enumerates the non-root certificates embedded in the token and
provided in the host-supplied untrusted chain. Each candidate certificate is
independently path-validated to the host trust bundle and checked as the target of
OpenSSL `verify -crl_check`. This checks the TSA signer and each supplied
intermediate against the CRL issued by that certificate's issuer. Exact
certificates already present in the host trust bundle are treated as trust anchors
and are not checked for revocation. The verifier deliberately does not use
`-crl_check_all`, which would also require a CRL for the root trust anchor.

Both CRL paths accept PEM bundles containing multiple `X509 CRL` entries. Every
CRL entry in a bundle must have a validity interval covering the relevant
historical `genTime` or current audit time. OpenSSL selects the issuer-matching
CRL while validating each certificate. Supply the complete issuer CRL set needed
for the TSA path: typically the TSA issuer's CRL and, when an intermediate CA is
present, the root issuer's CRL for that intermediate. CRL bundles and trust roots
remain independent host inputs and cannot bootstrap trust from archive contents.
Missing, stale, future-dated, wrongly signed, or revoking CRLs fail closed when
the policy is required.

The current-status pass uses OpenSSL `-no_check_time` so an expired TSA leaf or
intermediate can still be checked for revocation. CRL freshness is checked
separately against the audit clock. Historical certificate-chain validity and
timestamp EKU are still checked by the RFC 3161 verification pass at `genTime`.
This does not establish current validity of an expired certificate; it establishes
revocation status for each supplied non-root certificate in the validated TSA
chain. Unrelated or ambiguous certificates in the supplied untrusted chain may
cause verification to fail closed rather than being silently ignored.

If `require_tsa_revocation` is omitted or false, timestamp verification remains
compatible with the earlier timestamp-only policy and the report explicitly says
that TSA revocation was not required. No OCSP or online CRL retrieval is performed.

## Trust lifecycle negative-test coverage

The archival verification test suite also exercises fail-closed cases with ephemeral local fixtures:

- A signing key whose validity window ended before the TSA-authenticated signature time is rejected, even when the signer-provided creation time claims an earlier date.
- A timestamp token verified against a substituted, independently generated TSA root is rejected.
- Missing evidence referenced by the signed evidence manifest is rejected.
- TSA CRL tests verify valid historical/current CRLs, reject a TSA certificate revoked after timestamp issuance under the conservative current-status policy, reject a certificate already revoked at genTime, and fail closed on stale or tampered CRLs.
- Existing lifecycle tests continue to reject revoked signing keys, signatures outside a retired key's validity/retirement window, inconsistent registry snapshots, and altered history checkpoints.

Revocation is intentionally conservative: once a key is recorded as revoked in the authenticated history/current registry, archival verification rejects signatures from that key even if a timestamp predates the recorded revocation. This is the current compromise-response policy; it avoids treating a possibly compromised key as safe merely because a token claims an earlier signing time.

These tests use generated local keys and a local RFC 3161 TSA fixture only. They do not contact an external TSA or require network services.


## Versioned verification policy

New cryptographic archives may declare `verification_policy_version: 2` in `archive.json`. Version 2 requires both `verification_policy.require_trusted_timestamp: true` and `verification_policy.require_tsa_revocation: true`. The exporter rejects a version-2 archive request that omits either requirement or declares an unsupported policy version.

The verifier does not trust the archive to select its own policy version. The host must set `expected_archive_verification_policy_version` to integer `1` or `2`; the archive metadata must match that independently configured value. A missing metadata version is treated as legacy version 1 only when the host explicitly expects version 1. This prevents an archive producer from downgrading a version-2 archive by editing `archive.json` and rebuilding the ordinary package manifest.

For host-expected version 2, timestamp and TSA/intermediate-CA revocation checks are mandatory even when the host configuration omits these flags or sets them to false. All three host trust pins are mandatory, and both historical and current issuer CRL bundles must be provided by the verifier host; otherwise verification fails closed. The verifier derives strict pin enforcement from the host-selected version, not from the untrusted archive metadata.

The archive manifest detects accidental changes to archive files but is not an authenticity signature: an attacker able to modify an archive can also rebuild its manifest. The independently configured policy version and trust pins are therefore part of the trust boundary.

## Relationship to live runtime handoff

The live and offline paths intentionally enforce different temporal and trust policies:

- **Live handoff** (`handoff_runtime.execute_with_adapter`) resolves the currently active signing key from the host's Trust Registry and verifies each stage result as it arrives. When execution-context enforcement is enabled, the signature is bound to the host run ID, workflow, stage, Skill and input reference, with an expiry and maximum-age check. Trusted timestamps are host-configurable; enabling TSA revocation additionally requires the registry-backed key path, run-bound context, a timestamp for every stage, the TSA trust bundle, and both historical/current CRLs. The revocation configuration is preflighted before the adapter is invoked.
- **Offline archive verification** is retrospective and never authorizes a live action. It verifies the signed registry-history anchor and the complete history/snapshot chain, then resolves each signing key against the TSA-authenticated signing time. It does not reject a historical execution context merely because its expiry has passed at audit time; instead it checks that the authenticated TSA `genTime` falls inside the signed context window. Host-selected archive policy version 2 requires timestamps and TSA revocation for the anchor and every stage, plus the three independently provisioned trust pins.
- **Key-state difference:** a key must be active for a new live handoff. An archived artifact may be checked against a key that has since been retired if its authenticated signing time and history prove it was valid before retirement. Revoked signing keys remain rejected by archival verification under the conservative revocation policy.
- **History difference:** live handoff checks current registry state for the signing key. Offline verification additionally checks the signed checkpoint, expected history log ID, historical registry snapshots and key lifecycle events. This is necessary because an offline package must carry enough evidence to reconstruct its historical trust decision without treating its embedded registry as a trust root.
- **Approval evidence difference:** live handoff validates host-supplied approval records against each reported action's stage, action ID, approval ID, exact scope and expiry. The archive authenticates the signed `actions_taken` claim, but does not carry the host approval record itself; an offline report cannot independently prove that the action was authorized. See the limitation above.

These are not interchangeable verification results. A live handoff success is not an offline archive audit, and an offline archive verification never grants permission to execute a Skill or perform an external action. Optional live timestamp/revocation settings preserve the host's configurable runtime policy; strict archive policy version 2 is a separate, explicitly selected retrospective-audit contract.

### Version-2 regression coverage

The regression tests in `TESTS/test_runtime_archive_verification.py` verify that a version-2 archive still requires trusted timestamps and both TSA CRLs when the host attempts to set weaker flags, and that version 2 rejects an archive missing its mandatory TSA-revocation declaration. `TESTS/test_runtime_archive_export.py` verifies that the exporter rejects a version-2 request without the revocation requirement and preserves the required flag when exporting.

These policy-wiring tests use synthetic archive fixtures and mocked cryptographic verifier calls. They do not replace the separate local-OpenSSL/RFC 3161 end-to-end tests, and they do not constitute a production TSA or external-host integration test.
