import io
import os
import uuid
from datetime import datetime, timezone
from app.utils.name_normalize import normalize_name
from flask import Blueprint, render_template, redirect, url_for, flash, request, abort, send_file, Response, current_app
from flask_login import login_required, current_user
from flask_wtf import FlaskForm
from wtforms import StringField, SelectField, PasswordField, EmailField, IntegerField
from wtforms.validators import DataRequired, Optional, Length, Email, EqualTo, ValidationError, NumberRange
import bcrypt

from flask import jsonify
from app import db
from app.models.user import User, Role, Permission, UserPermission
from app.models.audit import AuditLog
from app.routes.medicos import ESPECIALIDADES, _resolver_especialidad
from app.utils.decorators import permission_required

FOTO_UPLOAD_DIR = os.path.join('instance', 'uploads', 'fotos_empleados')

users_bp = Blueprint('users', __name__, url_prefix='/usuarios')


class UserForm(FlaskForm):
    nombre_completo = StringField('Nombre completo', validators=[DataRequired(), Length(max=150)])
    username = StringField('Usuario', validators=[DataRequired(), Length(min=3, max=80)])
    email = EmailField('Correo electrónico', validators=[Optional(), Email(), Length(max=120)])
    role_id = SelectField('Rol', coerce=int, validators=[DataRequired()])
    telefono = StringField('Teléfono', validators=[Optional(), Length(max=20)])
    # Datos profesionales (médicos)
    cedula_profesional  = StringField('Cédula profesional',   validators=[Optional(), Length(max=50)])
    cedula_especialidad = StringField('Cédula de especialidad', validators=[Optional(), Length(max=50)])
    universidad         = StringField('Universidad / Institución', validators=[Optional(), Length(max=200)])
    especialidad        = SelectField('Especialidad', choices=ESPECIALIDADES, validators=[Optional()])
    # PIN de firma — admin puede establecer el de otro usuario
    pin_firma_nuevo = StringField('Nuevo PIN de firma (4 dígitos)', validators=[
        Optional(), Length(min=4, max=4, message='El PIN debe tener exactamente 4 dígitos.')
    ])
    password = PasswordField('Contraseña', validators=[Optional(), Length(min=8,
                             message='Mínimo 8 caracteres.')])
    password2 = PasswordField('Confirmar contraseña', validators=[
        Optional(), EqualTo('password', message='Las contraseñas no coinciden.')
    ])

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.role_id.choices = [(r.id, r.name.replace('_', ' ').title())
                                for r in Role.query.order_by(Role.name).all()]

    def validate_pin_firma_nuevo(self, field):
        if field.data and not field.data.isdigit():
            raise ValidationError('El PIN debe contener solo dígitos.')

    def validate_password(self, field):
        pw = field.data
        if not pw:
            return
        errors = []
        if not any(c.isupper() for c in pw):
            errors.append('una mayúscula')
        if not any(c.isdigit() for c in pw):
            errors.append('un número')
        if not any(c in '!@#$%^&*()_+-=[]{}|;:,.<>?' for c in pw):
            errors.append('un carácter especial (!@#$%...)')
        if errors:
            raise ValidationError(f'La contraseña debe contener al menos: {", ".join(errors)}.')


@users_bp.route('/')
@login_required
@permission_required('manage_users')
def list_users():
    q                 = request.args.get('q', '').strip()
    role_id           = request.args.get('rol', type=int)
    mostrar_inactivos = request.args.get('inactivos') == '1'
    query             = User.query

    if not mostrar_inactivos:
        query = query.filter(User.is_active == True)

    if q:
        like = f'%{q}%'
        query = query.filter(
            db.or_(
                User.nombre_completo.ilike(like),
                User.username.ilike(like),
                User.email.ilike(like),
            )
        )
    if role_id:
        query = query.filter(User.role_id == role_id)

    users = query.order_by(User.nombre_completo).all()
    roles_lista = Role.query.order_by(Role.name).all()
    return render_template('users/list.html', users=users, q=q,
                           roles_lista=roles_lista, rol_filtro=role_id,
                           mostrar_inactivos=mostrar_inactivos)


