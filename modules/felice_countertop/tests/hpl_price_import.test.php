<?php
/** PDF and CSV imports against actual files. PHP 7.3/8.3, mbstring/iconv/zlib. */
error_reporting(E_ALL);
set_error_handler(function($severity, $message, $file, $line) {
    if (error_reporting() & $severity) { throw new ErrorException($message, 0, $severity, $file, $line); }
    return false;
});
require_once dirname(__DIR__).'/upload/system/library/felice_countertop/price_import.php';
$pricePassed = 0;
$priceFailed = array();
$priceTemp = array();
function priceAssert($condition, $message) {
    if (!$condition) { throw new RuntimeException($message); }
}
function priceEqual($actual, $expected, $message = '') {
    priceAssert($actual === $expected, $message.' expected '.var_export($expected, true).', got '.var_export($actual, true));
}
function priceTest($name, $callable) {
    global $pricePassed, $priceFailed;
    try { $callable(); $pricePassed++; echo "PASS ".$name."\n"; }
    catch (Throwable $e) { $priceFailed[] = $name.': '.$e->getMessage(); echo "FAIL ".$name.': '.$e->getMessage()."\n"; }
}
function priceTemp($content) {
    global $priceTemp;
    $file = tempnam(sys_get_temp_dir(), 'hpl_price_');
    file_put_contents($file, $content);
    $priceTemp[] = $file;
    return $file;
}
function priceCsv($content, array $rates = array()) {
    return FeliceCountertopPriceImport::preview(priceTemp($content), 'price.csv', $rates);
}
function pricePdf($name, array $rates = array()) {
    return FeliceCountertopPriceImport::preview(__DIR__.'/fixtures/prices/'.$name, $name, $rates);
}
function priceBad($result, $message) {
    priceEqual($result['ok'], false, $message);
    priceAssert(count($result['errors']) > 0, 'Failure must explain why it cannot apply');
    priceEqual($result['rates'], array(), 'No valid subset can accidentally be applied on any error');
}
function priceDiagnostic($fixture, $result) {
    echo "PDF_IMPORT_DIAGNOSTIC ".json_encode($result, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES)."\n";
    try {
        require_once dirname(__DIR__).'/upload/system/library/felice_countertop/pdf_loader.php';
        $config = new \FeliceHplVendor\PdfParser\Config();
        $config->setRetainImageContent(false);
        $config->setDecodeMemoryLimit(1048576);
        $config->setMaxNestingDepth(64);
        $config->setHorizontalOffset("\t");
        $parser = new \FeliceHplVendor\PdfParser\Parser(array(), $config);
        $pdf = $parser->parseContent(file_get_contents(__DIR__.'/fixtures/prices/'.$fixture));
        $points = $pdf->getPages()[0]->getDataTm();
        echo "PDF_POINTS_DIAGNOSTIC ".json_encode(array_slice($points, 0, 160), JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES)."\n";
    } catch (Throwable $e) {
        echo "PDF_PARSER_DIAGNOSTIC ".$e->getMessage().' @ '.$e->getFile().':'.$e->getLine()."\n";
    }
}

