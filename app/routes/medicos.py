import os
import unicodedata
import uuid
import secrets
import string
import bcrypt
from datetime import datetime, timezone
from app.utils.name_normalize import normalize_name


def _parse_contactos_from_form(form_data):
    """Lee filas `contactos-N-tipo`, `contactos-N-nombre`, `contactos-N-valor`,
    `contactos-N-notas`, `contactos-N-principal` del request.form y devuelve
    lista de dicts. Ignora filas vacías. Solo 1 puede ser principal."""
    rows = {}
    for key in form_data.keys():
        if not key.startswith('contactos-'):
            continue
        try:
            _, idx, field = key.split('-', 2)
            idx = int(idx)
        except ValueError:
            continue
        rows.setdefault(idx, {})[field] = form_data.get(key, '').strip()

    contactos = []
    principal_set = False
    for idx in sorted(rows.keys()):
        r = rows[idx]
        valor = r.get('valor', '').strip()
        if not valor:
            continue
        tipo = r.get('tipo', 'movil') or 'movil'
        is_principal = r.get('principal') == 'on' and not principal_set
        if is_principal:
            principal_set = True
        contactos.append({
            'tipo': tipo,
            'nombre': r.get('nombre') or None,
            'valor': valor,
            'notas': r.get('notas') or None,
            'principal': is_principal,
            'orden': idx,
        })
    # Si nadie quedó marcado, marcar el primero
    if contactos and not principal_set:
        contactos[0]['principal'] = True
    return contactos


def _save_contactos(medico, contactos_data):
    """Reemplaza los contactos del médico con la lista nueva. cascade='all, delete-orphan'
    se encarga de borrar los viejos cuando los quitamos de la colección."""
    from app.models.medico import MedicoContacto
    medico.contactos.clear()
    for c in contactos_data:
        medico.contactos.append(MedicoContacto(**c))
    # Compat con código legacy: poblar medicos.telefono con el primer móvil/whatsapp
    legacy_phone = next((c['valor'] for c in contactos_data
                         if c['tipo'] in ('movil', 'whatsapp')), None)
    if legacy_phone:
        medico.telefono = legacy_phone[:15]
    legacy_whatsapp = next((c['valor'] for c in contactos_data
                            if c['tipo'] == 'whatsapp'), None) or legacy_phone
    if legacy_whatsapp:
        medico.whatsapp = legacy_whatsapp[:20]
from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify, session, current_app
from flask_login import login_required, current_user
from flask_wtf import FlaskForm
from flask_wtf.file import FileField, FileAllowed
from wtforms import StringField, SelectField, BooleanField
from wtforms.validators import DataRequired, Optional, Length, Email

from app import db, limiter
from app.models.medico import Medico
from app.models.user import User, Role
from app.models.audit import AuditLog
from app.utils.decorators import permission_required
from app.services import medicos_documental as medicos_doc_svc

UPLOAD_MEDICOS = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'static', 'uploads', 'medicos')


def _normalize_medico_phone(raw):
    """Normaliza teléfono mexicano a +521XXXXXXXXXX para WhatsApp."""
    if not raw:
        return None
    try:
        from app.routes.whatsapp_bot import _normalize_mx_phone
        normalized = _normalize_mx_phone(raw.strip())
        return normalized or raw.strip() or None
    except Exception:
        digits = ''.join(ch for ch in raw if ch.isdigit())
        if len(digits) >= 10:
            return digits[-10:]
        return raw.strip() or None


def _save_foto(file, medico_id):
    """Guarda la foto profesional comprimida y devuelve el filename."""
    from app.utils.images import comprimir_imagen
    os.makedirs(UPLOAD_MEDICOS, exist_ok=True)
    data, new_ext = comprimir_imagen(file, max_px=600, quality=82)
    if data:
        filename = f'{medico_id}.jpg'
        with open(os.path.join(UPLOAD_MEDICOS, filename), 'wb') as fh:
            fh.write(data)
    else:
        ext = os.path.splitext(file.filename)[1].lower() or '.jpg'
        filename = f'{medico_id}{ext}'
        file.seek(0)
        file.save(os.path.join(UPLOAD_MEDICOS, filename))
    return filename


def _slug(text):
    """Convierte 'García López' → 'garcialopez' sin acentos ni espacios."""
    text = unicodedata.normalize('NFD', text)
    text = ''.join(c for c in text if unicodedata.category(c) != 'Mn')
    return text.lower().replace(' ', '').replace('-', '')


