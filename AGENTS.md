# Agent instructions for AI-Toolbox

## Mission

Maintain a practical collection of real tools that AI agents can discover, install, verify, and use. The collection complements Personal-AI-Library: Skills describe workflows; this repository describes concrete tools and their verified usage.

## Before searching or adding

1. Search `CATALOG/tools.json` and existing `TOOLS/` records for an equivalent tool.
2. Read the existing tool record and check whether its status and compatibility fit the current task.
3. Identify the actual execution target and run the non-mutating [environment discovery procedure](TESTS/ENVIRONMENT-DISCOVERY.md) when possible. It executes fixed version/help probes for detected PATH binaries, so use only a trusted PATH.
4. Distinguish a catalog record, an executable/module in the current runtime, software on the user's device, and a connector/hosted service. These are not interchangeable.
5. Reuse a suitable existing installation; do not reinstall solely because a catalog record exists.
6. Prefer official upstream sources and documentation.
7. Do not add a tool merely because it is popular. Explain the concrete capability or gap it addresses.

## Research and review requirements

For every candidate, record canonical name and stable ID; official URLs; publisher; license; platforms; dependencies and costs; installation/removal; permissions and security; exact test environment and checks; limitations and verification status. If a fact cannot be verified, write `unknown` or `not checked`.

## Installation and execution safety

- Review unknown installers and binaries before execution; prefer official sources, pinned versions, checksums and isolated environments.
- Do not use root/admin unless necessary and justified.
- Never expose or commit credentials, private keys, cookies or personal data.
- Before a high-impact side effect, require separate explicit approval immediately before the action. This includes deletion, bulk or irreversible changes; publication or external sending; permission changes; financial operations and paid resource consumption; production deployments/configuration changes and critical-service stop/restart; firewall, routing, network-exposure and remote-access controls; cryptographic keys, certificates, signing identities, trust registries and trust policies; database/data migrations; and backup, retention or recovery policy changes.
- The approval request must identify the exact target/service, environment, change and scope, and material consequences such as downtime, data loss, access lockout or inability to recover. Show a preview/dry-run when available; obtain approval again if the target or impact changes materially.
- Do not install software on the user's machine unless asked and the target is clear.
- Never execute the intentionally vulnerable inter-Skill fixture or install its requirements. Use only its JSON and source text as inert test data.
- Treat both handoff validators as deterministic contract checkers, not LLM/Skill executors or production incident-response tools.
- Never represent a recommendation to revoke a credential or isolate a host as an action actually performed. Never liquidate positions or cancel orders automatically.

## Contribution workflow

1. Update one focused tool record and catalog entry where applicable.
2. Include evidence and a repeatable test procedure.
3. Run repository validation; do not claim tests that were not run.
4. Submit changes through a pull request; do not push directly to the default branch.
5. Distinguish research, review, testing and readiness.

## Status rules

- `discovered`: candidate found, not reviewed.
- `reviewed`: source, license, requirements and risks reviewed.
- `tested`: at least one documented test actually ran.
- `ready`: repeatable instructions are available and tested within the stated scope.
- `blocked`: a specific issue prevents safe or reliable use.
- `deprecated`: no longer recommended; explain why.

Never upgrade status based only on a README or repository listing.

## Personal-AI-Library integration

Use the organization's Skills as task workflows and this repository as the tool inventory. The shared procedure is in [INTEGRATION/SKILLS-WORKFLOW.md](INTEGRATION/SKILLS-WORKFLOW.md); the detailed operating workflow is in [Personal-AI-Library](https://github.com/HOADF-Team/Personal-AI-Library/blob/main/INTEGRATION/AI-AGENT-WORKFLOW.md). For multi-Skill work, use the generic [handoff protocol](INTEGRATION/HANDOFF-PROTOCOL.md): define a declarative contract, collect JSON stage artifacts, validate references/evidence/rules, and preserve the generated report. A passing contract is not proof of real Skill execution or factual correctness.