priceTest('Original Felice 17.04.24 text PDF imports all 16 processing rates for 12 mm', function() {
    $r = pricePdf('felice_processing_2024_04_17.pdf');
    if (!$r['ok']) { priceDiagnostic('felice_processing_2024_04_17.pdf', $r); }
    priceAssert($r['ok'], implode('; ', $r['errors']));
    $expected = array(
        'rough'=>310.0, 'clean'=>520.0, 'holeSmall'=>200.0, 'holeMedium'=>284.0,
        'holeLarge'=>480.0, 'groove'=>380.0, 'bevel'=>612.0, 'chamfer'=>250.0,
        'hobGroove'=>2900.0, 'milling'=>1004.0, 'sinkCutout'=>2900.0, 'hobCutout'=>2900.0,
        'euroJoint'=>2800.0, 'rightJoint'=>1800.0, 'water'=>2240.0, 'sinkGlue'=>4000.0
    );
    ksort($expected); $actual = $r['rates']; ksort($actual);
    priceEqual($actual, $expected, 'No thin-panel, material or stock price is imported');
    priceEqual($r['count'], 16);
    priceEqual($r['changed'], 0);
    priceEqual($r['unchanged'], 16);
    priceEqual($r['missing'], array());
    priceAssert(strpos(implode(' ', $r['warnings']), 'другой толщины: 2') !== false, 'Thin-panel rates must be explicitly skipped');
    priceEqual(count(array_filter($r['rows'], function($row) { return strpos($row['line'], 'стр. 1') !== false && $row['source'] !== ''; })), 16);
});
priceTest('Updated PDF reads changed prices, copies a shared cutout into BOTH independent operations, and preserves absent work', function() {
    $r = pricePdf('updated_partial.pdf', array('rough'=>400,'sinkGlue'=>4500,'hobGroove'=>3333));
    if (!$r['ok']) { priceDiagnostic('updated_partial.pdf', $r); }
    priceAssert($r['ok'], implode('; ', $r['errors']));
    priceEqual($r['rates']['rough'], 377.5);
    priceEqual($r['rates']['clean'], 611.25);
    priceEqual($r['rates']['chamfer'], 255.75, 'One-side tariff must not be doubled by import');
    priceEqual($r['rates']['sinkCutout'], 3150.0);
    priceEqual($r['rates']['hobCutout'], 3150.0);
    priceEqual($r['rates']['sinkGlue'], 4250.0, 'Glue is not bundled with a cutout');
    priceEqual($r['count'], 6);
    priceAssert(!isset($r['rates']['hobGroove']), 'Missing rates must remain absent, not reset to defaults');
    $saved = FeliceCountertopConfig::defaults();
    $saved['rates']['hobGroove'] = 3333;
    $saved['rates']['tiePack'] = 715.5;
    $saved['overrides'][123] = array('enabled'=>false);
    $saved['rates'] = array_replace($saved['rates'], $r['rates']);
    $normalized = FeliceCountertopConfig::normalize($saved);
    priceEqual($normalized['rates']['hobGroove'], 3333.0);
    priceEqual($normalized['rates']['tiePack'], 715.5, 'Processing PDF must not reset accessory pricing');
    priceEqual($normalized['overrides'][123]['enabled'], false);
});
priceTest('PDF with an ambiguous thickness blocks all rows instead of using a thin or default rate', function() {
    $r = pricePdf('ambiguous_thickness.pdf');
    priceBad($r, 'Unknown thickness cannot be silently assumed to mean 12 mm');
    priceAssert(strpos(implode(' ', $r['errors']), 'толщина') !== false, 'Show a useful thickness error');
    priceEqual($r['count'], 1, 'Recognized clean row is still reviewable but cannot be applied');
});
priceTest('An unknown numbered PDF operation cannot inherit the prior work name', function() {
    $r = pricePdf('unknown_operation.pdf');
    priceBad($r, 'Unknown operation must not overwrite sinkGlue');
    priceAssert(strpos(implode(' ', $r['errors']), 'новая операция') !== false, 'Unknown operation is reported');
});
priceTest('Two-sided chamfer price is not silently divided or doubled', function() {
    $r = pricePdf('double_chamfer.pdf');
    priceBad($r, 'Need one-side chamfer price');
    priceAssert(strpos(implode(' ', $r['errors']), 'две стороны') !== false, 'Clarify the one-side tariff requirement');
});
priceTest('Duplicate PDF rates block an ambiguous price list', function() {
    $r = pricePdf('duplicate_operation.pdf');
    priceBad($r, 'Cannot choose one of two prices by accident');
    priceAssert(strpos(implode(' ', $r['errors']), 'повторно') !== false, 'Duplicate is explained');
});
priceTest('Image-only PDF, encrypted PDF and fake PDF report unsupported content without applying rates', function() {
    $r = pricePdf('image_only.pdf');
    priceBad($r, 'No OCR is claimed for a scan');
    priceAssert(strpos(implode(' ', $r['errors']), 'скан') !== false, 'Explain text PDF requirement');
    priceBad(FeliceCountertopPriceImport::preview(priceTemp('%PDF-1.4 /Encrypt 9 0 R'), 'locked.pdf', array()), 'Encrypted input');
    priceBad(FeliceCountertopPriceImport::preview(priceTemp('not a PDF'), 'fake.pdf', array()), 'Wrong content');
});
priceTest('CSV template round-trips current custom rates including an explicit zero', function() {
    $rates = array('rough'=>333.33, 'chamfer'=>275, 'sinkGlue'=>0);
    $template = FeliceCountertopPriceImport::templateCsv($rates);
    priceAssert(strpos($template, "\xEF\xBB\xBF") === 0, 'Excel-friendly UTF-8 BOM');
    $r = priceCsv($template, $rates);
    priceAssert($r['ok'], implode('; ', $r['errors']));
    priceEqual($r['count'], 16);
    priceAssert(!isset($r['rates']['tiePack']), 'Processing CSV must not include accessory prices');
    priceEqual($r['rates']['rough'], 333.33);
    priceEqual($r['rates']['sinkGlue'], 0.0);
    priceEqual($r['changed'], 0);
});
priceTest('CSV accepts decimal commas, narrow NBSP, currency and semicolon separators', function() {
    $r = priceCsv("Код;Работа;Единица;Цена\r\nsinkGlue;Приклейка мойки;₽/шт.;4\u{202F}250,75 ₽\r\nrough;Черновой распил;м.п.;377,50\r\n");
    priceAssert($r['ok'], implode('; ', $r['errors']));
    priceEqual($r['rates']['sinkGlue'], 4250.75);
    priceEqual($r['rates']['rough'], 377.5);
});
priceTest('CSV with comma delimiter accepts a properly quoted decimal comma', function() {
    $r = priceCsv("code,label,unit,price\nclean,Чистовая обработка,₽/м,\"600,25\"\n");
    priceAssert($r['ok'], implode('; ', $r['errors']));
    priceEqual($r['rates']['clean'], 600.25);
    priceBad(priceCsv("code,label,unit,price\nclean,Чистовая обработка,₽/м,600,25\n"), 'Unquoted decimal must not shift columns');
});
priceTest('Windows-1251 CSV and tab separators are decoded without changing Cyrillic operation names', function() {
    $text = "Работа\tЕдиница\tЦена\nВклейка мойки\tшт.\t4250,50\n";
    $r = priceCsv(iconv('UTF-8', 'Windows-1251', $text));
    priceAssert($r['ok'], implode('; ', $r['errors']));
    priceEqual($r['rates']['sinkGlue'], 4250.5);
});
priceTest('CSV duplicates and mismatched code/label block applying even the valid subset', function() {
    priceBad(priceCsv("Код;Единица;Цена\nrough;м.п.;350\nrough;м.п.;360\n"), 'Duplicate operation');
    priceBad(priceCsv("Код;Работа;Единица;Цена\nrough;Чистовая обработка;м.п.;350\n"), 'Wrong code/label pair');
});
priceTest('Unknown CSV operations and incorrect units are explicit errors', function() {
    priceBad(priceCsv("Код;Единица;Цена\nunmapped;шт.;100\n"), 'Unknown operation');
    priceBad(priceCsv("Работа;Единица;Цена\nНеизвестная работа;шт.;100\n"), 'Unknown label');
    priceBad(priceCsv("Код;Единица;Цена\nrough;шт.;350\n"), 'Running metre cannot be imported as pieces');
    priceBad(priceCsv("Код;Единица;Цена\neuroJoint;м.п.;350\n"), 'Joint is a whole completed connection');
});
priceTest('Invalid prices including formulas, exponents, negatives, excess precision and bad grouping are rejected', function() {
    foreach (array('-1', '=1+2', '+200', '1e3', 'NaN', '1000001', '250,123', '1,234', '10 00', '2.900,000', '') as $bad) {
        $r = priceCsv("Код;Единица;Цена\nrough;м.п.;".$bad."\n");
        priceBad($r, 'Bad price '.$bad);
    }
});
priceTest('A partial CSV updates only its operation and carries the old/new/source preview', function() {
    $r = priceCsv("Код;Единица;Цена\nsinkGlue;шт.;4200\n", array('sinkGlue'=>4300));
    priceAssert($r['ok'], implode('; ', $r['errors']));
    priceEqual($r['rates'], array('sinkGlue'=>4200.0));
    priceEqual($r['rows'][0]['old'], 4300.0);
    priceEqual($r['rows'][0]['new'], 4200.0);
    priceEqual($r['rows'][0]['unit'], '₽/шт.');
    priceEqual($r['rows'][0]['changed'], true);
    priceAssert($r['rows'][0]['source'] !== '', 'Source is reviewable');
    priceEqual(count($r['missing']), 15);
});
priceTest('Headers are required and duplicate price columns are not chosen arbitrarily', function() {
    priceBad(priceCsv("rough;Черновой распил;м.п.;310\n"), 'Headerless file');
    priceBad(priceCsv("Код;Единица;Цена;Цена\nrough;м.п.;310;520\n"), 'Duplicate price columns');
    priceBad(priceCsv("Код;Единица;Цена\n"), 'Empty table');
});
priceTest('File size, local file boundary and permitted extensions are checked before parsing', function() {
    priceBad(FeliceCountertopPriceImport::preview(priceTemp(str_repeat('x', 2097153)), 'big.pdf', array()), 'Size limit');
    priceBad(FeliceCountertopPriceImport::preview(priceTemp(''), 'empty.pdf', array()), 'Empty file');
    priceBad(FeliceCountertopPriceImport::preview('https://example.test/price.pdf', 'remote.pdf', array()), 'Remote URL is not an upload');
    priceBad(FeliceCountertopPriceImport::preview(priceTemp('<?php echo 1;'), 'code.php', array()), 'Unsupported extension');
    priceBad(FeliceCountertopPriceImport::preview(priceTemp('PK'), 'file.xlsx', array()), 'Unimplemented format is explicitly refused');
});
priceTest('Preview does not modify the source file or caller settings', function() {
    $rates = array('rough'=>455.5,'clean'=>600);
    $before = $rates;
    $file = priceTemp("Код;Единица;Цена\nrough;м.п.;377,50\n");
    $hash = hash_file('sha256', $file);
    $r = FeliceCountertopPriceImport::preview($file, 'price.csv', $rates);
    priceAssert($r['ok'], implode('; ', $r['errors']));
    priceEqual($rates, $before);
    priceEqual(hash_file('sha256', $file), $hash);
});

foreach ($priceTemp as $file) { if (is_file($file)) { unlink($file); } }
echo json_encode(array('passed'=>$pricePassed,'failed'=>$priceFailed), JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT)."\n";
exit($priceFailed ? 1 : 0);