def _generar_username(medico):
    """Genera username único: dr.<inicial_nombre><apellido_paterno>"""
    base = 'dr.' + _slug(medico.nombre)[0] + _slug(medico.apellido_paterno)
    username = base
    n = 1
    while User.query.filter_by(username=username).first():
        username = f'{base}{n}'
        n += 1
    return username


def _medico_sin_registrar_model():
    """Modelo privado de agenda si está habilitado; None en la edición pública."""
    from app.modules import module_enabled
    if not (
        module_enabled(current_app.config, 'agenda-cirugias')
        or module_enabled(current_app.config, 'agenda-consultas')
    ):
        return None
    try:
        from app.models.agenda import MedicoSinRegistrar
        return MedicoSinRegistrar
    except Exception:
        return None


medicos_bp = Blueprint('medicos', __name__, url_prefix='/medicos')


def _resolver_especialidad(form):
    """Devuelve la especialidad final: texto libre si eligió __otra__, else el valor del select."""
    val = form.especialidad.data or ''
    if val == '__otra__':
        return request.form.get('otra_especialidad', '').strip() or None
    return val or None

ESPECIALIDADES = [
    ('', '— Sin especialidad —'),
    # Médico-quirúrgicas
    ('Anestesiología',                  'Anestesiología'),
    ('Cirugía General',                 'Cirugía General'),
    ('Cirugía Cardiovascular',          'Cirugía Cardiovascular'),
    ('Cirugía de Columna',              'Cirugía de Columna'),
    ('Cirugía de Tórax',                'Cirugía de Tórax'),
    ('Cirugía Laparoscópica',           'Cirugía Laparoscópica'),
    ('Cirugía Maxilofacial',            'Cirugía Maxilofacial'),
    ('Cirugía Oncológica',              'Cirugía Oncológica'),
    ('Cirugía Plástica y Reconstructiva','Cirugía Plástica y Reconstructiva'),
    ('Cirugía Vascular',                'Cirugía Vascular'),
    ('Colposcopía',                     'Colposcopía'),
    ('Dermatología',                    'Dermatología'),
    ('Endocrinología',                  'Endocrinología'),
    ('Gastroenterología',               'Gastroenterología'),
    ('Geriatría',                       'Geriatría'),
    ('Ginecología y Obstetricia',       'Ginecología y Obstetricia'),
    ('Hematología',                     'Hematología'),
    ('Infectología',                    'Infectología'),
    ('Mastología',                      'Mastología'),
    ('Medicina de Urgencias',           'Medicina de Urgencias'),
    ('Medicina del Deporte',            'Medicina del Deporte'),
    ('Medicina Familiar',               'Medicina Familiar'),
    ('Medicina General',                'Medicina General'),
    ('Medicina Interna',                'Medicina Interna'),
    ('Nefrología',                      'Nefrología'),
    ('Neumología',                      'Neumología'),
    ('Neurocirugia',                    'Neurocirugía'),
    ('Neurología',                      'Neurología'),
    ('Oftalmología',                    'Oftalmología'),
    ('Oncología',                       'Oncología'),
    ('Ortopedia y Traumatología',       'Ortopedia y Traumatología'),
    ('Otorrinolaringología',            'Otorrinolaringología'),
    ('Pediatría',                       'Pediatría'),
    ('Psiquiatría',                     'Psiquiatría'),
    ('Radiología e Imagen',             'Radiología e Imagen'),
    ('Reumatología',                    'Reumatología'),
    ('Urología',                        'Urología'),
    ('__otra__',                        'Otra (especificar)…'),
]


class MedicoForm(FlaskForm):
    nombre = StringField('Nombre(s)', validators=[DataRequired(), Length(max=100)])
    apellido_paterno = StringField('Apellido paterno', validators=[DataRequired(), Length(max=100)])
    apellido_materno = StringField('Apellido materno', validators=[Optional(), Length(max=100)])
    cedula_profesional = StringField('Cédula profesional', validators=[Optional(), Length(max=50)])
    cedula_especialidad = StringField('Cédula de especialidad', validators=[Optional(), Length(max=50)])
    especialidad = SelectField('Especialidad', choices=ESPECIALIDADES, validators=[Optional()])
    sub_especialidad = StringField('Sub-especialidad', validators=[Optional(), Length(max=100)])
    universidad_pregrado     = StringField('Universidad (pregrado)',     validators=[Optional(), Length(max=200)])
    universidad_especialidad = StringField('Universidad (especialidad)', validators=[Optional(), Length(max=200)])
    # Campo legacy — mantiene el valor por compat con el bot mientras se migra.
    # En la UI ya no aparece como input; lo poblamos desde el primer contacto móvil/WhatsApp.
    telefono = StringField('Teléfono', validators=[Optional(), Length(max=15)])
    email = StringField('Correo electrónico', validators=[Optional(), Email(), Length(max=120)])
    activo_aseguradora = BooleanField('Activo en aseguradora (visible en sitio web)')
    foto_profesional   = FileField('Foto profesional (proporción 4:3)',
                                   validators=[Optional(),
                                               FileAllowed(['jpg', 'jpeg', 'png', 'webp'], 'Solo imágenes.')])


