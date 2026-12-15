# Processing tariff import fixtures

- felice_processing_2024_04_17.pdf is the user's original two-page processing
  price list, unchanged, SHA-256
  ac5ea1bb548f93786187852bc3076f8016cde3a5569d8c490cf65acea9789788.
  Its 12 mm processing rows are test inputs, **not production defaults selected
  from the file at runtime**. Its material prices and stock page must be ignored.
- The other PDFs are small deterministic test documents generated with ReportLab
  and the DejaVu Sans font. They exercise updated and incomplete tariffs,
  ambiguity, duplicate and unknown operations, two-sided chamfer and absent text.
  Their prices deliberately differ from production defaults.

The tests feed the actual PDF bytes through the bundled PHP text parser.
No PDF-to-text system command or OCR service is used at runtime.
