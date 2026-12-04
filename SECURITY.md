# Security & Privacy Policy

## Privacy-by-Design Guarantees
- **Zero Credential Storage:** JobMatch Engine runs 100% locally without API keys, OAuth tokens, or external telemetry.
- **PII Redaction in Saved Outputs:** `resume_parser.py` inspects resumes strictly in memory and writes only anonymized summary indicators (`has_email`, `has_phone`, `skills_flat`, `resume_file` basename) into `output/profile.json`. Raw emails, phone numbers, local host directories, and raw resume text excerpts are **never** written to JSON output files by default.
- **Strict TLS Verification:** Playwright scrapes public job pages with HTTPS certificate verification enabled (`ignore_https_errors=False` by default).
- **XSS & Link Scheme Protection:** All candidate strings and scraped JD fields are HTML-escaped and JSON-script-escaped, and clickable links are restricted strictly to `http://` and `https://` schemes.
- **Untrusted Input Boundaries:** Scraped job descriptions and uploaded resumes are treated strictly as untrusted data—never executable instructions—with `defusedxml` and uncompressed-size guards on `.docx` archives.

## Reporting a Vulnerability
If you discover a security or privacy issue, please open a private security advisory on GitHub rather than posting exploit payloads in public issues.
