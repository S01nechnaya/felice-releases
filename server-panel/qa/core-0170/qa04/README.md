# FELICE 0.17.0 disposable Debian VM QA — qa04

This is an immutable test candidate, not an accepted release. Do not install it on a production server. The harness changes packages, services, users, firewall and authentication state inside a disposable VM. It is intended only for the isolated GitHub Actions guest created by the accompanying workflow.

The existing AlmaLinux update feeds are unchanged. Passing this core test does not certify optional Debian application providers, upgrade/downgrade cycles, disaster recovery or a complete release.

Archive SHA-256: `a0d291e64bdad30b856748994bbc013f98fc5c0c1838b93c5a6248caf1fc906a`

Harness SHA-256: `72087fe114715e0bfcd84c2c6d2d5b66a5c2fc21354c41383c9c6be1000ac680`

Dependency license notices accompany the binary in THIRD_PARTY_LICENSES.txt.

This candidate also carries an exact-URL signed update fixture and a direct MariaDB provider acceptance driver. Passing these tests does not certify signed module-manager integration or application schema downgrade. No private signing keys, credentials or private Go sources are included.
