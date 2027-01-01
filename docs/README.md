# Documentation index

This page is the short navigation map for people and AI agents. It is not a replacement for the detailed source documents.

## Start here

1. [Project overview](../README.md) — what AI-Toolbox contains and the normal contribution flow.
2. [AI-agent instructions](../AGENTS.md) — repository-specific safety, research, testing, status and contribution rules.
3. [Security policy](../SECURITY.md) — how to report security issues and handle security-sensitive material.
4. [Tool record template](../TOOL-TEMPLATE.md) — required structure for a new or revised tool record.

## Main documentation areas

| Area | Start with | Purpose |
|---|---|---|
| Tool catalog | [CATALOG/README.md](../CATALOG/README.md) | Find tools and understand catalog metadata. |
| Tool records | [TOOLS/](../TOOLS/) | Read a specific tool's reviewed instructions, requirements and evidence. |
| Tests and environment | [TESTS/README.md](../TESTS/README.md) | Understand repository checks and test procedures. |
| Integration | [INTEGRATION/](../INTEGRATION/) | Read cross-tool and Skills integration contracts. |
| Security audit | [WORK-REGISTER.md](security-audit/WORK-REGISTER.md) | Find current audit status and select the next task. |
| Security implementation notes | [Runtime archive publication](security/runtime-archive-publication.md) | Understand the documented archive-publication security boundary. |

## Minimal reading order for an AI agent

- For ordinary tool discovery: read [AGENTS.md](../AGENTS.md), then the catalog, then only the relevant tool record and its references.
- For a security-audit task: first refresh the current GitHub main SHA, open PRs, latest merge and CI; then read [WORK-REGISTER.md](security-audit/WORK-REGISTER.md); then open only the selected issue card.
- Read [audit-plan.md](security-audit/audit-plan.md) only when the method is needed. Read [coverage-matrix.md](security-audit/coverage-matrix.md), [history/](security-audit/history/) and [works/](security-audit/works/) only to verify specific evidence or scenario overlap.
- Do not load every tool card, issue card or historical document by default. Follow links only when the selected task requires them.

## Audit status meanings

The security-audit work register defines the authoritative audit statuses and evidence requirements. In particular, `FIXED` means an implementation change exists but required validation is not yet complete; `PASSED` requires recorded test or CI evidence for the stated scope. A `BLOCKED` item should be resumed only when its documented unblock condition is met.

## Scope note

Documentation status is not a security certification. Tool readiness is limited to the environments and procedures explicitly recorded in each tool record. Unknown or untested facts must remain marked as unknown or not checked.
