# Sistema Hospitalario MX

![Sistema Hospitalario MX](brand/badge-github.svg)

## Español

Sistema hospitalario open source para clínicas y hospitales mexicanos. El foco
del v1 es una instalación local simple con Docker, datos demo sintéticos y
flujos clínicos útiles para México: pacientes, médicos, internamientos,
expediente clínico, inventario, auditoría y expediente documental profesional.

> Estado: edición comunitaria inicial. No sustituye revisión médica, legal,
> administrativa ni regulatoria de cada institución.

### Inicio Rápido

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

### Perfiles

- `demo`: core clínico + expediente documental profesional + datos sintéticos.
- `clinic-core`: core clínico + expediente documental profesional, sin demo.
- `ops-lite`: inventario, auditoría y bitácoras operativas simples.
- `private-full`: perfil de compatibilidad para instalaciones privadas que
  mantengan extensiones no publicadas.

### Módulos Públicos V1

- Autenticación, usuarios, roles y permisos.
- Pacientes, médicos e internamientos.
- Expediente clínico y firmas necesarias.
- Inventario básico y auditoría.
- Catálogos clínicos CIE.
- `professional-documents`: expediente documental de médicos/profesionales
  con tipos configurables, vigencias, semáforo y export.

### Extensiones Privadas O Apagadas Por Defecto

- WhatsApp/Twilio.
- COFEPRIS/medicamentos controlados.
- Recepción privada de un médico.
- Importación documental con IA y scripts de batch.
- Deploy/backups específicos de una institución.

### Configuración Principal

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

### Comandos Útiles

```bash
flask hms list-modules
flask hms init --profile clinic-core
flask hms create-admin --username admin
flask hms seed-demo
flask hms doctor
```

### Identidad Visual

La identidad oficial vive en [`brand/`](brand/): logo horizontal, logo vertical,
isotipo, favicons, iconos de app, banner GitHub, Open Graph y manual de marca.
La app usa por defecto `app/static/img/Full_Logo.svg` y
`app/static/img/Short_logo.svg`, que están alineados con esos assets.

## English

Sistema Hospitalario MX is an open-source hospital management system for Mexican
clinics and small hospitals. The first public version prioritizes a simple local
Docker install, SQLite storage, synthetic demo data, configurable institutional
branding and Mexico-first clinical workflows: patients, professionals,
admissions, clinical records, inventory, audit logs and professional document
management.

> Status: early community edition. This project does not replace medical, legal,
> administrative or regulatory review by each institution.

### Quickstart

```bash
docker compose up --build
```

Open `http://localhost:5000`.

By default, the container runs `flask hms init --profile demo --seed-demo`.
Check the logs for the generated `admin-demo` password. To customize the
installation, copy `.env.example` to `.env` before starting the stack.

You can also create an explicit admin:

```bash
docker compose run --rm \
  -e HMS_CREATE_ADMIN=1 \
  -e HMS_ADMIN_USERNAME=admin \
  -e HMS_ADMIN_PASSWORD='change-this' \
  app
```

### Profiles

- `demo`: clinical core + professional document management + synthetic demo data.
- `clinic-core`: clinical core + professional document management, without demo data.
- `ops-lite`: inventory, audit logs and lightweight operations logs.
- `private-full`: compatibility profile for private installations that keep
  unpublished extensions.

### Public Modules V1

- Authentication, users, roles and permissions.
- Patients, professionals and admissions.
- Clinical records and required signatures.
- Basic inventory and audit logs.
- ICD clinical catalogs.
- `professional-documents`: professional document management with configurable
  document types, expirations, status indicators and export.

### Private Or Disabled-By-Default Extensions

- WhatsApp/Twilio.
- COFEPRIS/controlled medicines.
- Private reception for a specific professional.
- AI document import and batch scripts.
- Institution-specific deployment and backups.

### Main Configuration

```env
HMS_ORG_NAME=Demo Clinic MX
HMS_ORG_LEGAL_NAME=Demo Clinic MX S.A. de C.V.
HMS_ORG_ADDRESS=Demo address, Mexico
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

### Useful Commands

```bash
flask hms list-modules
flask hms init --profile clinic-core
flask hms create-admin --username admin
flask hms seed-demo
flask hms doctor
```

### Brand Identity

The official brand identity lives in [`brand/`](brand/): horizontal logo,
vertical logo, symbol, favicons, app icons, GitHub banner, Open Graph image and
brand guidelines. The app uses `app/static/img/Full_Logo.svg` and
`app/static/img/Short_logo.svg` by default, aligned with those assets.