@users_bp.route('/nuevo', methods=['GET', 'POST'])
@login_required
@permission_required('manage_users')
def new_user():
    form = UserForm()

    if form.validate_on_submit():
        if not form.password.data:
            form.password.errors.append('La contraseña es obligatoria al crear un usuario.')
            return render_template('users/form.html', form=form, title='Nuevo usuario')

        if User.query.filter_by(username=form.username.data).first():
            form.username.errors.append('Ese nombre de usuario ya está en uso.')
            return render_template('users/form.html', form=form, title='Nuevo usuario')

        if form.email.data:
            if User.query.filter_by(email=form.email.data.strip().lower()).first():
                form.email.errors.append('Ese correo ya está registrado.')
                return render_template('users/form.html', form=form, title='Nuevo usuario')

        pw_hash = bcrypt.hashpw(form.password.data.encode(), bcrypt.gensalt()).decode()
        user = User(
            nombre_completo=normalize_name(form.nombre_completo.data),
            username=form.username.data.strip().lower(),
            email=form.email.data.strip().lower() if form.email.data else None,
            password_hash=pw_hash,
            role_id=form.role_id.data,
            telefono=form.telefono.data.strip() or None,
            cedula_profesional=form.cedula_profesional.data.strip() or None,
            cedula_especialidad=form.cedula_especialidad.data.strip() or None,
            universidad=form.universidad.data.strip() or None,
            especialidad=_resolver_especialidad(form),
        )
        if form.pin_firma_nuevo.data:
            user.pin_firma = bcrypt.hashpw(form.pin_firma_nuevo.data.encode(), bcrypt.gensalt()).decode()
        db.session.add(user)
        db.session.flush()

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='users',
            record_id=user.id,
            new_values={'username': user.username, 'role': user.role.name},
            ip_address=request.remote_addr,
        ))
        db.session.commit()

        flash(f'Usuario {user.username} creado correctamente.', 'success')
        return redirect(url_for('users.list_users'))

    return render_template('users/form.html', form=form, title='Nuevo usuario')


@users_bp.route('/<user_id>/editar', methods=['GET', 'POST'])
@login_required
@permission_required('manage_users')
def edit_user(user_id):
    user = User.query.get_or_404(user_id)
    form = UserForm(obj=user)

    if form.validate_on_submit():
        # Verificar duplicados excluyendo al mismo usuario
        dup_username = User.query.filter(User.username == form.username.data.strip().lower(),
                                         User.id != user.id).first()
        if dup_username:
            form.username.errors.append('Ese nombre de usuario ya está en uso.')
            return render_template('users/form.html', form=form, title='Editar usuario', user=user)

        if form.email.data:
            dup_email = User.query.filter(User.email == form.email.data.strip().lower(),
                                          User.id != user.id).first()
            if dup_email:
                form.email.errors.append('Ese correo ya está registrado.')
                return render_template('users/form.html', form=form, title='Editar usuario', user=user)

        old_role = user.role.name
        user.nombre_completo = normalize_name(form.nombre_completo.data)
        user.username = form.username.data.strip().lower()
        user.email = form.email.data.strip().lower() if form.email.data else None
        user.role_id             = form.role_id.data
        user.telefono            = form.telefono.data.strip() or None
        user.cedula_profesional  = form.cedula_profesional.data.strip() or None
        user.cedula_especialidad = form.cedula_especialidad.data.strip() or None
        user.universidad         = form.universidad.data.strip() or None
        user.especialidad        = _resolver_especialidad(form)
        user.updated_at = datetime.now(timezone.utc)

        if form.password.data:
            user.password_hash = bcrypt.hashpw(form.password.data.encode(), bcrypt.gensalt()).decode()

        if form.pin_firma_nuevo.data:
            user.pin_firma = bcrypt.hashpw(form.pin_firma_nuevo.data.encode(), bcrypt.gensalt()).decode()

        firma_img = request.form.get('firma_imagen_data', '').strip()
        if firma_img and firma_img.startswith('data:image/png;base64,'):
            # Versionado: agrega una versión nueva si la firma cambió (preserva
            # la firma de los documentos firmados antes de este cambio).
            from app.utils.firmas import registrar_version_firma
            registrar_version_firma(user, firma_img, actor_id=current_user.id)

        # Foto del empleado
        foto_file = request.files.get('foto_empleado')
        if foto_file and foto_file.filename:
            ext = foto_file.filename.rsplit('.', 1)[-1].lower()
            if ext in ('jpg', 'jpeg', 'png', 'webp', 'heic', 'heif'):
                # Normalizar a JPEG
                from app.routes.expediente import _normalizar_imagen
                data, _ = _normalizar_imagen(foto_file, foto_file.filename,
                                             max_px=400, quality=82)
                foto_dir = os.path.join(current_app.root_path, '..', FOTO_UPLOAD_DIR)
                os.makedirs(foto_dir, exist_ok=True)
                # Borrar foto anterior
                if user.foto_filename:
                    old = os.path.join(foto_dir, user.foto_filename)
                    if os.path.exists(old):
                        os.remove(old)
                filename = f'{uuid.uuid4().hex}.jpg'
                with open(os.path.join(foto_dir, filename), 'wb') as f:
                    f.write(data)
                user.foto_filename = filename

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='UPDATE',
            table_name='users',
            record_id=user.id,
            old_values={'role': old_role},
            new_values={'username': user.username, 'role': user.role.name},
            ip_address=request.remote_addr,
        ))
        db.session.commit()

        flash('Usuario actualizado correctamente.', 'success')
        return redirect(url_for('users.list_users'))

    return render_template('users/form.html', form=form, title='Editar usuario', user=user)


