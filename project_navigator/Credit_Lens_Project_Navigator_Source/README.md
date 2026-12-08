# Credit Lens Navigator source

The reproducible generator is `generate_navigator.py`. It reads the adjacent project tree (never the local `.env` contents), then writes both PDFs, `source_manifest.json`, and `navigator_audit_report.md` into the parent `project_navigator/` output directory.

From the project root:

```sh
python3 project_navigator/Credit_Lens_Project_Navigator_Source/generate_navigator.py
```

Required Python packages: ReportLab and PyMuPDF. The generator also works without PyMuPDF, but its built-in PDF extraction/link audit will be skipped. The PDFs are searchable, contain clickable internal links, and include hierarchical bookmarks.
