import re
import os
from datetime import datetime, timezone, date
from flask import Blueprint, render_template, redirect, url_for, flash, request, abort, jsonify, current_app, send_from_directory
from app.utils.name_normalize import normalize_name
from flask_login import login_required, current_user
from flask_wtf import FlaskForm
from wtforms import StringField, SelectField, DateField, TextAreaField, EmailField, BooleanField
from wtforms.validators import DataRequired, Optional, Length, Regexp, Email, ValidationError

from app import db, limiter
from app.models.patient import Patient
from app.models.audit import AuditLog
from app.utils.decorators import permission_required

patients_bp = Blueprint('patients', __name__, url_prefix='/pacientes')

TIPOS_SANGRE = ['', 'A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-']
CURP_REGEX = r'^[A-Z]{4}\d{6}[HM][A-Z]{5}[A-Z0-9]\d$'

ESTADO_CIVIL_CHOICES = [
    ('', 'Seleccionar'),
    ('soltero', 'Soltero/a'),
    ('casado', 'Casado/a'),
    ('union_libre', 'Unión libre'),
    ('divorciado', 'Divorciado/a'),
    ('viudo', 'Viudo/a'),
]

ASEGURADORAS_CHOICES = [
    ('', 'Ninguna (particular)'),
    ('GNP', 'GNP'),
    ('AXA', 'AXA'),
    ('MetLife', 'MetLife'),
    ('Mapfre', 'Mapfre'),
    ('Allianz', 'Allianz'),
    ('Inbursa', 'Inbursa'),
    ('BUPA', 'BUPA'),
    ('Plan Seguro', 'Plan Seguro'),
    ('HSBC', 'HSBC Seguros'),
    ('Atlas', 'Atlas'),
    ('Banorte', 'Banorte Generali'),
    ('Zurich', 'Zurich'),
    ('Otro', 'Otro'),
]


class PatientForm(FlaskForm):
    nombre = StringField('Nombre(s)', validators=[DataRequired(), Length(max=100)])
    apellido_paterno = StringField('Apellido paterno', validators=[DataRequired(), Length(max=100)])
    apellido_materno = StringField('Apellido materno', validators=[Optional(), Length(max=100)])
    curp = StringField('CURP', validators=[
        Optional(), Length(min=18, max=18),
        Regexp(CURP_REGEX, message='Formato de CURP inválido.')
    ])
    fecha_nacimiento = DateField('Fecha de nacimiento', validators=[Optional()])
    sexo = SelectField('Sexo', choices=[('', 'Seleccionar'), ('M', 'Masculino'), ('F', 'Femenino')],
                       validators=[Optional()])
    tipo_sangre = SelectField('Tipo de sangre',
                              choices=[(t, t if t else 'Desconocido') for t in TIPOS_SANGRE],
                              validators=[Optional()])
    ocupacion = StringField('Ocupación', validators=[Optional(), Length(max=100)])
    lugar_nacimiento = StringField('Lugar de nacimiento', validators=[Optional(), Length(max=150)])
    estado_civil = SelectField('Estado civil', choices=ESTADO_CIVIL_CHOICES, validators=[Optional()])
    identificacion_oficial_numero = StringField('Identificación oficial (número)',
                                                validators=[Optional(), Length(max=50)])
    aseguradora = SelectField('Aseguradora', choices=ASEGURADORAS_CHOICES, validators=[Optional()])
    aseguradora_otro = StringField('Otra aseguradora', validators=[Optional(), Length(max=50)])
    no_requiere_factura = BooleanField('No requiere factura')
    telefono = StringField('Teléfono', validators=[Optional(), Length(max=15)])
    email = EmailField('Correo electrónico', validators=[Optional(), Email(), Length(max=120)])
    telefono_emergencia = StringField('Teléfono', validators=[Optional(), Length(max=15)])
    contacto_emergencia_nombre = StringField('Nombre del familiar responsable',
                                             validators=[Optional(), Length(max=150)])
    contacto_emergencia_parentesco = StringField('Parentesco', validators=[Optional(), Length(max=80)])
    contacto_emergencia_direccion = TextAreaField('Domicilio del familiar responsable',
                                                  validators=[Optional()])
    identificacion_familiar_numero = StringField('Identificación oficial del familiar (número)',
                                                 validators=[Optional(), Length(max=50)])
    direccion = TextAreaField('Calle y número', validators=[DataRequired(message='La dirección del paciente es obligatoria.')])
    colonia = StringField('Colonia', validators=[Optional(), Length(max=100)])
    municipio = StringField('Municipio', validators=[Optional(), Length(max=100)])
    estado = StringField('Estado', validators=[Optional(), Length(max=50)])
    codigo_postal = StringField('Código postal', validators=[Optional(), Length(min=5, max=5)])

    def validate_fecha_nacimiento(self, field):
        if not field.data:
            return
        hoy = date.today()
        if field.data >= hoy:
            raise ValidationError('La fecha de nacimiento debe ser anterior a hoy. El paciente debe tener al menos 1 día de nacido.')
        edad = hoy.year - field.data.year - ((hoy.month, hoy.day) < (field.data.month, field.data.day))
        if edad > 150:
            raise ValidationError('La fecha de nacimiento indica una edad mayor a 150 años. Verifica el dato.')


