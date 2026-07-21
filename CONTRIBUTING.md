# Contributing

Gracias por contribuir a Sistema Hospitalario MX.

## Antes de abrir un PR

1. Usa datos sintéticos. No subas información real de pacientes, médicos,
   instituciones, documentos, teléfonos, correos, direcciones ni credenciales.
2. Corre pruebas locales:

   ```bash
   python -m unittest discover -s tests
   ```

3. Si el cambio afecta la edición pública, genera y escanea la exportación:

   ```bash
   python tools/export_public_repo.py --output /tmp/sistema-hospitalario-mx --force
   python tools/leak_scan.py /tmp/sistema-hospitalario-mx
   ```

## Estilo de cambios

- Mantén módulos opcionales detrás del registro de módulos.
- Prefiere configuración por variables `HMS_*` sobre hardcodes institucionales.
- Agrega tests para flujos clínicos, permisos, uploads y comandos CLI.
- No mezcles refactors grandes con cambios de comportamiento clínico.

## Alcance México-first

El proyecto prioriza flujos útiles para clínicas y hospitales mexicanos. Cambios
para otros países son bienvenidos si no rompen la configuración MX por defecto.
