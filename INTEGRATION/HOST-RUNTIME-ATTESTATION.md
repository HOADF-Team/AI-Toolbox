# Host-authenticated runtime execution attestation

Status: protocol requirements / design boundary. This document does not claim that a host attestor or a production attestation key is implemented in AI-Toolbox.

## 1. Purpose

The current handoff adapter validates data returned by an injected adapter. Stage signatures authenticate signed bytes and key possession; RFC 3161 timestamps authenticate when signature bytes existed. Neither mechanism independently establishes that a particular AI-Toolbox revision, Skill, agent, or process actually executed.

This protocol defines the evidence a future trusted host integration must produce before a runtime archive may claim independently authenticated execution provenance.

## 2. Security claims and limits

A valid host attestation may establish that a trusted host execution controller:

- accepted a verifier-issued, single-use challenge;
- resolved the expected immutable AI-Toolbox and Skill revisions from trusted sources;
- launched a specified execution unit under its supervision;
- observed the execution unit's lifecycle and captured the declared input/output digests;
- signed a statement binding those observations to one workflow run and stage.

It does **not**, by itself, prove that an LLM reasoned correctly, that a remote model provider used a particular internal model build, that the Skill instructions were followed semantically, or that reported real-world actions occurred.

A software signing key on an ordinary host provides host-authenticated evidence only under the assumption that the host controller and its key custody are trustworthy. Resistance to a compromised OS, hypervisor, or administrator requires a separately specified hardware-backed measurement and remote-attestation profile (for example, TPM/TEE-backed keys and verified measurements). Do not label a software-only signature as hardware or remote attestation.

## 3. Trust roles

- **Verifier:** creates a cryptographically random challenge, supplies expected run/stage identity and policy, verifies the response, and durably records consumed challenge IDs.
- **Host execution controller:** trusted component that resolves pinned sources, launches and supervises the execution unit, captures observed lifecycle and content digests, and alone can use the host-attestation signing key.
- **Execution unit:** agent, process, container, or job being supervised. Its own claims are untrusted until checked by the controller.
- **Archive exporter:** packages the attestation as evidence. It is not an attestor and must not create or rewrite the signed statement.

The controller and signing key must be outside the control of the untrusted adapter. If the adapter can ask the key to sign arbitrary statements, the attestation boundary is defeated.

## 4. Challenge-response and lifecycle

1. The verifier creates a fresh unpredictable challenge (at least 256 bits), a unique challenge ID, and an expiry. It stores the challenge as pending in durable state.
2. The host controller receives the challenge together with independently supplied expected values: run ID, workflow ID, stage ID, Skill ID, AI-Toolbox repository/revision, Skill repository/revision, and input content digest.
3. The controller resolves revisions from authenticated immutable checkouts, verifies the checkout commit IDs, and records the exact executable/runtime identity it can observe. Mutable branch names are not acceptable identities.
4. The controller launches the execution unit and records process/job/container identity, launch parameters relevant to the execution boundary, start time, and the digest of the exact input bytes delivered.
5. The controller supervises termination and captures exit/status information and the digest of exact output bytes returned to the next stage. A controller must not infer execution from a result JSON submitted after the fact.
6. The controller creates and signs a final statement binding the challenge, run/stage identity, resolved revisions, observed execution identity, input/output digests, lifecycle result, and timestamps.
7. The verifier checks the signature against a host-attestation key independently provisioned by policy, checks every expected field and digest, validates the challenge expiry, and atomically marks the challenge consumed. Reuse, concurrent duplicate acceptance, or a second statement for the same single-use challenge must fail.
8. The archive preserves the exact signed statement, signature, public-key identity/reference, and any required measurement evidence. Offline verification must use independent trust policy and must not trust an embedded key merely because it is in the archive.

A failed, interrupted, or blocked execution must produce a correspondingly non-success status or no successful attestation. Missing attestation is not equivalent to a successful run.

### 4.1 Offline replay boundary

A signed controller statement that contains a fresh challenge proves that the controller signed that challenge-bound statement. It does **not**, by itself, prove that the verifier accepted the challenge only once.

The authoritative single-use decision belongs to the verifier's durable challenge ledger. An online verifier must atomically consume the challenge ID and reject concurrent or subsequent submissions. An offline archive verifier cannot query that live ledger and must not claim global replay prevention merely because the nonce is present or the statement signature is valid.

If offline proof of challenge consumption is required, the protocol must additionally define a verifier-authenticated acceptance receipt (or an independently verifiable append-only ledger inclusion/consistency proof) binding at least the challenge ID, statement digest, acceptance result, and acceptance time. The verifier's receipt key and ledger trust policy must be provisioned independently. Until that mechanism is implemented and verified, offline reports must state that signature and challenge binding were checked but global single-use consumption was not independently established.

