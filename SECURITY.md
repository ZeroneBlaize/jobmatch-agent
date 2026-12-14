# Security & Privacy Policy

## Privacy-by-Design Guarantees
- **Zero Credential Storage:** JobMatch Engine runs 100% locally without API keys, OAuth tokens, or external telemetry.
- **PII Redaction in Saved Outputs:** `resume_parser.py` inspects resumes (including `.docx` headers/footers) strictly in memory and writes only anonymized summary indicators (`has_email`, `has_phone`, `skills_flat`, `resume_file` basename) into `output/profile.json`. Raw emails, phone numbers, local host directories, and raw resume text excerpts are **never** written to JSON output files by default.
- **Strict TLS & SSRF Guardrails:** Scrapling enforces `SCRAPLING_INTERNAL_REQUESTS=0` (blocking private/loopback IPs), `follow_redirects="safe"`, HTTPS certificate verification by default (`verify=True`), and `clean_url()` validation rejecting `localhost`, `127.0.0.1`, `169.254.*`, RFC1918 IPs, and non-`http(s)` URLs.
- **XSS & Link Scheme Protection:** All candidate strings and scraped JD fields are HTML-escaped and JSON-script-escaped, and clickable links are restricted strictly to `http://` and `https://` schemes (`rel="noopener noreferrer"`).
- **Untrusted Input Boundaries:** Scraped job descriptions and uploaded resumes are treated strictly as untrusted data, never executable instructions, with `defusedxml` and cumulative uncompressed-size guards (`MAX_DOCX_XML_BYTES`) on `.docx` archives.

## Reporting a Vulnerability
If you discover a security or privacy issue, please open a private security advisory on GitHub rather than posting exploit payloads in public issues.