@patients_bp.route('/')
@login_required
@permission_required('view_patient')
def list_patients():
    q = request.args.get('q', '').strip()
    page = request.args.get('page', 1, type=int)

    query = Patient.query.filter_by(activo=True)

    if q:
        like = f'%{q}%'
        query = query.filter(
            db.or_(
                Patient.nombre.ilike(like),
                Patient.apellido_paterno.ilike(like),
                Patient.apellido_materno.ilike(like),
                Patient.curp.ilike(like),
                Patient.telefono.ilike(like),
            )
        )

    patients = query.order_by(Patient.apellido_paterno, Patient.nombre).paginate(
        page=page, per_page=20, error_out=False
    )

    return render_template('patients/list.html', patients=patients, q=q)


_ASEGURADORAS_CATALOGO = {c for c, _ in ASEGURADORAS_CHOICES if c and c != 'Otro'}


def _resolver_aseguradora(form):
    """Si el select es 'Otro', tomar el texto libre. Si es vacío, None."""
    sel = (form.aseguradora.data or '').strip()
    if sel == 'Otro':
        return (form.aseguradora_otro.data or '').strip() or None
    return sel or None


def _prefill_aseguradora(form, patient):
    """En edit, si la aseguradora guardada no está en el catálogo, marca 'Otro' + texto libre."""
    val = (patient.aseguradora or '').strip()
    if val and val not in _ASEGURADORAS_CATALOGO:
        form.aseguradora.data = 'Otro'
        form.aseguradora_otro.data = val
    else:
        form.aseguradora.data = val


@patients_bp.route('/nuevo', methods=['GET', 'POST'])
@login_required
@permission_required('create_patient')
def new_patient():
    form = PatientForm()
    if not form.estado.data:
        form.estado.data = 'Jalisco'

    if form.validate_on_submit():
        # Verificar CURP duplicado
        if form.curp.data:
            existing = Patient.query.filter_by(curp=form.curp.data.upper()).first()
            if existing:
                flash('Ya existe un paciente registrado con esa CURP.', 'danger')
                return render_template('patients/form.html', form=form, title='Nuevo paciente')

        patient = Patient(
            nombre=normalize_name(form.nombre.data),
            apellido_paterno=normalize_name(form.apellido_paterno.data),
            apellido_materno=normalize_name(form.apellido_materno.data) if form.apellido_materno.data else None,
            curp=form.curp.data.upper() if form.curp.data else None,
            fecha_nacimiento=form.fecha_nacimiento.data,
            sexo=form.sexo.data or None,
            tipo_sangre=form.tipo_sangre.data or None,
            telefono=form.telefono.data or None,
            email=form.email.data or None,
            telefono_emergencia=form.telefono_emergencia.data or None,
            contacto_emergencia_nombre=form.contacto_emergencia_nombre.data or None,
            contacto_emergencia_parentesco=form.contacto_emergencia_parentesco.data or None,
            contacto_emergencia_direccion=form.contacto_emergencia_direccion.data or None,
            identificacion_familiar_numero=form.identificacion_familiar_numero.data or None,
            ocupacion=form.ocupacion.data or None,
            lugar_nacimiento=form.lugar_nacimiento.data or None,
            estado_civil=form.estado_civil.data or None,
            identificacion_oficial_numero=form.identificacion_oficial_numero.data or None,
            aseguradora=_resolver_aseguradora(form),
            no_requiere_factura=bool(form.no_requiere_factura.data),
            direccion=form.direccion.data or None,
            colonia=form.colonia.data or None,
            municipio=form.municipio.data or None,
            estado=form.estado.data or 'Jalisco',
            codigo_postal=form.codigo_postal.data or None,
            created_by=current_user.id,
        )
        db.session.add(patient)
        db.session.flush()  # obtener ID antes de commit

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='patients',
            record_id=patient.id,
            new_values={'nombre': patient.nombre_completo, 'curp': patient.curp},
            ip_address=request.remote_addr,
        ))
        db.session.commit()

        flash(f'Paciente {patient.nombre_completo} registrado correctamente.', 'success')
        return redirect(url_for('patients.patient_detail', patient_id=patient.id))

    return render_template('patients/form.html', form=form, title='Nuevo paciente')


