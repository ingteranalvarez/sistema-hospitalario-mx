from __future__ import annotations

import os
import secrets
import string
from datetime import date, datetime, timezone
from decimal import Decimal

import bcrypt
from flask import current_app

from app import db


def _password():
    alphabet = string.ascii_letters + string.digits + '!@#$%'
    return (
        secrets.choice(string.ascii_uppercase)
        + secrets.choice(string.digits)
        + secrets.choice('!@#$%')
        + ''.join(secrets.choice(alphabet) for _ in range(11))
    )


def _tiny_pdf_bytes():
    return (
        b'%PDF-1.4\n'
        b'1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n'
        b'2 0 obj<</Type/Pages/Count 0>>endobj\n'
        b'trailer<</Root 1 0 R>>\n%%EOF\n'
    )


def seed_demo_data(admin_password=None):
    """Seed synthetic demo data for public installs.

    Returns the generated admin-demo password when the user was newly created.
    All people, IDs and documents are artificial placeholders.
    """
    from app.models.user import Role, User
    from app.models.patient import Patient
    from app.models.medico import Medico
    from app.models.inventario import Producto
    from app.models.internamiento import Cuenta, Internamiento
    from app.models.expediente import ExpedienteMedico, NotaIngreso
    from app.models.medico_documento import MedicoDocumento

    admin_role = Role.query.filter_by(name='admin').first()
    if not admin_role:
        return None

    generated_password = None
    admin = User.query.filter_by(username='admin-demo').first()
    if not admin:
        generated_password = admin_password or _password()
        admin = User(
            username='admin-demo',
            email='admin-demo@example.local',
            nombre_completo='Administradora Demo',
            role_id=admin_role.id,
            is_active=True,
            password_hash=bcrypt.hashpw(generated_password.encode(), bcrypt.gensalt()).decode(),
        )
        db.session.add(admin)
        db.session.flush()

    medico = Medico.query.filter_by(curp='XEXX010101HNEXXXA4').first()
    if not medico:
        medico = Medico(
            nombre='Ana',
            apellido_paterno='Demo',
            apellido_materno='Profesional',
            especialidad='Medicina General',
            cedula_profesional='0000000',
            rfc='XAXX010101000',
            curp='XEXX010101HNEXXXA4',
            email='ana.demo@example.local',
            activo=True,
            activo_aseguradora=True,
            created_by=admin.id,
        )
        db.session.add(medico)
        db.session.flush()

    paciente = Patient.query.filter_by(curp='XEXX010101HNEXXXA5').first()
    if not paciente:
        paciente = Patient(
            nombre='Paciente',
            apellido_paterno='Demo',
            apellido_materno='Clínico',
            curp='XEXX010101HNEXXXA5',
            fecha_nacimiento=date(1990, 1, 1),
            sexo='M',
            telefono='5555555555',
            estado='Jalisco',
            alergias='Sin alergias conocidas (dato demo).',
            created_by=admin.id,
        )
        db.session.add(paciente)
        db.session.flush()

    producto = Producto.query.filter_by(codigo='DEMO-CONSULTA').first()
    if not producto:
        producto = Producto(
            codigo='DEMO-CONSULTA',
            nombre='Consulta general demo',
            familia='HOSPITAL',
            unidad='servicio',
            precio_venta=Decimal('750.00'),
            controla_stock=False,
            created_by=admin.id,
        )
        db.session.add(producto)
        db.session.flush()

    internamiento = Internamiento.query.filter_by(patient_id=paciente.id).first()
    if not internamiento:
        internamiento = Internamiento(
            patient_id=paciente.id,
            medico_id=medico.id,
            tipo='consulta_externa',
            motivo_ingreso='Evaluación clínica demo.',
            diagnostico_ingreso='Ejemplo de flujo clínico sintético.',
            created_by=admin.id,
        )
        db.session.add(internamiento)
        db.session.flush()

    cuenta = Cuenta.query.filter_by(internamiento_id=internamiento.id).first()
    if not cuenta:
        db.session.add(Cuenta(internamiento_id=internamiento.id))

    expediente = ExpedienteMedico.query.filter_by(internamiento_id=internamiento.id).first()
    if not expediente:
        expediente = ExpedienteMedico(
            internamiento_id=internamiento.id,
            numero=ExpedienteMedico.generar_numero(),
            created_by=admin.id,
        )
        db.session.add(expediente)
        db.session.flush()

    if not NotaIngreso.query.filter_by(expediente_id=expediente.id).first():
        db.session.add(NotaIngreso(
            expediente_id=expediente.id,
            fecha_hora=datetime.now(timezone.utc).replace(tzinfo=None),
            contenido='Nota de ingreso demo. No contiene datos reales.',
            nombre_medico=medico.nombre_con_titulo,
            created_by=admin.id,
        ))

    if not MedicoDocumento.query.filter_by(
        medico_id=medico.id,
        tipo='cedula_profesional',
        activo=True,
    ).first():
        doc_dir = os.path.join(current_app.config['MEDICOS_UPLOAD_DIR'], medico.id)
        os.makedirs(doc_dir, exist_ok=True)
        filename = 'cedula_profesional_demo.pdf'
        with open(os.path.join(doc_dir, filename), 'wb') as fh:
            fh.write(_tiny_pdf_bytes())
        db.session.add(MedicoDocumento(
            medico_id=medico.id,
            tipo='cedula_profesional',
            archivo_path=f'{medico.id}/{filename}',
            nombre_original=filename,
            fecha_vencimiento=date(2035, 12, 31),
            notas='Documento sintético generado por seed-demo.',
            uploaded_by=admin.id,
        ))

    db.session.commit()
    return generated_password