@medicos_bp.route('/')
@login_required
@permission_required('view_patient')
def list_medicos():
    q = request.args.get('q', '').strip()
    solo_activos = request.args.get('activos', '1')
    gmm = request.args.get('gmm', '')                  # '1' = solo activo_aseguradora
    estado_doc = request.args.get('estado_doc', '')    # 'verde'|'ambar'|'rojo'
    por_vencer = request.args.get('por_vencer', '')    # '1' = solo médicos con docs ≤60 días

    query = Medico.query
    if q:
        like = f'%{q}%'
        query = query.filter(db.or_(
            Medico.nombre.ilike(like),
            Medico.apellido_paterno.ilike(like),
            Medico.apellido_materno.ilike(like),
            Medico.cedula_profesional.ilike(like),
            Medico.especialidad.ilike(like),
        ))
    if solo_activos == '1':
        query = query.filter_by(activo=True)
    if gmm == '1':
        query = query.filter_by(activo_aseguradora=True)

    medicos = query.order_by(Medico.apellido_paterno, Medico.nombre).all()

    # Estado documental por médico — solo si el usuario puede ver expediente de TODOS.
    # Los filtros estado_doc / por_vencer son herramientas administrativas que solo
    # tienen sentido cuando se ven múltiples médicos.
    ver_documental_all = current_user.has_permission('view_medicos_documental_all')
    perfil_propio = getattr(current_user, 'medico_perfil', None)
    mi_medico_id = perfil_propio.id if perfil_propio else None
    ver_documental_propio = bool(
        mi_medico_id and current_user.has_permission('view_medicos_documental')
    )
    estado_por_medico = {}
    if ver_documental_all:
        docs_bulk = medicos_doc_svc.bulk_docs_por_medico([m.id for m in medicos])
        for m in medicos:
            estado_por_medico[m.id] = medicos_doc_svc.compute_estado_documental(
                m, docs_precargados=docs_bulk.get(m.id, []))

        if estado_doc in ('verde', 'ambar', 'rojo'):
            medicos = [m for m in medicos if estado_por_medico[m.id]['global'] == estado_doc]
        if por_vencer == '1':
            medicos = [
                m for m in medicos
                if any(t['estado'] in ('ambar', 'vencido')
                       for t in estado_por_medico[m.id]['tipos'].values())
            ]

    credenciales_nuevas = session.pop('credenciales_nuevas', None)
    MedicoSinRegistrar = _medico_sin_registrar_model()
    pendientes = []
    if MedicoSinRegistrar is not None:
        pendientes = MedicoSinRegistrar.query.order_by(MedicoSinRegistrar.nombre).all()
    return render_template(
        'medicos/list.html',
        medicos=medicos, q=q, solo_activos=solo_activos,
        gmm=gmm, estado_doc=estado_doc, por_vencer=por_vencer,
        estado_por_medico=estado_por_medico,
        ver_documental_all=ver_documental_all,
        ver_documental_propio=ver_documental_propio,
        mi_medico_id=mi_medico_id,
        credenciales_nuevas=credenciales_nuevas, pendientes=pendientes,
    )