@patients_bp.route('/<patient_id>')
@login_required
@permission_required('view_patient')
def patient_detail(patient_id):
    patient = Patient.query.get_or_404(patient_id)
    if not patient.activo and not current_user.has_role('admin'):
        abort(404)
    return render_template('patients/detail.html', patient=patient)


@patients_bp.route('/<patient_id>/editar', methods=['GET', 'POST'])
@login_required
@permission_required('edit_patient')
def edit_patient(patient_id):
    patient = Patient.query.get_or_404(patient_id)
    if not patient.activo:
        abort(404)

    form = PatientForm(obj=patient)
    if request.method == 'GET':
        _prefill_aseguradora(form, patient)

    if form.validate_on_submit():
        old_values = {'nombre': patient.nombre_completo, 'curp': patient.curp}

        # Verificar CURP duplicado (excluyendo al mismo paciente)
        if form.curp.data:
            existing = Patient.query.filter(
                Patient.curp == form.curp.data.upper(),
                Patient.id != patient.id
            ).first()
            if existing:
                flash('Ya existe otro paciente con esa CURP.', 'danger')
                return render_template('patients/form.html', form=form,
                                       title='Editar paciente', patient=patient)

        patient.nombre = normalize_name(form.nombre.data)
        patient.apellido_paterno = normalize_name(form.apellido_paterno.data)
        patient.apellido_materno = normalize_name(form.apellido_materno.data) if form.apellido_materno.data else None
        patient.curp = form.curp.data.upper() if form.curp.data else None
        patient.fecha_nacimiento = form.fecha_nacimiento.data
        patient.sexo = form.sexo.data or None
        patient.tipo_sangre = form.tipo_sangre.data or None
        patient.telefono = form.telefono.data or None
        patient.email = form.email.data or None
        patient.telefono_emergencia = form.telefono_emergencia.data or None
        patient.contacto_emergencia_nombre = form.contacto_emergencia_nombre.data or None
        patient.contacto_emergencia_parentesco = form.contacto_emergencia_parentesco.data or None
        patient.contacto_emergencia_direccion = form.contacto_emergencia_direccion.data or None
        patient.identificacion_familiar_numero = form.identificacion_familiar_numero.data or None
        patient.ocupacion = form.ocupacion.data or None
        patient.lugar_nacimiento = form.lugar_nacimiento.data or None
        patient.estado_civil = form.estado_civil.data or None
        patient.identificacion_oficial_numero = form.identificacion_oficial_numero.data or None
        patient.aseguradora = _resolver_aseguradora(form)
        patient.no_requiere_factura = bool(form.no_requiere_factura.data)
        patient.direccion = form.direccion.data or None
        patient.colonia = form.colonia.data or None
        patient.municipio = form.municipio.data or None
        patient.estado = form.estado.data or 'Jalisco'
        patient.codigo_postal = form.codigo_postal.data or None
        patient.updated_at = datetime.now(timezone.utc)

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='UPDATE',
            table_name='patients',
            record_id=patient.id,
            old_values=old_values,
            new_values={'nombre': patient.nombre_completo, 'curp': patient.curp},
            ip_address=request.remote_addr,
        ))
        db.session.commit()

        flash('Paciente actualizado correctamente.', 'success')
        return redirect(url_for('patients.patient_detail', patient_id=patient.id))

    return render_template('patients/form.html', form=form,
                           title='Editar paciente', patient=patient)


