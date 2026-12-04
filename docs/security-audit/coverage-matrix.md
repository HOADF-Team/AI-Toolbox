# Security audit coverage matrix

Last verified: 2026-12-04
Repository: `HOADF-Team/AI-Toolbox`
Baseline `main`: `91858e6a455b2eee6f8e57ec54bbd1973493a64f`

> Scope note: this is the initial evidence-backed register for the TSA / RFC 3161 / CRL scenarios reviewed in the December 4, 2026 audit. It is not a claim that the entire repository or every PKI requirement has been audited. A `PASSED` status below means the relevant test suite completed successfully in the recorded post-merge GitHub Actions run; it does not mean the whole product is secure.

| ID | Component / condition | Type | Test | Expected result | Actual result / evidence | Commit / PR | Date | Status |
|---|---|---|---|---|---|---|---|---|
| TSA-PURPOSE-001 | RFC 3161 TSA certificate purpose is explicitly enforced | Negative / integration | `TESTS/test_trust_registry_history.py` | Reject a signer chain that does not satisfy timestamping purpose | Post-merge Python quality and security workflows succeeded | `7fb4b39f` / #278 | 2026-12-04 | PASSED |
| TSA-EKU-003 | TSA certificate without timestamping EKU is rejected | Negative / integration | `TESTS/test_trust_registry_history.py`, `TESTS/local_tsa_fixture.py` | Reject a TSA certificate missing the required EKU | Post-merge Python quality and security workflows succeeded | `091b1702` / #279 | 2026-12-04 | PASSED |
| TSA-EKU-002 | TSA EKU profile must not include unrelated purposes | Negative / integration | `TESTS/test_trust_registry_history.py` | Reject non-compliant EKU combinations | Post-merge Python quality and security workflows succeeded | `4020108b` / #280 | 2026-12-04 | PASSED |
| TSA-EKU-001 | RFC 3161 end-to-end verification rejects non-compliant TSA EKU | Negative / integration | `TESTS/test_trust_registry_history.py`, `TESTS/local_tsa_fixture.py` | Reject invalid, missing, non-critical, or mixed timestamping EKU profiles | Post-merge Python quality and security workflows succeeded | `db91dbea` / #281 | 2026-12-04 | PASSED |
| CRL-EXTERNAL-INTERMEDIATE-001 | Revocation checking includes a TSA intermediate supplied externally | Positive / integration | `TESTS/test_trust_registry_history.py` | Verify revocation of the externally supplied intermediate rather than silently omitting it | Post-merge Python quality and security workflows succeeded | `af42806a` / #282 | 2026-12-04 | PASSED |
| CRL-CROSS-SIGN-001 | CRL validation across cross-signed TSA intermediates | Positive / integration | `TESTS/test_trust_registry_history.py` | Validate the applicable issuer CRLs for a cross-signed TSA path | Post-merge Python quality and security workflows succeeded | `f5dd687d` / #285 | 2026-12-04 | PASSED |
| CRL-INDIRECT-PARTITION-001 | Unsupported indirect and partitioned TSA CRLs are rejected | Negative / boundary | `TESTS/test_trust_registry_history.py`, `scripts/trust_registry_history.py` | Fail closed for unsupported CRL scope semantics | Post-merge Python quality and security workflows succeeded | `8f1cab62` / #286 | 2026-12-04 | PASSED |
| CRL-IDP-001 | Scoped Issuing Distribution Point CRLs are rejected | Negative / boundary | `TESTS/test_trust_registry_history.py`, `scripts/trust_registry_history.py` | Reject CRLs whose IDP restricts applicability beyond supported issuer-wide scope | Post-merge Python quality and security workflows succeeded | `9bddb520` / #287 | 2026-12-04 | PASSED |
| CRL-ISSUER-KU-001 | CRL issuer must have cRLSign Key Usage | Negative / boundary | `TESTS/test_trust_registry_history.py` | Reject a CRL issuer certificate without cRLSign | Post-merge Python quality and security workflows succeeded | `62cc575e` / #288 | 2026-12-04 | PASSED |
| CRL-ISSUER-CA-CONSTRAINTS-001 | CRL issuer CA constraints and pathLenConstraint are enforced | Negative / boundary | `TESTS/test_trust_registry_history.py` | Reject CA:FALSE issuer certificates and invalid subordinate CA paths | Post-merge Python quality, security and SBOM workflows succeeded | `91858e6a` / #289 | 2026-12-04 | PASSED |
| TSA-CMS-UNRELATED-CERT-001 | Unrelated certificate embedded in TSA CMS must not alter signer path or revocation result | Positive / integration / regression | `TESTS/test_trust_registry_history.py` | Verify a valid timestamp while ignoring an unrelated embedded CMS certificate | PR CI succeeded, but implementation review identified ambiguous certificate matching and over-inclusion of external-chain certificates; no merge or acceptance yet | `353bdc1f` / #283 | 2026-12-04 | IN_PROGRESS |

## Open findings and uncovered work

- **TSA-CMS-UNRELATED-CERT-001:** do not mark PASSED or merge until certificate matching is based on the actual validated path, and unused certificates from the external untrusted bundle are not treated as revocation targets. Required regressions: same Subject+Issuer but different certificates; unused unrelated certificate in the external chain bundle.
- The initial matrix covers only the listed TSA / RFC 3161 / CRL scenarios. Other PKI areas (OCSP, certificate policy/name constraints, AKI/SKI edge cases, time boundaries, malformed DER/PEM, multiple competing paths, and broader application authentication/authorization) remain unassessed here.
- The current `main` baseline is `91858e6a455b2eee6f8e57ec54bbd1973493a64f`. Recheck branch state, open PRs and CI before every new change.
