# FELICE 0.17.0 disposable Debian VM QA — qa03

This is an immutable test candidate, not an accepted release. Do not install it on a production server. The harness changes packages, services, users, firewall and authentication state inside a disposable VM. It is intended only for the isolated GitHub Actions guest created by the accompanying workflow.

The existing AlmaLinux update feeds are unchanged. Passing this core test does not certify optional Debian application providers, upgrade/downgrade cycles, disaster recovery or a complete release.

Archive SHA-256: `deede30553583817ff49e006ce3a0583361f4e9549ec24ccc84b6bbb786065f7`

Harness SHA-256: `180882be0b87e4f56e9bf8fb6c3a56380525a3efcd57d9c51520737872b54bbc`

Dependency license notices accompany the binary in THIRD_PARTY_LICENSES.txt.

This candidate also carries an exact-URL signed update fixture and a direct MariaDB provider acceptance driver. Passing these tests does not certify signed module-manager integration or application schema downgrade. No private signing keys, credentials or private Go sources are included.
