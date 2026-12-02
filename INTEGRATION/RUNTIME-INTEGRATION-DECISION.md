# Runtime integration decision boundary

Status: architecture decision record. This records what the repository supports today; it does not select or claim a production host integration.

## Decision

AI-Toolbox remains host-neutral. It defines interfaces and validates data supplied by an external host, but it does not own model execution, Skill execution, provider credentials, or the host's process lifecycle.

No concrete production host/runtime is currently selected or verified by this repository.

## Evidence in the repository

- `INTEGRATION/AGENT-RUNTIME-ADAPTER.md` assigns model reasoning and Skill execution to an external host agent. The adapter implementation is supplied by that host.
- `INTEGRATION/PROVIDER-NEUTRAL-RUNTIME.md` defines a provider-neutral interface; the concrete model transport is supplied by the host.
- `INTEGRATION/LOCAL-OLLAMA-RUNTIME.md` describes Ollama as an optional implementation path and explicitly says that no concrete Ollama transport or observed local model connection is included.
- The reference handoff adapter uses an injected callable and deterministic mock tests. Those tests validate protocol mechanics, not a live model or Skill execution.

## Consequences

1. Do not make Ollama, a cloud provider, a desktop agent, or a server runtime a mandatory dependency without a separately approved integration target.
2. Do not claim that AI-Toolbox itself executes Skills or observes a real host process.
3. Keep runtime attestation as a host integration contract until a concrete host controller is identified and can independently control launch, lifecycle observation, and signing-key custody.
4. A future adapter must demonstrate that the untrusted agent cannot access the attestation key or ask it to sign arbitrary statements.
5. Host-specific transport and credentials stay outside the core library unless a future decision explicitly changes this boundary.

## Gate to select a concrete integration

A concrete integration proposal must identify:

- the actual host application and supported version/platform;
- who controls process launch and termination;
- how immutable AI-Toolbox and Skill checkouts are resolved and verified;
- how the controller observes exact input/output bytes and process lifecycle;
- where attestation keys live and how they are provisioned, rotated, and revoked;
- how the verifier challenge ledger is persisted and how offline verification receives trustworthy acceptance evidence;
- the privacy, network, cost, and operational constraints of the target host;
- reproducible integration tests that do not rely solely on a mock adapter.

Until these facts are established, the correct status is **host-neutral interface available; concrete runtime integration not selected; runtime execution not independently attested**.
