<?php
declare(strict_types=1);

/**
 * Prepare the registration in memory. PHP token offsets are byte offsets, so
 * comments, unrelated settings, quoting and line endings survive unchanged.
 * The caller must still check the original digest under the transition lock.
 */
function fct_configure(string $source, string $runtime): string
{
    if (!class_exists(PhpToken::class, false)) {
        throw new RuntimeException('Для проверки настроек CRM требуется расширение PHP tokenizer.');
    }
    $invalid = 'Нужна одна явная запись AVAILABLE_PLUGINS в настройках CRM.';
    try {
        $tokens = array_values(array_filter(
            @PhpToken::tokenize($source, TOKEN_PARSE),
            static fn(PhpToken $t): bool => !$t->is([T_WHITESPACE, T_COMMENT, T_DOC_COMMENT])
        ));
    } catch (Throwable $e) {
        // Do not propagate syntax errors containing fragments of private settings.
        throw new RuntimeException('Не удалось разобрать файл настроек CRM.');
    }

    $value = null;
    $depth = 0;
    foreach ($tokens as $i => $token) {
        if ($token->is(['{', T_CURLY_OPEN, T_DOLLAR_OPEN_CURLY_BRACES])) ++$depth;
        if ($token->is('}')) --$depth;
        // These constructs would require resolving aliases or conditional definitions.
        if ($token->is([T_NAMESPACE, T_USE, T_HALT_COMPILER, T_EVAL, T_ENDIF, T_ENDWHILE,
                        T_ENDFOR, T_ENDFOREACH, T_ENDSWITCH, T_ENDDECLARE])
            || ($token->id === T_STRING && $token->text === 'AVAILABLE_PLUGINS'
                && ($tokens[$i+1]->text ?? null) === '=')) {
            throw new RuntimeException($invalid);
        }
        if (!$token->is([T_STRING, T_NAME_FULLY_QUALIFIED])
            || !in_array(strtolower($token->text), ['define', '\\define'], true)
            || ($tokens[$i+1]->text ?? null) !== '(') continue;

        // A dynamically computed name could define the same constant again.
        $key = $tokens[$i+2] ?? null;
        if (!$key || $key->id !== T_CONSTANT_ENCAPSED_STRING || !in_array($key->text[0], ["'", '"'], true)
            || str_contains($key->text, '\\') || ($tokens[$i+3]->text ?? null) !== ',') {
            throw new RuntimeException($invalid);
        }
        if (!in_array($key->text, ["'AVAILABLE_PLUGINS'", '"AVAILABLE_PLUGINS"'], true)) continue;
        $candidate = $tokens[$i+4] ?? null;
        $end = $tokens[$i+6] ?? null;
        if ($value !== null || $depth !== 0 || !isset($tokens[$i-1])
            || !$tokens[$i-1]->is([T_OPEN_TAG, ';', '}'])
            || !$candidate || $candidate->id !== T_CONSTANT_ENCAPSED_STRING
            || ($tokens[$i+5]->text ?? null) !== ')' || !$end || !$end->is([';', T_CLOSE_TAG])) {
            throw new RuntimeException($invalid);
        }
        $value = $candidate;
    }
    if ($value === null) throw new RuntimeException($invalid);
    if (substr($value->text, 1, -1) !== $runtime) {
        throw new RuntimeException('Список плагинов в настройках отличается от загруженного в CRM.');
    }

    $plugins = explode(',', $runtime);
    if (end($plugins) === '') array_pop($plugins);
    $seen = [];
    foreach ($plugins as $plugin) {
        if (!preg_match('~\A[A-Za-z0-9_][A-Za-z0-9_-]{0,127}\z~D', $plugin) || isset($seen[strtolower($plugin)])) {
            throw new RuntimeException('Проверьте имена и повторные записи в списке плагинов CRM.');
        }
        $seen[strtolower($plugin)] = true;
    }
    if (!in_array('felice_hub', $plugins, true)) {
        throw new RuntimeException('ХАБ не зарегистрирован в CRM.');
    }
    if (isset($seen['felice_control']) || isset($seen['felice_messengers'])) {
        throw new RuntimeException('Один из новых плагинов уже зарегистрирован в CRM.');
    }
    $updated = implode(',', $plugins) . ',felice_control,felice_messengers';
    return substr_replace($source, $updated, $value->pos + 1, strlen($runtime));
}
