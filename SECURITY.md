# Política De Seguridad

## Español

Este proyecto maneja flujos hospitalarios y puede instalarse cerca de datos
sensibles. No abras issues públicos con datos de pacientes, documentos
profesionales, credenciales, logs con secretos, capturas con personas reales ni
exports de bases de datos.

### Reportar Una Vulnerabilidad

Reporta vulnerabilidades en privado por correo al mantenedor o mediante
GitHub Private Vulnerability Reporting cuando esté habilitado. Incluye:

- Versión o commit afectado.
- Pasos para reproducir usando solo datos sintéticos.
- Impacto y módulo afectado.
- Propuesta de corrección, si la conoces.

### Reglas De Seguridad De Datos

- Nunca subas `.env`, bases SQLite, uploads, hojas de cálculo con datos reales,
  identificaciones escaneadas, expedientes médicos, certificados profesionales,
  respaldos ni logs.
- Corre `python tools/leak_scan.py .` antes de publicar cambios.
- Usa únicamente pacientes, profesionales y documentos demo sintéticos.
- No pegues secretos en issues, PRs, screenshots ni logs de CI.

### Versiones Soportadas

La edición comunitaria pública soporta la rama `main` actual y la última imagen
Docker publicada.

## English

This project handles hospital workflows and may be installed near sensitive
data. Do not open public issues with patient data, professional documents,
credentials, logs containing secrets, screenshots with real people or database
exports.

### Reporting A Vulnerability

Report vulnerabilities privately by emailing the maintainer or by using GitHub
Private Vulnerability Reporting when enabled. Include:

- Affected version or commit.
- Reproduction steps using synthetic data only.
- Impact and affected module.
- Suggested fix, if known.

### Data Safety Rules

- Never commit `.env`, SQLite databases, uploads, spreadsheets with real data,
  scanned IDs, medical records, professional certificates, backups or logs.
- Run `python tools/leak_scan.py .` before publishing changes.
- Use synthetic demo patients, professionals and documents only.
- Do not paste secrets into issues, PRs, screenshots or CI logs.

### Supported Versions

The public community edition supports the current `main` branch and the latest
published Docker image.
