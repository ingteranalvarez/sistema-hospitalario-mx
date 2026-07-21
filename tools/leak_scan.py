#!/usr/bin/env python3
"""Fail a public export if private hospital data or operational markers leak."""
from __future__ import annotations

import argparse
from pathlib import Path
import re


FORBIDDEN_PATTERNS = {
    'private_brand': re.compile(r'M[eé]d[eé]ric|Mederic|mederic', re.IGNORECASE),
    'private_person': re.compile(
        r'Dr\.?\s+Daniel\s+Ter[aá]n|Ter[aá]n\s+Mares|Ter[aá]n\s+[ÁA]lvarez|'
        r'Dr\.?\s+Ter[aá]n|daniel\.teran|daniteran122|'
        r'teran[_-]recepcion|teran_pacientes|teran_consultas|teran_documentos',
        re.IGNORECASE,
    ),
    'private_email_domain': re.compile(r'mederich|mederic', re.IGNORECASE),
    'private_ip': re.compile(r'\b(?:192\.168\.100\.213|100\.117\.174\.12)\b'),
    'onedrive_path': re.compile(r'OneDrive|Documentos Legales|00 Medicos', re.IGNORECASE),
    'server_path': re.compile(r'/var/www/mederic|/home/daniteran122|/Users/daniteran122'),
    'secret_assignment': re.compile(
        r'(SECRET_KEY|TWILIO_AUTH_TOKEN|ANTHROPIC_API_KEY|FAL_KEY|PASSWORD|PASS)\s*=\s*[^#\s][^\n]+'
    ),
}

SKIP_DIRS = {'.git', '__pycache__', '.pytest_cache', 'instance', 'venv', '.venv'}
SKIP_SUFFIXES = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.pdf', '.docx', '.xlsx', '.xls', '.db'}
ALLOW_FILES = {'.env.example'}
ALLOW_REL_PATHS = {'tools/leak_scan.py'}
SAFE_SECRET_LINE_MARKERS = (
    'os.environ.get(',
    'os.getenv(',
    'cambia-esto',
    'change-me',
    'changeme',
    'example',
    '<define',
    '<your',
    '<tu-',
    'openssl rand',
)


def _iter_files(root: Path):
    for path in root.rglob('*'):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() in SKIP_SUFFIXES:
            continue
        yield path


def scan(root: Path) -> list[str]:
    findings: list[str] = []
    for path in _iter_files(root):
        rel = path.relative_to(root)
        if str(rel) in ALLOW_REL_PATHS:
            continue
        try:
            text = path.read_text(encoding='utf-8')
        except UnicodeDecodeError:
            continue
        for name, pattern in FORBIDDEN_PATTERNS.items():
            if path.name in ALLOW_FILES and name == 'secret_assignment':
                continue
            match = pattern.search(text)
            if match:
                line = text[:match.start()].count('\n') + 1
                line_text = text.splitlines()[line - 1]
                if name == 'secret_assignment' and any(
                    marker in line_text.lower() for marker in SAFE_SECRET_LINE_MARKERS
                ):
                    continue
                findings.append(f'{rel}:{line}: {name}: {match.group(0)[:80]}')
    return findings


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    args = parser.parse_args()

    findings = scan(args.root.resolve())
    if findings:
        print('Leak scan failed:')
        for finding in findings:
            print(f'  {finding}')
        raise SystemExit(1)
    print('Leak scan passed.')


if __name__ == '__main__':
    main()
