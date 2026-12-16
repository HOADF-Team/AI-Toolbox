# ISSUE-013 — External Skills map drift after v0.3.0 expansion

**Type:** cross-repository integration consistency defect  
**Status:** FIXED (mapping updates prepared; CI evidence pending)  
**Components:** `CATALOG/SKILL-MAP.md`, `CATALOG/skill-tools.json`, Skills compatibility workflows

## Finding

Post-merge CI on AI-Toolbox main `915922561082afc1b6a87fc37d8af243f888a025` failed because the validator discovered four Skills in the canonical external repository that were absent from both AI-Toolbox mapping files:

- `ai-product-visuals`
- `ai-video-production`
- `creative-portfolio-workflow`
- `product-infographics`

The mapping header still described 32 Skills from Personal-AI-Library `v0.2.0`, while the compatibility workflow clones the current external `main`. External main at `7dc5ab06f3a38ca5427f18dc332991e97967f942` prepared `v0.3.0` and contains 36 `SKILL.md` files.

## Purpose assessment

Reviewed the four complete `SKILL.md` manifests and the relevant AI-Toolbox tool records.

- `ai-product-visuals`: AI-generated product scenes with strict identity checks. Existing GIMP, ImageMagick and ExifTool help inspect/edit outputs; they do not provide AI image generation.
- `ai-video-production`: script/storyboard, AI video generation, assembly and export. FFmpeg supports media processing and encoding, not AI video generation.
- `creative-portfolio-workflow`: asset/version/rights/approval/publication tracking. Git and ExifTool are useful supporting tools; publishing is platform-specific.
- `product-infographics`: fact-checked product-card planning and image layout/export. GIMP, ImageMagick and ExifTool cover local editing and metadata checks.

These are workflow instructions, not four new standalone software dependencies. AI generation and publishing are service/runtime capabilities. No new tool records or packages should be invented for them.

## Root cause

The validator correctly enforces exact mapping coverage for the external repository's current `main`. The human-readable map metadata and both mapping files had not been updated after the external Skills repository expanded from 32 to 36 entries.

## Correction

- Update the map source metadata to the observed 36-Skill external commit.
- Add all four Skills to the human-readable map with clear boundaries between local tools and external/built-in services.
- Add all four IDs to the machine-readable map. Recommendations remain advisory; no external service is represented as an installed catalog tool.
- Do not change the validator or weaken its exact-coverage requirement.

## Verification

- Existing validator compares discovered Skill IDs against both mapping files and checks duplicates and unknown tool IDs.
- Run the focused Skill-map validation against the canonical external repository in CI.
- Run catalog validation and the complete required PR CI.
- After merge, verify all required post-merge workflows on the exact new main SHA.

No security vulnerability was confirmed. This is a CI compatibility failure caused by mapping drift.
