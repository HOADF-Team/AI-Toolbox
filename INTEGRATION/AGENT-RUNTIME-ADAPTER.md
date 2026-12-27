# Agent runtime adapter

## Purpose and boundary

This protocol connects catalogued Skills to an AI host runtime. It separates three responsibilities:

1. **Toolbox** discovers Skills, prepares stage envelopes, and validates returned artifacts.
2. **Host agent/runtime** loads and reads the canonical SKILL.md, performs the reasoning and task work, and calls the adapter for each stage.
3. **Adapter implementation** is supplied by the host. It may be a model/tool orchestration layer, but is not implemented by this repository.

The reference implementation in scripts/handoff_runtime.py does not call an LLM, execute Markdown Skills, install tools, make network requests, or perform external actions. Its tests use a deterministic mock adapter. Passing those tests proves protocol mechanics only.

## Lifecycle

1. The host AI planner proposes relevant Skills and emits an explicit selection document. Validate it using [Skill Selection](SKILL-SELECTION.md) before choosing the reviewed workflow contract. Selection validation checks structure and declared rationale, not semantic relevance.
2. Load CATALOG/skill-tools.json and confirm each skill_id exists.
3. Resolve the canonical manifest under skills/<skill-id>/SKILL.md in a trusted checkout of HOADF-Team/Personal-AI-Library. Supply the full 40-character commit SHA of that checkout as skills_revision. The envelope carries an immutable GitHub file reference for each Skill. Missing manifests stop planning.
4. Optionally run scripts/run_skill_preflight.py in the actual target runtime when tool availability matters. Preserve its report and environment identity. Do not interpret another machine's inventory as the user's local availability.
5. Build ordered stage envelopes. Each envelope identifies the task, stage, Skill, manifest path, prior output reference, required fields, constraints, and approval state.
6. The host agent reads the manifest and performs that stage. The agent returns a structured stage-result object.
7. Validate the response, stop on failed/blocked/invalid output, and pass only the validated output reference to the next stage.
8. Validate the complete chain with scripts/handoff_contract.py and aggregate a final workflow report.

## Envelope and result contracts

The envelope contains workflow/task identity, stage and Skill IDs, canonical manifest path, prior output reference, required outputs, constraints, and requested/granted/missing approvals.

A stage result contains stage and Skill IDs, status (completed/blocked/failed), input_ref, non-empty output_ref, domain fields required by the workflow contract, a non-empty evidence array with location and observation, provenance.execution_mode, provenance.skill_manifest_ref, provenance.agent, a required artifact_provenance envelope, and actions_taken. The runtime validates the envelope structure and binds its producer Skill/revision, source revision, input reference, and payload stage/Skill/output reference to the current stage result. The manifest ref must exactly match the pinned commit and path in the stage envelope. Use an empty actions_taken array when no action was performed.

Every action record must include stage_id, action, approval_id, and the complete scope object. Approval records are nested by stage ID and action and must contain matching stage_id/action, a non-empty approval_id, scope.target_ref, scope.operation, and timezone-aware expires_at. The runtime rejects expired or malformed approvals before invoking the adapter. After the adapter returns, every recorded action must exactly match the approval ID, stage, and full scope object; changed target, operation, or resource is rejected. Legacy unscoped approval IDs do not authorize actions. Approval does not make an unsafe action automatically appropriate: host policy must still evaluate scope, reversibility, and user intent. Report recommendations separately from actions actually performed.

## Approval boundary

The host must require explicit, scoped user approval before any installation, configuration change, network operation, remote/VPS access, production change, financial transaction, or externally visible action. An absent approval blocks a stage that declares it as required. Never place secrets, API keys, passwords, private keys, or sensitive customer data in envelopes, artifacts, logs, or reports. Do not infer approval from a catalog entry, tool presence, or prior unrelated permission.

The reference engine validates the structure, stage/action binding, scope, and expiry of caller-supplied approval records, and verifies that returned action records match those records exactly. It does not authenticate the user, approval channel, clock, target identity, or action execution. The host must authenticate the approval source, protect approval records against tampering, use a trusted clock, and enforce the approved target and operation before performing any side effect. The adapter must treat the envelope's scoped approval as an allowlist and must not broaden it.


