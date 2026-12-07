# 0.9.82 Avito Manager — isolated contract prototypes

**Not a release package. No Avito API integration, CRM write, message sending, ad publication or spending takes place in these files.** This directory is the testable foundation for implementing the [0.9.82 release specification](../../docs/AVITO_MANAGER_0_9_82_SPEC.md) into the verified HUB 0.9.81 source.

- `business_direction.py`: title-only detection is tentative, explicit classification may be confirmed by manager, pagination does not silently skip IDs, and full totals require confirmed inventory + metric coverage.
- `approval_contract.py`: a draft external action must bind both account IDs, object and payload hash, manager/admin approval, verified capability, live source revision and current context; promotion also requires verified price and allowed spend ceiling.
- `dialog_learning.py`: feedback restricted to its own account, manager-selected redacted examples, candidate rules requiring admin approval; no automatic sending or model-weight changes.
- `test_learning.py`: privacy, account isolation, rule-approval and multi-chat evidence regressions.
- `test_contract.py`: regression tests for default-deny, account isolation, stale conversation, changed content, expiry, budget, 828 items, unknown classifications, missing metrics and duplicate cells.

Run locally: `cd development/avito-manager-0.9.82 && python3 -m unittest -v test_contract.py test_learning.py`.

**Integration requirements before any production exposure:** replace `LocalClaimDemo` with durable transactional idempotency, use actual CRM ACL and server-side authorization, verify live Avito permissions and price/quote expiry, implement an audited post-execution confirmation and controlled account-specific kill switches. Code in this directory must not be copied over `unified_agent.py` or treated as a complete feature.

No production version number or `latest-hub.json` is changed in this development branch.