@users_bp.route('/<user_id>/toggle', methods=['POST'])
@login_required
@permission_required('manage_users')
def toggle_user(user_id):
    user = User.query.get_or_404(user_id)

    if user.id == current_user.id:
        flash('No puedes desactivar tu propia cuenta.', 'danger')
        return redirect(url_for('users.list_users'))

    user.is_active = not user.is_active
    user.updated_at = datetime.now(timezone.utc)

    db.session.add(AuditLog(
        user_id=current_user.id,
        action='UPDATE',
        table_name='users',
        record_id=user.id,
        new_values={'is_active': user.is_active},
        ip_address=request.remote_addr,
    ))
    db.session.commit()

    estado = 'activado' if user.is_active else 'desactivado'
    flash(f'Usuario {user.username} {estado}.', 'success')
    return redirect(url_for('users.list_users'))


# ─── Gestión de permisos por ROL ──────────────────────────────────────────────

@users_bp.route('/permisos/roles')
@login_required
@permission_required('manage_users')
def permisos_roles():
    roles = Role.query.filter(Role.name != 'admin').order_by(Role.name).all()
    from itertools import groupby
    all_perms = Permission.query.order_by(Permission.module, Permission.name).all()
    perms_by_module = {}
    for p in all_perms:
        perms_by_module.setdefault(p.module, []).append(p)
    # Índice rápido: role_id → set(permission_id)
    granted = {r.id: {p.id for p in r.permissions} for r in roles}
    return render_template('users/permisos_roles.html',
                           roles=roles,
                           perms_by_module=perms_by_module,
                           granted=granted)