@medicos_bp.route('/nuevo', methods=['GET', 'POST'])
@login_required
@permission_required('manage_medicos')
def nuevo_medico():
    form = MedicoForm()
    pendiente_id = request.args.get('pendiente_id', '') or request.form.get('_pendiente_id', '')

    if request.method == 'GET':
        nombre_libre = request.args.get('nombre_libre', '').strip()
        if nombre_libre:
            # Quitar prefijo Dr./Dra. y repartir en campos
            limpio = nombre_libre
            for pfx in ('Dr. ', 'Dra. ', 'Dr.', 'Dra.'):
                if limpio.startswith(pfx):
                    limpio = limpio[len(pfx):]
                    break
            partes = limpio.strip().split()
            if partes:
                form.nombre.data = partes[0]
            if len(partes) > 1:
                form.apellido_paterno.data = partes[1]
            if len(partes) > 2:
                form.apellido_materno.data = ' '.join(partes[2:])

    if form.validate_on_submit():
        medico = Medico(
            nombre=normalize_name(form.nombre.data),
            apellido_paterno=normalize_name(form.apellido_paterno.data),
            apellido_materno=normalize_name(form.apellido_materno.data) or None,
            cedula_profesional=form.cedula_profesional.data.strip() or None,
            cedula_especialidad=form.cedula_especialidad.data.strip() or None,
            especialidad=_resolver_especialidad(form),
            sub_especialidad=form.sub_especialidad.data.strip() or None,
            universidad_pregrado=form.universidad_pregrado.data.strip() or None,
            universidad_especialidad=form.universidad_especialidad.data.strip() or None,
            telefono=_normalize_medico_phone(form.telefono.data),
            email=form.email.data.strip() or None,
            activo_aseguradora=form.activo_aseguradora.data,
            created_by=current_user.id,
        )
        db.session.add(medico)
        db.session.flush()

        # Guardar contactos (móviles, WhatsApp, asistentes…)
        _save_contactos(medico, _parse_contactos_from_form(request.form))

        # Foto profesional
        foto_file = request.files.get('foto_profesional')
        if foto_file and foto_file.filename:
            medico.foto_profesional = _save_foto(foto_file, medico.id)

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='medicos',
            record_id=medico.id,
            new_values={'nombre': medico.nombre_completo, 'especialidad': medico.especialidad},
            ip_address=request.remote_addr,
        ))

        # Auto-crear usuario vinculado al médico
        rol_medico = Role.query.filter_by(name='medico').first()
        if rol_medico:
            _chars = string.ascii_letters + string.digits + '!@#$%'
            password_plano = (
                secrets.choice(string.ascii_uppercase)
                + secrets.choice(string.digits)
                + secrets.choice('!@#$%')
                + ''.join(secrets.choice(_chars) for _ in range(9))
            )
            username = _generar_username(medico)
            email_domain = current_app.config.get('HMS_USER_EMAIL_DOMAIN', 'example.local')
            email = medico.email or f'{username}@{email_domain}'
            if User.query.filter_by(email=email).first():
                email = f'{username}.{secrets.token_hex(3)}@{email_domain}'
            pw_hash = bcrypt.hashpw(password_plano.encode(), bcrypt.gensalt()).decode()
            user = User(
                nombre_completo=f'Dr. {medico.nombre_completo}',
                username=username,
                email=email,
                password_hash=pw_hash,
                role_id=rol_medico.id,
                cedula_profesional=medico.cedula_profesional,
                especialidad=medico.especialidad,
                telefono=medico.telefono,
            )
            db.session.add(user)
            db.session.flush()
            medico.user_id = user.id
            db.session.add(AuditLog(
                user_id=current_user.id,
                action='CREATE',
                table_name='users',
                record_id=user.id,
                new_values={'username': username, 'vinculado_medico': medico.nombre_completo},
                ip_address=request.remote_addr,
            ))
            db.session.commit()
            session['credenciales_nuevas'] = {
                'nombre': f'Dr. {medico.nombre_completo}',
                'username': username,
                'password': password_plano,
                'user_id': user.id,
            }
            flash(f'Médico {medico.nombre_con_titulo} registrado y cuenta de acceso creada. Anota las credenciales.', 'success')
        else:
            db.session.commit()
            flash(f'Médico {medico.nombre_con_titulo} registrado correctamente (no se encontró el rol "medico").', 'warning')

        # Limpiar de la lista de pendientes
        pid = request.form.get('_pendiente_id', '').strip()
        if pid and pid.isdigit():
            MedicoSinRegistrar = _medico_sin_registrar_model()
            if MedicoSinRegistrar is not None:
                pend = MedicoSinRegistrar.query.get(int(pid))
                if pend:
                    db.session.delete(pend)
                    db.session.commit()

        return redirect(url_for('medicos.list_medicos'))

    return render_template('medicos/form.html', form=form, title='Nuevo médico',
                           pendiente_id=pendiente_id)


