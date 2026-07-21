# Contribuir

## Español

Gracias por contribuir a Sistema Hospitalario MX.

### Antes De Abrir Un PR

1. Usa datos sintéticos. No subas información real de pacientes, médicos,
   instituciones, documentos, teléfonos, correos, direcciones ni credenciales.
2. Corre pruebas locales:

   ```bash
   python -m unittest discover -s tests
   ```

3. Ejecuta el scanner de fugas:

   ```bash
   python tools/leak_scan.py .
   ```

4. Si cambias instalación, Docker o dependencias, verifica también:

   ```bash
   flask hms doctor
   flask hms list-modules
   ```

### Estilo De Cambios

- Mantén módulos opcionales detrás del registro de módulos.
- Prefiere configuración por variables `HMS_*` sobre hardcodes institucionales.
- Agrega tests para flujos clínicos, permisos, uploads y comandos CLI.
- No mezcles refactors grandes con cambios de comportamiento clínico.
- La documentación pública debe ser bilingüe: primero español, después inglés.

### Alcance México-First

El proyecto prioriza flujos útiles para clínicas y hospitales mexicanos.
Cambios para otros países son bienvenidos si no rompen la configuración MX por
defecto.

## English

Thank you for contributing to Sistema Hospitalario MX.

### Before Opening A PR

1. Use synthetic data. Do not commit real patient, professional, institutional,
   document, phone, email, address or credential data.
2. Run local tests:

   ```bash
   python -m unittest discover -s tests
   ```

3. Run the leak scanner:

   ```bash
   python tools/leak_scan.py .
   ```

4. If you change installation, Docker or dependencies, also verify:

   ```bash
   flask hms doctor
   flask hms list-modules
   ```

### Change Style

- Keep optional modules behind the module registry.
- Prefer `HMS_*` environment configuration over institution-specific hardcodes.
- Add tests for clinical flows, permissions, uploads and CLI commands.
- Do not mix large refactors with clinical behavior changes.
- Public documentation should be bilingual: Spanish first, then English.

### Mexico-First Scope

The project prioritizes workflows useful for Mexican clinics and hospitals.
Changes for other countries are welcome when they do not break the default MX
configuration.
