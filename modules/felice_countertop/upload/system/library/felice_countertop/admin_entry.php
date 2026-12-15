<?php
/** Compatibility entry used by existing OCMOD and event registrations. */
class FeliceCountertopAdminEntry {
    public static function inject($registry, $output) {
        if (!is_file(__DIR__.'/site_admin.php') || !is_file(__DIR__.'/site_updater.php')) return $output;
        try {
            require_once __DIR__.'/site_admin.php';
            return FeliceSiteAdmin::inject($registry, $output);
        } catch (Throwable $e) {
            // An optional helper must never interrupt the native upload/history page.
            return $output;
        }
    }
}
