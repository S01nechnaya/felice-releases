<?php
/** Optional entry from the native extension installer. Rendering never installs or grants access. */
class FeliceCountertopAdminEntry {
    const ENTRY_ID = 'felice-hpl-github-entry';

    public static function inject($registry, $output) {
        if (!is_string($output) || strpos($output, self::ENTRY_ID) !== false) {
            return $output;
        }
        $uploadButton = '~<button\b(?=[^>]*\bid\s*=\s*(["\'])button-upload\1)[^>]*>[\s\S]*?</button>~i';
        if (preg_match_all($uploadButton, $output, $matches) !== 1) {
            return $output;
        }
        try {
            if (!is_object($registry) || !method_exists($registry, 'get') || !defined('DIR_APPLICATION')
                || !is_file(DIR_APPLICATION.'controller/extension/module/felice_countertop.php')
                || !is_file(DIR_APPLICATION.'view/template/extension/module/felice_countertop.twig')) {
                return $output;
            }
            $request = $registry->get('request');
            $session = $registry->get('session');
            $user = $registry->get('user');
            $url = $registry->get('url');
            $load = $registry->get('load');
            if (!is_object($request) || !isset($request->get) || !is_array($request->get)
                || !isset($request->get['route']) || $request->get['route'] !== 'marketplace/installer'
                || !is_object($session) || !isset($session->data) || !is_array($session->data)
                || !is_object($user) || !is_object($url) || !is_object($load)) {
                return $output;
            }
            $sent = isset($request->get['user_token']) && is_string($request->get['user_token']) ? $request->get['user_token'] : '';
            $known = isset($session->data['user_token']) && is_string($session->data['user_token']) ? $session->data['user_token'] : '';
            if ($known === '' || !hash_equals($known, $sent) || !$user->hasPermission('access', 'marketplace/installer')) {
                return $output;
            }

            // Permissions can remain after a native uninstall. Do not send that
            // user to index(), where an installed module repairs its own events.
            $load->model('setting/extension');
            $extension = $registry->get('model_setting_extension');
            $installed = $extension->getInstalled('module');
            $installed = is_array($installed) && in_array('felice_countertop', $installed, true);
            $accessible = $user->hasPermission('access', 'extension/module/felice_countertop');
            $title = 'Обновление калькулятора HPL через GitHub';
            $label = '<i class="fa fa-github" aria-hidden="true"></i> Обновление через GitHub';
            $attributes = ' id="felice-hpl-github-update" class="btn btn-default" title="'.self::escape($title).'"'
                .' aria-describedby="felice-hpl-github-help" style="margin-left:6px;max-width:100%;white-space:normal"';
            $html = '<span id="'.self::ENTRY_ID.'">';
            $args = 'user_token='.rawurlencode($known);
            if ($installed && $accessible) {
                $href = html_entity_decode($url->link('extension/module/felice_countertop', $args, true), ENT_QUOTES, 'UTF-8')
                    .'#felice-hpl-updates';
                $html .= '<a'.$attributes.' href="'.self::escape($href).'">'.$label.'</a>';
                $help = 'Обновление калькулятора столешниц HPL.';
            } else {
                $html .= '<button type="button"'.$attributes.' disabled aria-disabled="true">'.$label.'</button>';
                $href = html_entity_decode($url->link('marketplace/extension', $args.'&type=module', true), ENT_QUOTES, 'UTF-8');
                $text = $installed ? 'Открыть модуль HPL в разделе «Модули»' : 'Активировать калькулятор HPL в разделе «Модули»';
                $help = '<a id="felice-hpl-activate-module" href="'.self::escape($href).'">'.self::escape($text).'</a>';
                if ($installed) {
                    $help .= '. Для обновления нужны права доступа и изменения модуля; обратитесь к администратору.';
                }
            }
            $html .= '<span id="felice-hpl-github-help" class="help-block" style="margin:5px 0 0">'.$help.'</span></span>';
            return preg_replace_callback($uploadButton, function($match) use ($html) {
                return $match[0]."\n".$html;
            }, $output, 1);
        } catch (Throwable $e) {
            // This optional shortcut must never break OpenCart's own installer.
            return $output;
        }
    }

    private static function escape($value) {
        return htmlspecialchars($value, ENT_QUOTES, 'UTF-8');
    }
}