### Optional cryptographic integrity policy

A host that has provisioned a trusted Ed25519 public key and local evidence store can enable fail-closed artifact verification by passing `integrity_policy` to `execute_with_adapter`. The policy contains `trusted_public_key`, `trusted_key_id`, and `evidence_root`. Each stage result must then include a signed `integrity_bundle`; the runtime verifies the signature, envelope digest, and evidence-file hashes before accepting the stage. A missing or invalid bundle stops the chain. Without a configured policy, only the existing structural and consistency checks run; no cryptographic verification is claimed. See [Artifact provenance](ARTIFACT-PROVENANCE.md) for the signed bundle format and trust limitations.


### Host-managed signing trust registry

For production host integration, prefer a registry-backed `integrity_policy` with `trust_registry_path`, `key_root`, and `evidence_root`. The runtime resolves the bundle key ID against the registry, checks the public-key fingerprint, active status, validity window, producer scope, and artifact-type scope, then verifies the Ed25519 signature. Revoked or retired keys are rejected. The registry and public-key directory must be protected and authenticated by the host; this repository does not provide key custody or secure policy distribution. See [Artifact provenance](ARTIFACT-PROVENANCE.md) and [the example registry](../SECURITY/trust-registry.example.json).

## Evidence, failure behavior, and limitations

The artifact provenance envelope is required for every stage result. Structural validation checks its schema and binds key identifiers to the stage result; it does not authenticate producer identity, resolve the source revision, or prove evidence. Evidence locations and observations are agent-reported. The adapter checks basic structure and required provenance fields; it does not authenticate evidence, attest model identity, or verify that an action occurred. Use explicit classifications in final reports: **Observed**, **Inferred**, **Recommended**, and **Not checked**.

Unknown Skill IDs, missing manifests, invalid stage results, missing evidence/provenance, mismatched references, and missing approvals must stop the chain. A failed or blocked stage must not silently pass control to a later stage. Preserve partial outputs and the stop reason; do not relabel an incomplete workflow as completed.

No actual LLM/agent invocation is included. No Skill execution, model quality evaluation, or live action is proven by mock tests. The adapter does not independently verify the Skill repository revision or evidence sources. Secret detection is heuristic. The host runtime must implement secure storage, identity, approval collection, isolation, and side-effect enforcement.

## Reference usage

The host calls build_workflow_plan() with the contract, Skill map, trusted Personal-AI-Library checkout root, task description, task reference, and full 40-character skills_revision commit SHA. It then supplies execute_with_adapter() with its own adapter callable. That callable is responsible for loading and reading the canonical Skill manifest and returning a structured result. The Toolbox provides no LLM implementation.

## Measuring planner selection quality

For an external planner evaluation exchange, use [External AI runtime benchmark integration](EXTERNAL-RUNTIME-BENCHMARK.md). The benchmark bridge exports gold-label-free requests and scores complete response bundles from a separately operated host. It does not invoke or authenticate an LLM.


### Creating signed bundles

Use [Artifact signing](ARTIFACT-SIGNING.md) to create the Ed25519 integrity bundle after resolving the active key through the host-managed trust registry. The helper does not store or manage private keys and does not prevent cross-run replay.


### Replay-resistant signature policy

For signed stage results, the host should generate a unique run ID once per workflow execution and configure `require_execution_context=True`, that `run_id`, and a bounded `max_signature_age_seconds` in the integrity policy. The signing helper then binds each signature to the workflow ID, stage ID, Skill ID, and exact input reference, with signed issue/expiry times. A signature from a different run or stage, or one outside its validity window, blocks the stage. If this policy is not enabled, the legacy signature format remains compatible but replay protection is not claimed. The host is responsible for unique run-ID generation and non-reuse.


### Archival verification is not runtime authorization

Use `scripts/archival_verification.py` only when auditing stored artifacts signed by a planned-retired key. It checks the signed timestamp against the original key validity and `retired_at` record. Revoked keys are always rejected. An `archived_verified` result is historical evidence only and must never be treated as a newly completed live Skill stage. See [Artifact provenance](ARTIFACT-PROVENANCE.md).


