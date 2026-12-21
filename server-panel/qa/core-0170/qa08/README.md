# FELICE 0.17.0 disposable Debian VM QA — qa08

This is an immutable test candidate, not an accepted release. Do not install it on a production server. The harness changes packages, services, users, firewall and authentication state inside a disposable VM. It is intended only for the isolated GitHub Actions guest created by the accompanying workflow.

The existing AlmaLinux update feeds are unchanged. Passing this core test does not certify optional Debian application providers, upgrade/downgrade cycles, disaster recovery or a complete release.

Archive SHA-256: `8db88839b05c10aeda4e29c39e502d29369c8b22077dbab32b8d3c588c213c73`

Harness SHA-256: `c9bebc1dc368f6f62b9ead4bc1b18e63ee52ed33d10833db65806521e1256c6f`

Dependency license notices accompany the binary in THIRD_PARTY_LICENSES.txt.

This candidate tests signed module HTTP upload, installation, enable/disable, application dependency failure, native Gitea SSO and PAT-authenticated HTTPS Git. The Gitea archive is reproduced byte-for-byte from a signed public recipe and the exact verified upstream Gitea distribution, including its MIT license. No signing key is needed or included in CI. Hosting and complete release acceptance remain separate gates.