An archive-local list of used challenges is not sufficient: an attacker can omit an earlier archive or present the same valid archive to a verifier with no shared durable state. Offline verifiers that need duplicate-acceptance prevention must maintain their own durable accepted-run/challenge ledger and fail closed on duplicates.

## 5. Minimum signed statement fields

The versioned canonical statement must include, at minimum:

- `statement_version` and an explicit canonicalization profile identifier;
- `challenge_id`, `challenge_nonce`, `challenge_expires_at`;
- `run_id`, `workflow_id`, `stage_id`, stage index, and Skill ID;
- AI-Toolbox repository identity and full commit SHA;
- Skill repository identity and full commit SHA, plus the exact manifest path and SHA-256;
- execution controller identity and attestation key ID;
- execution unit type and observed process/job/container identity;
- runtime executable/image identity and digest where available;
- exact input reference, SHA-256, and byte length;
- exact output reference, SHA-256, and byte length (or explicit no-output status);
- observed start/end timestamps with timezone and execution result/exit status;
- digest of the corresponding stage result and the prior-stage attestation digest, if any;
- optional measured-boot/TEE evidence only when a defined hardware-backed profile is actually implemented.

The signature covers the canonical bytes of the complete statement. The algorithm and key type are selected by host policy, not by archive-controlled fields. The verifier must reject unknown critical versions, malformed digests, missing required fields, duplicate JSON keys, non-canonical encodings, and unsupported algorithms.

## 6. Chain and archive binding

For a multi-stage workflow:

- every stage receives its own challenge and attestation;
- stage order and unique IDs must match the independently supplied workflow contract;
- each stage input digest must equal the preceding stage output digest (and the first stage input must match the verifier-approved root input);
- each attestation binds the same run and workflow identity;
- each statement binds the corresponding signed artifact result digest;
- the final run summary, if present, references the ordered attestation digests and is itself signed by the controller.

The archive manifest protects package consistency but is not a trust anchor. The offline verifier must authenticate each statement with host-provisioned keys and validate the complete chain. `archive.json` metadata alone must never satisfy an attestation requirement.

## 7. Required negative tests

Before claiming implementation, test at least:

- altered statement, signature, challenge nonce, run ID, workflow ID, stage ID, revision, process identity, input/output digest, or result digest;
- wrong, unknown, revoked, expired, or out-of-scope attestation key;
- expired, unknown, already consumed, or concurrently replayed challenge;
- duplicate attestations for one challenge or stage;
- missing stage, reordered stage, cross-run stage, broken prior-attestation link, and mismatched input/output digest;
- a result JSON fabricated without a controller-observed launch;
- adapter attempting to access the signing key or request signatures over arbitrary statements;
- controller crash, timeout, nonzero exit, partial output, and missing output;
- archive metadata changed while the signed statement remains unchanged;
- missing attestation under a policy that requires it;
- ordinary software-key profile incorrectly claiming hardware/TEE assurance;
- missing, invalid, mismatched, or replayed verifier acceptance receipt when offline single-use proof is required;
- duplicate archive submission to an offline verifier with and without a durable local acceptance ledger.

Tests must use synthetic fixtures and ephemeral test keys. They must not contact a production host, public model provider, public TSA, or external service.

## 8. Implementation gates

Do not mark this feature implemented until all gates pass:

1. **Threat model:** define trusted host boundary, attacker capabilities, key custody, and whether compromised-host resistance is in scope.
2. **Host interface:** identify the actual supported host/runtime integration and demonstrate that it—not the adapter—controls process launch and lifecycle observation.
3. **Key provisioning:** implement independently authenticated host key provisioning, rotation, revocation, scope, and audit logging.
4. **Challenge ledger:** implement durable, atomic single-use challenge issuance and consumption.
5. **Statement and verifier:** implement strict canonical encoding, signing, verification, policy checks, and fail-closed behavior.
6. **Archive integration:** package exact attestations and verify them offline against independent trust inputs.
7. **Adversarial tests:** pass the negative test matrix, including replay and fabricated-result cases.
8. **Operational evidence:** document a real supported host integration test separately from unit tests and synthetic fixtures.

Until these gates pass, reports must continue to label adapter output as agent-reported and execution provenance as not independently attested.

## 9. Relationship to existing controls

This protocol complements, but does not replace:

- `scripts/handoff_runtime.py` structural and content-bound handoff validation;
- Ed25519 artifact integrity bundles and host trust registry;
- RFC 3161 timestamps for signature-time evidence;
- AI-Toolbox revision comparison in offline archive verification;
- archive manifest and offline cryptographic archive verification.

Those controls answer different questions. A valid artifact signature proves integrity and key possession; a TSA timestamp proves that signature bytes existed by a time; a host attestation is intended to authenticate controller-observed execution under a stated host trust model. None proves semantic correctness or the truth of arbitrary external-world claims.
