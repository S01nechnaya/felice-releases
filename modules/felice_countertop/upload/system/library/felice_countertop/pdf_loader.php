<?php
/**
 * Isolated, replaceable smalot/pdfparser v2.15.0 (LGPL-3.0-or-later).
 * See pdf_vendor_license.php for the licence, source and modification notice.
 * No Composer dependency, network request, evaluation or external command.
 */
if (!defined('FELICE_HPL_PDF_LOADER')) {
    define('FELICE_HPL_PDF_LOADER', true);
    spl_autoload_register(function($class) {
        $prefix = 'FeliceHplVendor\\PdfParser\\';
        if (strncmp($class, $prefix, strlen($prefix)) !== 0) {
            return;
        }
        $relative = substr($class, strlen($prefix));
        if (!preg_match('/^[A-Za-z][A-Za-z0-9]*(?:\\\\[A-Za-z][A-Za-z0-9]*)*$/D', $relative)) {
            return;
        }
        $allowed = array(
            'Config', 'Document', 'Element', 'Encoding', 'Font', 'Header',
            'PDFObject', 'Page', 'Pages', 'Parser',
            'Element\\ElementArray', 'Element\\ElementBoolean', 'Element\\ElementDate',
            'Element\\ElementHexa', 'Element\\ElementMissing', 'Element\\ElementName',
            'Element\\ElementNull', 'Element\\ElementNumeric', 'Element\\ElementString',
            'Element\\ElementStruct', 'Element\\ElementXRef',
            'Encoding\\AbstractEncoding', 'Encoding\\EncodingLocator',
            'Encoding\\ISOLatin1Encoding', 'Encoding\\ISOLatin9Encoding',
            'Encoding\\MacRomanEncoding', 'Encoding\\PDFDocEncoding',
            'Encoding\\PostScriptGlyphs', 'Encoding\\StandardEncoding', 'Encoding\\WinAnsiEncoding',
            'Exception\\EmptyPdfException', 'Exception\\EncodingNotFoundException',
            'Exception\\InvalidDictionaryObjectException', 'Exception\\MissingCatalogException',
            'Exception\\MissingPdfHeaderException', 'Exception\\NotImplementedException',
            'Font\\FontCIDFontType0', 'Font\\FontCIDFontType2', 'Font\\FontTrueType',
            'Font\\FontType0', 'Font\\FontType1', 'Font\\FontType3',
            'RawData\\FilterHelper', 'RawData\\RawDataParser', 'XObject\\Form', 'XObject\\Image'
        );
        if (in_array($relative, $allowed, true)) {
            require_once __DIR__.'/pdf_vendor_'.str_replace('\\', '_', $relative).'.php';
        }
    });
}
