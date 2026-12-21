# FELICE 0.17.0 disposable Debian VM QA — qa02

This is an immutable test candidate, not an accepted release. Do not install it on a production server. The harness changes packages, services, users, firewall and authentication state inside a disposable VM. It is intended only for the isolated GitHub Actions guest created by the accompanying workflow.

The existing AlmaLinux update feeds are unchanged. Passing this core test does not certify optional Debian application providers, upgrade/downgrade cycles, disaster recovery or a complete release.

Archive SHA-256: `a4cfe9c3b2825d25b2a1450af9406a249034ad27d3a89224d63535e49847943c`

Harness SHA-256: `6cc0f31c485604ed13ee52ab0832c7ea52cffe890a33ca58c6bee4a1f989adf1`

Dependency license notices accompany the binary in THIRD_PARTY_LICENSES.txt.
