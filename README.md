# Sistema Hospitalario MX

Sistema hospitalario open source para clínicas y hospitales mexicanos. El foco
del v1 es una instalación local simple con Docker, datos demo sintéticos y
flujos clínicos útiles para México: pacientes, médicos, internamientos,
expediente clínico, inventario, auditoría y expediente documental profesional.

> Estado: edición comunitaria inicial. No sustituye revisión médica, legal,
> administrativa ni regulatoria de cada institución.

## Quickstart

```bash
docker compose up --build
```

Abre `http://localhost:5000`.

Por defecto el contenedor ejecuta `flask hms init --profile demo --seed-demo`.
Revisa los logs para la contraseña generada del usuario `admin-demo`. Para
personalizar la instalación, copia `.env.example` a `.env` antes de levantar.

También puedes crear un admin explícito:

```bash
docker compose run --rm \
  -e HMS_CREATE_ADMIN=1 \
  -e HMS_ADMIN_USERNAME=admin \
  -e HMS_ADMIN_PASSWORD='cambia-esto' \
  app
```

## Perfiles

- `demo`: core clínico + expediente documental profesional + datos sintéticos.
- `clinic-core`: core clínico + expediente documental profesional, sin demo.
- `ops-lite`: inventario, auditoría y bitácoras operativas simples.
- `private-full`: perfil de compatibilidad para instalaciones privadas que
  mantengan extensiones no publicadas.

## Módulos públicos v1

- Autenticación, usuarios, roles y permisos.
- Pacientes, médicos e internamientos.
- Expediente clínico y firmas necesarias.
- Inventario básico y auditoría.
- Catálogos clínicos CIE.
- `professional-documents`: expediente documental de médicos/profesionales
  con tipos configurables, vigencias, semáforo y export.

## Extensiones privadas o apagadas por defecto

- WhatsApp/Twilio.
- COFEPRIS/medicamentos controlados.
- Recepción privada de un médico.
- Importación documental con IA y scripts de batch.
- Deploy/backups específicos de una institución.

## Configuración principal

```env
HMS_ORG_NAME=Clínica Demo MX
HMS_ORG_LEGAL_NAME=Clínica Demo MX S.A. de C.V.
HMS_ORG_ADDRESS=Dirección demo, México
HMS_ORG_PHONE=
HMS_ORG_WEBSITE=http://localhost:5000
HMS_LOGO_URL=
HMS_ICON_URL=
HMS_COUNTRY=MX
HMS_TIMEZONE=America/Mexico_City
HMS_PROFILE=demo
DATABASE_URL=sqlite:////data/hms_mx.db
UPLOAD_FOLDER=/data/uploads
LOG_DIR=/data/logs
```

## Comandos útiles

```bash
flask hms list-modules
flask hms init --profile clinic-core
flask hms create-admin --username admin
flask hms seed-demo
flask hms doctor
```

## English Summary

Sistema Hospitalario MX is an open-source hospital management system for
Mexican clinics and small hospitals. The first public version prioritizes a
simple Docker install, SQLite storage, synthetic demo data, configurable
institution branding and Mexico-specific clinical workflows.

This project is not a legal or regulatory certification. Each institution must
review its own operational, medical and compliance requirements before using it
with real patients.
