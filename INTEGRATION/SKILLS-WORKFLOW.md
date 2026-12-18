# Skills integration

This repository is the tool inventory and verification layer for the organization's Skills.

- Skills describe workflows and decision rules: [HOADF-Team/Personal-AI-Library](https://github.com/HOADF-Team/Personal-AI-Library) (36 Skills in the current development collection; the latest published release v0.2.0 contains 32 Skills).
- Tool records describe concrete software, provenance, licenses, installation requirements, verification evidence and limitations.
- The [Skill → Tool map](../CATALOG/SKILL-MAP.md) connects Skills to relevant tool capabilities.
- The machine-readable [Skill dependency map](../CATALOG/skill-tools.json) and [preflight checker](../scripts/check_skill_tools.py) compare declared prerequisites with current-runtime inventory evidence.
- Run the complete non-mutating preflight with one command: python scripts/run_skill_preflight.py --skill crypto-security --pretty.
- Multi-Skill tasks use the [declarative handoff protocol](HANDOFF-PROTOCOL.md), the [host agent runtime adapter](AGENT-RUNTIME-ADAPTER.md), and scripts/validate_handoff_chain.py / scripts/handoff_runtime.py.

## Required behavior

For each task, select only relevant Skills and inspect their instructions. Run the one-command preflight in the actual execution target, then review the report's inventory evidence, catalog matches, and required prerequisite groups. Treat recommended tools as advisory. Inspect matching Toolbox records, verify version/platform compatibility, and perform task-specific checks before relying on a tool. A catalog status or CI result does not prove availability on the user's device. Reuse suitable installations; review source/license/security before adding dependencies; and record evidence honestly. Before a high-impact side effect, require separate explicit approval immediately before the action. This includes deletion, bulk or irreversible changes; publication or external sending; permission changes; financial operations and paid resource consumption; production deployments/configuration changes and critical-service stop/restart; firewall, routing, network-exposure and remote-access controls; cryptographic keys, certificates, signing identities, trust registries and trust policies; database/data migrations; and backup, retention or recovery policy changes. The approval request must identify the exact target/service, environment, change and scope, and material consequences such as downtime, data loss, access lockout or inability to recover. Show a preview/dry-run when available; obtain approval again if the target or impact changes materially.

The preflight does not install software, intentionally change configuration, make network requests itself, scan remote hosts, or execute Skill workflows. It does execute detected PATH binaries with fixed version/help arguments; those binaries are not sandboxed and may have tool-specific side effects or network behavior. Run it only in a trusted environment with a trusted PATH. Python modules are checked with find_spec; Node packages are resolved without loading package code. It reports only the process environment in which it runs. A detected executable/module is not proof of functional correctness, credentials, or external service access.

## Runtime-facing multi-Skill workflow

The host agent chooses an explicit workflow contract, resolves each Skill ID against CATALOG/skill-tools.json, reads the canonical SKILL.md from a trusted Personal-AI-Library checkout, and uses scripts/handoff_runtime.py to prepare stage envelopes and validate adapter responses. The host—not this repository—supplies the actual LLM/agent adapter. The reference tests use a deterministic mock and do not execute Skills or an LLM.

The adapter stops on missing manifests, invalid results, failed/blocked stages, broken references, or missing approvals. The host must enforce separate, immediate, action-specific approval before installation or high-impact configuration changes; production deployment/configuration and critical-service stop/restart; network/remote-access, firewall or routing changes; key, certificate or trust-policy changes; database/data migrations; backup/retention/recovery policy changes; financial transactions; paid resource consumption; or externally visible actions. A deterministic handoff contract does not itself prove that host approval was obtained or technically enforced. Reports distinguish Observed, Inferred, Recommended, and Not checked.

The synthetic reference workflow remains non-operational. It does not execute fixture code, install fixture dependencies, connect over SSH, access a VPS, revoke credentials, or change production. Credential revocation and host isolation are recommendations only; positions and orders are not automatically liquidated or cancelled.

Do not store credentials, customer data, proprietary product source code or private project assets in this public repository. Keep this repository focused on reusable tool metadata and approved generic test procedures.