@patients_bp.route('/<patient_id>/eliminar', methods=['POST'])
@login_required
@permission_required('delete_patient')
def delete_patient(patient_id):
    patient = Patient.query.get_or_404(patient_id)
    patient.activo = False
    patient.updated_at = datetime.now(timezone.utc)

    db.session.add(AuditLog(
        user_id=current_user.id,
        action='DELETE',
        table_name='patients',
        record_id=patient.id,
        old_values={'nombre': patient.nombre_completo, 'activo': True},
        new_values={'activo': False},
        ip_address=request.remote_addr,
    ))
    db.session.commit()

    flash(f'Paciente {patient.nombre_completo} dado de baja del sistema.', 'warning')
    return redirect(url_for('patients.list_patients'))


_ID_CAMPOS = ['id_paciente_frente', 'id_paciente_reverso', 'id_familiar_frente', 'id_familiar_reverso']


def _ext_permitida(filename):
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    return ext in current_app.config.get('ALLOWED_UPLOAD_EXTENSIONS', {'jpg', 'jpeg', 'png', 'webp', 'heic', 'heif'})



@patients_bp.route('/<patient_id>/documentos', methods=['POST'])
@login_required
@permission_required('edit_patient')
def upload_documentos(patient_id):
    patient = Patient.query.get_or_404(patient_id)
    if not patient.activo:
        abort(404)

    upload_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], 'ids')
    os.makedirs(upload_dir, exist_ok=True)
    subidos = []

    for campo in _ID_CAMPOS:
        archivo = request.files.get(campo)
        if not archivo or not archivo.filename:
            continue
        if not _ext_permitida(archivo.filename):
            flash(f'Formato no permitido para {campo}. Use JPG, PNG, WEBP o PDF.', 'danger')
            return redirect(url_for('patients.patient_detail', patient_id=patient_id))

        from app.utils.images import comprimir_imagen
        data, new_ext = comprimir_imagen(archivo, max_px=1200, quality=82)
        if data:
            nombre_archivo = f'{patient_id}_{campo}.{new_ext}'
            with open(os.path.join(upload_dir, nombre_archivo), 'wb') as fh:
                fh.write(data)
        else:
            ext = archivo.filename.rsplit('.', 1)[-1].lower()
            nombre_archivo = f'{patient_id}_{campo}.{ext}'
            archivo.seek(0)
            archivo.save(os.path.join(upload_dir, nombre_archivo))
        setattr(patient, campo, nombre_archivo)
        subidos.append(campo)

    if subidos:
        patient.updated_at = datetime.now(timezone.utc)
        db.session.add(AuditLog(
            user_id=current_user.id,
            action='UPDATE',
            table_name='patients',
            record_id=patient.id,
            old_values={},
            new_values={'documentos_subidos': subidos},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
        flash('Documentos de identidad guardados correctamente.', 'success')
    else:
        flash('No se seleccionó ningún archivo.', 'warning')

    return redirect(url_for('patients.patient_detail', patient_id=patient_id))


@patients_bp.route('/<patient_id>/id-foto/<campo>')
@login_required
@permission_required('view_patient')
def ver_id_foto(patient_id, campo):
    if campo not in _ID_CAMPOS:
        abort(404)
    patient = Patient.query.get_or_404(patient_id)
    if not patient.activo and not current_user.has_role('admin'):
        abort(404)
    nombre_archivo = getattr(patient, campo)
    if not nombre_archivo:
        abort(404)
    upload_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], 'ids')
    return send_from_directory(upload_dir, nombre_archivo)


@patients_bp.route('/buscar-json')
@login_required
@permission_required('view_patient')
@limiter.limit("60 per minute")
def buscar_json():
    q = request.args.get('q', '').strip()
    if len(q) < 2:
        return jsonify([])
    like = f'%{q}%'
    pacientes = (Patient.query
                 .filter(Patient.activo == True)
                 .filter(db.or_(
                     Patient.nombre.ilike(like),
                     Patient.apellido_paterno.ilike(like),
                     Patient.apellido_materno.ilike(like),
                     Patient.curp.ilike(like),
                 ))
                 .order_by(Patient.apellido_paterno, Patient.nombre)
                 .limit(10)
                 .all())
    return jsonify([{
        'id': p.id,
        'nombre': p.nombre_completo,
        'edad': p.edad,
        'sexo': p.sexo,
        'curp': p.curp or '',
    } for p in pacientes])