@users_bp.route('/permisos/roles/<int:role_id>/toggle/<int:perm_id>', methods=['POST'])
@login_required
@permission_required('manage_users')
def toggle_role_permission(role_id, perm_id):
    role = Role.query.get_or_404(role_id)
    if role.name == 'admin':
        return jsonify({'error': 'No se pueden modificar los permisos del rol administrador.'}), 403
    perm = Permission.query.get_or_404(perm_id)

    if perm in role.permissions:
        role.permissions.remove(perm)
        now_granted = False
    else:
        role.permissions.append(perm)
        now_granted = True

    db.session.add(AuditLog(
        user_id=current_user.id,
        action='UPDATE',
        table_name='roles',
        record_id=str(role.id),
        old_values={'permission': perm.name, 'granted': not now_granted},
        new_values={'permission': perm.name, 'granted': now_granted},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    return jsonify({'granted': now_granted})


# ─── Gestión de permisos por USUARIO ──────────────────────────────────────────

@users_bp.route('/<user_id>/permisos')
@login_required
@permission_required('manage_users')
def permisos_usuario(user_id):
    user = User.query.get_or_404(user_id)
    all_perms = Permission.query.order_by(Permission.module, Permission.name).all()
    perms_by_module = {}
    for p in all_perms:
        perms_by_module.setdefault(p.module, []).append(p)
    # Overrides actuales: {permission_id: True/False}
    overrides = {ov.permission_id: ov.granted for ov in user.permission_overrides}
    return render_template('users/permisos_usuario.html',
                           user=user,
                           perms_by_module=perms_by_module,
                           overrides=overrides)


@users_bp.route('/<user_id>/permisos/<int:perm_id>', methods=['POST'])
@login_required
@permission_required('manage_users')
def set_user_permission(user_id, perm_id):
    user = User.query.get_or_404(user_id)
    if user.role and user.role.name == 'admin':
        return jsonify({'error': 'No se pueden establecer overrides para el rol administrador.'}), 403

    perm = Permission.query.get_or_404(perm_id)
    data = request.get_json(force=True)
    action = data.get('action')  # 'grant' | 'deny' | 'reset'

    ov = UserPermission.query.filter_by(user_id=user.id, permission_id=perm_id).first()

    if action == 'reset':
        if ov:
            db.session.delete(ov)
        state = 'inherited'
    elif action in ('grant', 'deny'):
        granted_val = (action == 'grant')
        if ov:
            ov.granted = granted_val
        else:
            ov = UserPermission(user_id=user.id, permission_id=perm_id, granted=granted_val)
            db.session.add(ov)
        state = 'granted' if granted_val else 'denied'
    else:
        return jsonify({'error': 'Acción inválida.'}), 400

    db.session.add(AuditLog(
        user_id=current_user.id,
        action='UPDATE',
        table_name='user_permissions',
        record_id=user.id,
        old_values={'permission': perm.name},
        new_values={'permission': perm.name, 'action': action},
        ip_address=request.remote_addr,
    ))
    db.session.commit()

    effective = user.has_permission(perm.name)
    return jsonify({'state': state, 'effective': effective})


# ─── Perfil de usuario (solo lectura) ────────────────────────────────────────

@users_bp.route('/<user_id>')
@login_required
@permission_required('manage_users')
def ver_usuario(user_id):
    user = User.query.get_or_404(user_id)
    return render_template('users/detail.html', user=user)


# ─── Foto del empleado ────────────────────────────────────────────────────────

@users_bp.route('/<user_id>/foto')
@login_required
@permission_required('manage_users')
def ver_foto(user_id):
    user = User.query.get_or_404(user_id)
    if not user.foto_filename:
        abort(404)
    foto_dir = os.path.join(current_app.root_path, '..', FOTO_UPLOAD_DIR)
    path = os.path.join(foto_dir, user.foto_filename)
    if not os.path.exists(path):
        abort(404)
    return send_file(path, mimetype='image/jpeg')


# ─── Reporte PDF de empleados ─────────────────────────────────────────────────

@users_bp.route('/reporte-pdf')
@login_required
@permission_required('manage_users')
def reporte_pdf():
    rol_filtro = request.args.get('rol', '')
    q = User.query.filter_by(is_active=True)
    if rol_filtro:
        rol = Role.query.filter_by(name=rol_filtro).first()
        if rol:
            q = q.filter_by(role_id=rol.id)
    usuarios = q.order_by(User.role_id, User.nombre_completo).all()
    roles_lista = Role.query.order_by(Role.name).all()

    # Embed fotos como base64
    foto_dir = os.path.join(current_app.root_path, '..', FOTO_UPLOAD_DIR)
    fotos = {}
    for u in usuarios:
        if u.foto_filename:
            path = os.path.join(foto_dir, u.foto_filename)
            if os.path.exists(path):
                import base64
                with open(path, 'rb') as f:
                    fotos[u.id] = 'data:image/jpeg;base64,' + base64.b64encode(f.read()).decode()

    logo_path = 'file://' + os.path.join(current_app.root_path, 'static', 'img', 'Full_Logo.svg')
    html = render_template('users/reporte_pdf.html',
                           usuarios=usuarios,
                           fotos=fotos,
                           rol_filtro=rol_filtro,
                           roles_lista=roles_lista,
                           logo_path=logo_path)
    from weasyprint import HTML as WeasyprintHTML
    pdf = WeasyprintHTML(string=html, base_url='file://' + current_app.root_path + '/').write_pdf()
    nombre_archivo = f'empleados_{rol_filtro or "todos"}.pdf'
    return Response(pdf, mimetype='application/pdf',
                    headers={'Content-Disposition': f'inline; filename={nombre_archivo}'})
