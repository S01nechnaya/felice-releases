# FELICE 0.17.0 disposable Debian VM QA — qa01

This is an immutable test candidate, not an accepted release. Do not install it on a production server. The harness changes packages, services, users, firewall and authentication state inside a disposable VM. It is intended only for the isolated GitHub Actions guest created by the accompanying workflow.

The existing AlmaLinux update feeds are unchanged. Passing this core test does not certify optional Debian application providers, upgrade/downgrade cycles, disaster recovery or a complete release.

Archive SHA-256: `f802ae0527df4127a36680cc202dca9d496865cf06b5cdda865625b7d07c70c2`

Harness SHA-256: `130983b404201403177ade235c0b5b6868bc5e05057dc8c2f8b80b35b7064f1e`

Dependency license notices accompany the binary in THIRD_PARTY_LICENSES.txt.