@medicos_bp.route('/pendiente/<int:pendiente_id>/descartar', methods=['POST'])
@login_required
@permission_required('manage_medicos')
def pendiente_descartar(pendiente_id):
    MedicoSinRegistrar = _medico_sin_registrar_model()
    if MedicoSinRegistrar is None:
        flash('La agenda de médicos pendientes no está habilitada.', 'warning')
        return redirect(url_for('medicos.list_medicos'))
    p = MedicoSinRegistrar.query.get_or_404(pendiente_id)
    nombre = p.nombre
    db.session.delete(p)
    db.session.commit()
    flash(f'"{nombre}" eliminado de la lista de médicos pendientes.', 'success')
    return redirect(url_for('medicos.list_medicos'))


@medicos_bp.route('/<medico_id>/editar', methods=['GET', 'POST'])
@login_required
@permission_required('manage_medicos')
def editar_medico(medico_id):
    medico = Medico.query.get_or_404(medico_id)
    form = MedicoForm(obj=medico)

    if form.validate_on_submit():
        old = {'nombre': medico.nombre_completo, 'especialidad': medico.especialidad}
        medico.nombre = normalize_name(form.nombre.data)
        medico.apellido_paterno = normalize_name(form.apellido_paterno.data)
        medico.apellido_materno = normalize_name(form.apellido_materno.data) or None
        medico.cedula_profesional = form.cedula_profesional.data.strip() or None
        medico.cedula_especialidad = form.cedula_especialidad.data.strip() or None
        medico.especialidad = _resolver_especialidad(form)
        medico.sub_especialidad = form.sub_especialidad.data.strip() or None
        medico.universidad_pregrado     = form.universidad_pregrado.data.strip() or None
        medico.universidad_especialidad = form.universidad_especialidad.data.strip() or None
        # `telefono` ya no se edita directamente — _save_contactos lo sincroniza desde
        # el primer contacto móvil/WhatsApp para compat con código legacy (bot).
        medico.email = form.email.data.strip() or None
        medico.activo_aseguradora = form.activo_aseguradora.data
        medico.updated_at = datetime.now(timezone.utc)

        # Guardar contactos (móviles, WhatsApp, asistentes…) — actualiza medico.telefono/whatsapp legacy
        _save_contactos(medico, _parse_contactos_from_form(request.form))

        # Foto profesional (solo reemplaza si se sube una nueva)
        foto_file = request.files.get('foto_profesional')
        if foto_file and foto_file.filename:
            medico.foto_profesional = _save_foto(foto_file, medico.id)

        db.session.commit()

        # Auto-generar foto con IA y publicar si está activo en aseguradora
        from app.modules import module_enabled
        if (
            module_enabled(current_app.config, 'web')
            and medico.activo_aseguradora
            and medico.foto_profesional
        ):
            from app.utils.ai_photo import generate_headshot
            from app.routes.web import _render_doctores
            ai_filename = generate_headshot(medico.id, medico.foto_profesional)
            if ai_filename:
                medico.foto_profesional = ai_filename
                db.session.commit()
                flash('Foto profesional generada con IA.', 'info')
            _render_doctores()

        # Sincronizar telefono al usuario vinculado si existe
        if medico.user_id:
            user = User.query.get(medico.user_id)
            if user:
                user.telefono = medico.telefono or None

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='UPDATE',
            table_name='medicos',
            record_id=medico.id,
            old_values=old,
            new_values={'nombre': medico.nombre_completo, 'especialidad': medico.especialidad},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
        flash('Médico actualizado correctamente.', 'success')
        return redirect(url_for('medicos.list_medicos'))



    return render_template('medicos/form.html', form=form, medico=medico, title='Editar médico')


@medicos_bp.route('/buscar-json')
@login_required
@permission_required('view_patient')
@limiter.limit("60 per minute")
def buscar_json():
    q = request.args.get('q', '').strip()
    if len(q) < 2:
        return jsonify([])
    like = f'%{q}%'
    medicos = (Medico.query
               .filter(Medico.activo == True)
               .filter(db.or_(
                   Medico.nombre.ilike(like),
                   Medico.apellido_paterno.ilike(like),
                   Medico.apellido_materno.ilike(like),
                   Medico.especialidad.ilike(like),
               ))
               .order_by(Medico.apellido_paterno, Medico.nombre)
               .limit(10).all())
    return jsonify([{
        'id': m.id,
        'nombre': f'Dr. {m.nombre_completo}',
        'especialidad': m.especialidad or '',
    } for m in medicos])


