# Security Policy

This project handles healthcare workflows and may be used near sensitive data.
Do not open public issues with patient data, professional documents,
credentials, logs containing secrets, screenshots with real people, or database
exports.

## Reporting a Vulnerability

Email the maintainer privately or use GitHub's private vulnerability reporting
when enabled. Include:

- Affected version or commit.
- Steps to reproduce with synthetic data.
- Impact and affected module.
- Suggested fix, if known.

## Data Safety Rules

- Never commit `.env`, SQLite databases, uploads, spreadsheets with real data,
  scanned IDs, medical records, professional certificates, backups or logs.
- Use `tools/leak_scan.py <public-export-dir>` before publishing a public tree.
- Use synthetic demo patients, professionals and documents only.

## Supported Version

The public community edition supports the latest released Docker image and the
current `main` branch.
