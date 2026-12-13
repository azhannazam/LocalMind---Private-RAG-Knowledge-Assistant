# Test documents

This folder holds no files on purpose. The documents of TSD 13.4 are generated while the tests run, so each test shows
what its document contains:

- `tests/backend/files.py`: small PDF, Word and Excel files
- `tests/backend/unit/test_parse_pdf.py`: tables across pages, repeated headers, two columns, scans, encrypted files
- `tests/backend/unit/test_parse_office.py`: headings, nested tables, merged cells, hidden sheets, title blocks
- `evaluation/corpus/`: the 110-page handbook, outdated and current policies, a document with instructions for the model