### Bind the complete stage result to its provenance envelope

The host adapter must compute `stage_result_sha256(result)` from the complete stage-result object before adding `artifact_provenance` or `integrity_bundle`. Store the digest in `artifact_provenance.payload.stage_result_sha256`. The digest covers all stage-result fields, including status, evidence claims, actions taken, output references, and domain-specific results; it excludes only `artifact_provenance`, `integrity_bundle`, and the runtime-generated `integrity_verification` field to avoid a circular digest. The runtime recomputes the digest and rejects any mismatch. When cryptographic integrity policy is enabled, the provenance envelope containing this digest is then signed, binding the complete result to the signature.

This detects post-signing changes to the stage-result object. It does not prove that the original agent-reported claims are true.


### Approval enforcement at execution time

The reference runtime re-derives each stage's required approvals from the workflow contract passed to execute_with_adapter; it does not trust a plan's cached missing_approvals or granted_approvals fields. Approval input is nested as stage_id → action → record. Each record binds stage_id, action, approval_id, scope (including target_ref and operation), and a timezone-aware expires_at. The adapter is not called until every approval required by that exact stage is present, well-formed, and unexpired. Returned action records must repeat the exact stage, approval ID, and complete scope. An approval for another stage, another target, another operation, or an expired time window cannot authorize the action. This is a deterministic contract check, not authentication: the host must authenticate the approver and approval channel, protect the records, and enforce scope before any side effect.


### Run-bound, single-use approval mode (schema v2)

The reference runtime supports an opt-in strict approval mode. Enable it by passing all three arguments to `execute_with_adapter()`: a persistent `ApprovalConsumptionStore`, an independently generated `execution_context` containing non-empty `run_id`, `workflow_id`, and `task_ref`, and an `approval_verifier` callback supplied by the trusted host. Supplying only part of this configuration fails closed before the adapter is invoked.

Each required approval in strict mode must use `schema_version: "2.0"` and contain a non-empty `issuer`, timezone-aware `issued_at`, the existing expiry and stage/action/scope fields, and a `context` object binding the exact `run_id`, `workflow_id`, `task_ref`, `stage_id`, and `action`. The runtime checks these fields and calls the host verifier with a defensive copy of the complete approval record. The callback must authenticate the issuer and approval integrity using host-managed trust; a non-empty issuer string alone is not authentication.

After all approvals for a stage pass validation and host verification, the runtime atomically consumes their IDs before calling the adapter. `SQLiteApprovalConsumptionStore` provides a durable local ledger using a SQLite transaction and a unique primary key. Reuse across tasks, runs, process restarts, or concurrent processes sharing the same database is rejected. A failure to access or update the ledger blocks execution. A consumed approval is not restored if the adapter fails, so a new explicit approval is required for a retry. The SQLite store retains one connection for its lifetime, enforces SQLite `DELETE` rollback-journal mode, serializes calls made from multiple threads, and refuses use from a process created by forking the owner process. Call `close()` when the store is no longer needed, or use it as a context manager. Replacing the database pathname after initialization cannot redirect the retained connection to a different database; the operation fails closed if SQLite can no longer safely write through the original pathname. This does not replace the host's requirement to protect the database directory and backups from untrusted writers.

The host must keep the database on a trusted local filesystem, protect its directory and backups from unauthorized access or rollback, and share the same ledger across all runtime workers that enforce the same approval namespace. Do not use network filesystems with unreliable SQLite locking or an in-memory database. Restoring an old database backup can re-enable replay and is outside the store's guarantee. The runtime cannot guarantee that an external side effect itself occurs exactly once; adapters still need idempotency and their own side-effect controls. Legacy mode remains compatible but does not claim run binding or replay prevention.


The reference planner resolves `skills/<skill-id>/SKILL.md` beneath the supplied checkout root and rejects symlinks in any path component, missing files, non-regular files, and paths that resolve outside the checkout. The host must still provision a trusted checkout and independently ensure its Git HEAD is the exact `skills_revision` supplied to the planner; this local path check does not authenticate the checkout's commit or file contents.
