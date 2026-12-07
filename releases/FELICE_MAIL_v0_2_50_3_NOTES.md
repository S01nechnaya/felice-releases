# FELICE MAIL 0.2.50.3 — selective thread deletion

Targets exact 0.2.50.2. Three changed files, no DB migration. New explicit trash_message and trash_thread operations avoid accidental expansion of a single-message request. The thread action covers all active messages of the same account and thread, including messages beyond the reader limit. The reader refreshes remaining messages; deletion uses the existing trash transfer mechanism, not permanent deletion. Existing index.php and IMAP synchronization code preserved.

PHP lint and JavaScript syntax checked on identical payload files. SHA-256 before/after hashes and archive round-trip verified. Live CRM/IMAP acceptance not performed. Refresh Ctrl+F5 after installation. Test on a disposable thread; verify remaining messages and trash. Roll back via Control Center if necessary.
