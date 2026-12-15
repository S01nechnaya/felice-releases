<?php
/** Test-only loader for the unchanged Twig source in pinned OpenCart 3.0.3.8.
 * It avoids unrelated absent payment SDK gitlinks in that release's Composer
 * autoloader. Template compilation/rendering remain genuine Twig 2.13.0.
 */
$hplTwigSource = getenv('HPL_TWIG_SRC');
$hplTwigSource = is_string($hplTwigSource) ? realpath($hplTwigSource) : false;
if ($hplTwigSource === false || !is_file($hplTwigSource.'/Environment.php')) {
    throw new RuntimeException('HPL_TWIG_SRC must point to the pinned upstream twig/twig/src directory');
}
if (!extension_loaded('mbstring') || !function_exists('ctype_alpha')) {
    throw new RuntimeException('The genuine Twig HTTP test needs native mbstring and ctype');
}
spl_autoload_register(function($class) use ($hplTwigSource) {
    if (strpos($class, 'Twig\\') !== 0) return;
    $file = $hplTwigSource.'/'.str_replace('\\', '/', substr($class, 5)).'.php';
    if (is_file($file)) require_once $file;
});
// Twig declares no autoload.files. Its legacy global filter helpers are loaded
// by the real CoreExtension/EscaperExtension when Environment constructs them.
if (\Twig\Environment::VERSION !== '2.13.0') {
    throw new RuntimeException('Unexpected Twig source version in the pinned OpenCart HTTP test');
}
