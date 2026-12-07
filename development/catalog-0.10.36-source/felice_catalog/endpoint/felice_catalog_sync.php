<?php
/**
 * FELICE_CATALOG_PUBLIC_BRIDGE
 * Public protected bridge for Felice Integration site synchronization.
 *
 * This tiny file intentionally lives in the CRM web root after installation.
 * Some hardened Rukovoditel/Apache configurations deny direct HTTP access to
 * /plugins/*.php. The bridge keeps that protection intact and delegates to the
 * token-protected endpoint inside the plugin.
 */
define('FELICE_CATALOG_PUBLIC_BRIDGE', true);
require __DIR__ . '/plugins/felice_catalog/public_sync.php';
