<?php
declare(strict_types=1);

require_once dirname(__DIR__).'/transition/plugins/felice_transition/classes/config.php';

function fct_reject(string $source, string $runtime = 'felice_hub'): void
{
    try {
        fct_configure($source, $runtime);
    } catch (RuntimeException $error) {
        if (str_contains($error->getMessage(), 'DEMO_PRIVATE') || $error->getPrevious() !== null) {
            throw new RuntimeException('Unexpected raw configuration details in the exception');
        }
        return;
    }
    throw new RuntimeException('Expected an unsupported configuration to be rejected');
}

$definition = "define('AVAILABLE_PLUGINS', 'felice_hub');";
$plain = '<?php '.$definition;
$single = 'felice_hub';
if (!class_exists(PhpToken::class, false)) {
    fct_reject($plain);
    echo "Missing tokenizer correctly blocked the operation\n";
    exit(2);
}

$cases = [
    ["<?php define('AVAILABLE_PLUGINS', '", $single, "');\n"],
    ['<?php DEFINE("AVAILABLE_PLUGINS","', 'ext,felice_hub,stock_transform,', '");'],
    ["<?php\r\n// Меню CRM\r\n\tdefine (  'AVAILABLE_PLUGINS' ,\r\n\t\"", 'ext,felice_hub,1c-center', "\" );\r\n?>"],
    ["\xEF\xBB\xBF<?php\n/** $definition */\n\\define /*abc*/('AVAILABLE_PLUGINS', /*abc*/'", $single, "' /*abc*/);"],
    ["<?php\n// $definition\n\$name = \"$definition\";\ndefine('AVAILABLE_PLUGINS', '", $single, "');\n"],
    ["<?php\nthrow new Exception('DEMO_PRIVATE');\ndefine('EXAMPLE', 'felice_hub');\ndefine('AVAILABLE_PLUGINS', '",
        'felice_hub,felice_mail', "');\n\$ignore = 'felice_hub,felice_mail';\n"],
];
foreach ($cases as [$prefix,$runtime,$suffix]) {
    $source = $prefix.$runtime.$suffix;
    $new = rtrim($runtime, ',').',felice_control,felice_messengers';
    $actual = fct_configure($source, $runtime);
    if ($actual !== $prefix.$new.$suffix) throw new RuntimeException('Unexpected byte change');
    fct_reject($actual, $new);
}
if (defined('AVAILABLE_PLUGINS') || defined('EXAMPLE')) throw new RuntimeException('Configuration was executed');

foreach ([
    '', 'felice_hub,', 'ext,felice_hub', 'felice_hub,other', 'felice_hub ', 'DEMO_PRIVATE',
] as $runtime) {
    fct_reject($plain, $runtime);
}
foreach ([
    '', 'felice_mail', 'felice_hub,felice_hub', 'felice_hub,felice_messengers', 'felice_control,felice_hub',
    'FELICE_CONTROL,felice_hub', 'ext,,felice_hub', 'felice_hub,,', 'felice_hub, ext',
    '../other,felice_hub', 'felice_hub,ext,EXT', 'felice_hub,DEMO_PRIVATE;test', "felice_hub,\0bad",
] as $runtime) {
    fct_reject("<?php define('AVAILABLE_PLUGINS', '$runtime');", $runtime);
}
foreach ([
    '', '// '.$definition, '/* '.$definition.' */', "\$s=\"".$definition."\";",
    $definition.$definition, "const AVAILABLE_PLUGINS = 'felice_hub';".$definition,
    "const OTHER = 0, AVAILABLE_PLUGINS = 'felice_hub';".$definition,
    'function config() {'.$definition.'}', 'if (true) '.$definition, 'if (true) {'.$definition.'}',
    'if (true): echo 1; '.$definition.' endif;', 'namespace Test; '.$definition,
    "define('AVAILABLE_PLUGINS', 'felice_' . 'hub');", 'define("AVAILABLE_PLUGINS", $private);',
    'define("AVAILABLE_PLUGINS","$prefix-hub");', 'define("AVAILABLE_PLUGINS","felice_hub",false);',
    'define($unknown,"felice_hub");'.$definition, 'define(b"AVAILABLE_PLUGINS","felice_hub");'.$definition,
    'define("AVAILABLE_"."PLUGINS","felice_hub");'.$definition, 'define("AVAILABLE_PLUGINS","felice_hub" DEMO_PRIVATE);',
    'define("AVAILABLE_PLUGINS","felice_hub");'."\n".'DEMO_PRIVATE = ;',
] as $code) {
    fct_reject('<?php '.$code);
}
echo "OK transition configuration, byte preservation and refusal paths\n";