@medicos_bp.route('/crear-rapido', methods=['POST'])
@login_required
@permission_required('manage_medicos')
def crear_rapido():
    data = request.get_json(silent=True) or {}
    nombre = (data.get('nombre') or '').strip()
    apellido_paterno = (data.get('apellido_paterno') or '').strip()
    apellido_materno = (data.get('apellido_materno') or '').strip() or None
    especialidad = (data.get('especialidad') or '').strip() or None
    cedula = (data.get('cedula_profesional') or '').strip() or None

    if not nombre or not apellido_paterno:
        return jsonify({'error': 'Nombre y apellido paterno son obligatorios.'}), 400

    medico = Medico(
        nombre=normalize_name(nombre),
        apellido_paterno=normalize_name(apellido_paterno),
        apellido_materno=normalize_name(apellido_materno) if apellido_materno else None,
        especialidad=especialidad,
        cedula_profesional=cedula,
        created_by=current_user.id,
    )
    db.session.add(medico)
    db.session.flush()
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='CREATE',
        table_name='medicos',
        record_id=medico.id,
        new_values={'nombre': medico.nombre_completo, 'especialidad': medico.especialidad},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    return jsonify({
        'id': medico.id,
        'nombre': f'Dr. {medico.nombre_completo}',
        'especialidad': medico.especialidad or '',
    })


@medicos_bp.route('/<medico_id>/crear-usuario', methods=['POST'])
@login_required
@permission_required('manage_users')
def crear_usuario(medico_id):
    medico = Medico.query.get_or_404(medico_id)

    if medico.user_id:
        flash('Este médico ya tiene una cuenta de usuario vinculada.', 'warning')
        return redirect(url_for('medicos.list_medicos'))

    rol_medico = Role.query.filter_by(name='medico').first()
    if not rol_medico:
        flash('No existe el rol "medico" en el sistema.', 'danger')
        return redirect(url_for('medicos.list_medicos'))

    # Generar contraseña aleatoria segura (nunca hardcodeada)
    _chars = string.ascii_letters + string.digits + '!@#$%'
    password_plano = (
        secrets.choice(string.ascii_uppercase)
        + secrets.choice(string.digits)
        + secrets.choice('!@#$%')
        + ''.join(secrets.choice(_chars) for _ in range(9))
    )
    username = _generar_username(medico)
    email_domain = current_app.config.get('HMS_USER_EMAIL_DOMAIN', 'example.local')
    email = medico.email or f'{username}@{email_domain}'

    # Asegurarse de que el email no esté duplicado
    if User.query.filter_by(email=email).first():
        email = f'{username}.{secrets.token_hex(3)}@{email_domain}'

    pw_hash = bcrypt.hashpw(password_plano.encode(), bcrypt.gensalt()).decode()
    user = User(
        nombre_completo=f'Dr. {medico.nombre_completo}',
        username=username,
        email=email,
        password_hash=pw_hash,
        role_id=rol_medico.id,
        cedula_profesional=medico.cedula_profesional,
        especialidad=medico.especialidad,
    )
    db.session.add(user)
    db.session.flush()

    medico.user_id = user.id
    medico.updated_at = datetime.now(timezone.utc)

    db.session.add(AuditLog(
        user_id=current_user.id,
        action='CREATE',
        table_name='users',
        record_id=user.id,
        new_values={'username': username, 'vinculado_medico': medico.nombre_completo},
        ip_address=request.remote_addr,
    ))
    db.session.commit()

    # Guardar credenciales en sesión para mostrarlas una sola vez
    session['credenciales_nuevas'] = {
        'nombre': f'Dr. {medico.nombre_completo}',
        'username': username,
        'password': password_plano,
        'user_id': user.id,
    }
    flash(f'Cuenta creada para Dr. {medico.nombre_completo}. Anota las credenciales.', 'success')
    return redirect(url_for('medicos.list_medicos'))


@medicos_bp.route('/<medico_id>/toggle', methods=['POST'])
@login_required
@permission_required('manage_users')
def toggle_medico(medico_id):
    medico = Medico.query.get_or_404(medico_id)
    medico.activo = not medico.activo
    medico.updated_at = datetime.now(timezone.utc)
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='UPDATE',
        table_name='medicos',
        record_id=medico.id,
        new_values={'activo': medico.activo},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    estado = 'activado' if medico.activo else 'desactivado'
    flash(f'Dr. {medico.nombre_completo} {estado}.', 'info')
    return redirect(url_for('medicos.list_medicos'))
