"""
Módulo Mantenimiento — Sistema Hospitalario MX
Rutas para planes, registros, fotos, aprobaciones y bitácoras de cloración.
"""
import calendar
import json
import os
import uuid
from datetime import datetime, date

from flask import (Blueprint, Response, render_template, redirect, url_for,
                   flash, request, abort, jsonify, current_app, send_file)
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename

from app import db, TZ_LOCAL
from app.models.mantenimiento import (
    AreaMantenimiento, PlanMantenimiento,
    RegistroMantenimiento, FotoRegistroMant, AprobacionRegistroMant,
    BitacoraCloracion,
    PERIODICIDADES, PROGRAMAS_MANTENIMIENTO, SISTEMAS_AGUA, RANGOS_CLORO,
)
from app.models.user import User
from app.models.audit import AuditLog
from app.utils.decorators import permission_required, fill_or_manage_mant

mantenimiento_bp = Blueprint('mantenimiento', __name__, url_prefix='/mantenimiento')

_FOTO_EXTS = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'heic', 'heif'}
_PDF_EXTS = {'pdf'}
_EVIDENCIA_EXTS = _FOTO_EXTS | _PDF_EXTS
_FOTO_VARIANTS = ('jpg', 'jpeg', 'png', 'webp')
_FOTO_PLACEHOLDER = b'''<svg xmlns="http://www.w3.org/2000/svg" width="320" height="240" viewBox="0 0 320 240" role="img" aria-label="Foto no disponible">
  <rect width="320" height="240" fill="#f8f9fa"/>
  <rect x="1" y="1" width="318" height="238" fill="none" stroke="#dee2e6" stroke-width="2"/>
  <path d="M112 145l31-36 24 27 16-18 29 27H112z" fill="#adb5bd"/>
  <circle cx="205" cy="88" r="15" fill="#adb5bd"/>
  <text x="160" y="185" text-anchor="middle" font-family="Arial, sans-serif" font-size="18" fill="#6c757d">Foto no disponible</text>
</svg>'''


def _foto_dir():
    return os.path.join(current_app.static_folder, 'uploads', 'mantenimiento')


def _allowed_foto(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in _EVIDENCIA_EXTS


def _is_pdf(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in _PDF_EXTS


def _safe_foto_filename(filename):
    return secure_filename(os.path.basename(filename or ''))


def _foto_path_for(filename):
    safe_name = _safe_foto_filename(filename)
    if not safe_name:
        return None

    foto_dir = _foto_dir()
    candidates = [safe_name]
    base, ext = os.path.splitext(safe_name)
    if ext:
        for variant in _FOTO_VARIANTS:
            candidate = f'{base}.{variant}'
            if candidate not in candidates:
                candidates.append(candidate)

    for candidate in candidates:
        path = os.path.abspath(os.path.join(foto_dir, candidate))
        if os.path.commonpath([os.path.abspath(foto_dir), path]) != os.path.abspath(foto_dir):
            continue
        if os.path.isfile(path):
            return path
    return None


def _foto_placeholder_response():
    return Response(_FOTO_PLACEHOLDER, mimetype='image/svg+xml')


def _guardar_foto_registro(reg, foto, tipo_foto='general'):
    os.makedirs(_foto_dir(), exist_ok=True)
    if _is_pdf(foto.filename):
        fname = f"mant_{reg.id[:8]}_{uuid.uuid4().hex[:6]}.pdf"
        foto.seek(0)
        foto.save(os.path.join(_foto_dir(), fname))
        return FotoRegistroMant(
            registro_id=reg.id,
            filename=fname,
            tipo=tipo_foto,
        )

    from app.utils.images import comprimir_imagen

    data, new_ext = comprimir_imagen(foto, max_px=1600, quality=82)
    if data:
        ext = new_ext or 'jpg'
        fname = f"mant_{reg.id[:8]}_{uuid.uuid4().hex[:6]}.{ext}"
        with open(os.path.join(_foto_dir(), fname), 'wb') as fh:
            fh.write(data)
    else:
        ext = foto.filename.rsplit('.', 1)[1].lower()
        fname = f"mant_{reg.id[:8]}_{uuid.uuid4().hex[:6]}.{ext}"
        foto.seek(0)
        foto.save(os.path.join(_foto_dir(), fname))

    return FotoRegistroMant(
        registro_id=reg.id,
        filename=fname,
        tipo=tipo_foto,
    )


def _now():
    return datetime.now(TZ_LOCAL).replace(tzinfo=None)


def _puede_aprobar_registro_propio(reg, rol, user):
    return (
        rol == 'jefe_mantenimiento'
        and reg.realizado_por_id == user.id
        and user.has_permission('aprobar_jefe_mant')
    )


# ── Dashboard ─────────────────────────────────────────────────────────────────

@mantenimiento_bp.route('/')
@login_required
@fill_or_manage_mant
def dashboard():
    planes_activos = PlanMantenimiento.query.filter_by(activo=True).all()

    vencidos  = sorted([p for p in planes_activos if p.estado_alerta == 'vencido'],
                       key=lambda p: p.next_due or date.min)
    proximos  = sorted([p for p in planes_activos if p.estado_alerta == 'proximo'],
                       key=lambda p: p.next_due or date.max)
    corriente = [p for p in planes_activos if p.estado_alerta == 'al_corriente']

    # Últimos 10 registros
    ultimos = (RegistroMantenimiento.query
               .order_by(RegistroMantenimiento.created_at.desc())
               .limit(10).all())

    # Programas con sus planes agrupados
    programas_map = {clave: label for clave, label in PROGRAMAS_MANTENIMIENTO}
    programas_data = []
    for clave, label in PROGRAMAS_MANTENIMIENTO:
        planes_prog = [p for p in planes_activos
                       if (p.programa or 'general') == clave]
        # Solo los preventivos aportan alertas de vencimiento
        preventivos = [p for p in planes_prog if p.tipo == 'preventivo']
        v  = sum(1 for p in preventivos if p.estado_alerta == 'vencido')
        pr = sum(1 for p in preventivos if p.estado_alerta == 'proximo')
        ok = sum(1 for p in preventivos if p.estado_alerta == 'al_corriente')
        programas_data.append({
            'clave': clave,
            'label': label,
            'planes': planes_prog,
            'vencidos': v,
            'proximos': pr,
            'corriente': ok,
        })

    # Áreas con sus planes (para referencia rápida)
    areas_todas = AreaMantenimiento.query.order_by(AreaMantenimiento.nombre).all()

    # Cloraciones pendientes de aprobación mensual
    anio_actual = date.today().year
    cloraciones_pendientes = (BitacoraCloracion.query
                              .filter_by(anio=anio_actual)
                              .filter(
                                  (BitacoraCloracion.aprobado_jefe == False) |
                                  (BitacoraCloracion.aprobado_rs == False)
                              ).count())

    hoy = date.today()

    return render_template(
        'mantenimiento/dashboard.html',
        vencidos=vencidos,
        proximos=proximos,
        corriente=corriente,
        ultimos=ultimos,
        programas_data=programas_data,
        areas=areas_todas,
        cloraciones_pendientes=cloraciones_pendientes,
        hoy=hoy,
    )


# ── Áreas ─────────────────────────────────────────────────────────────────────

@mantenimiento_bp.route('/areas')
@login_required
@permission_required('manage_mantenimiento')
def areas():
    todas = AreaMantenimiento.query.order_by(AreaMantenimiento.nombre).all()
    return render_template('mantenimiento/areas.html', areas=todas)


@mantenimiento_bp.route('/areas/nueva', methods=['POST'])
@login_required
@permission_required('manage_mantenimiento')
def area_nueva():
    nombre = request.form.get('nombre', '').strip()
    desc   = request.form.get('descripcion', '').strip()
    if not nombre or len(nombre) < 2:
        flash('El nombre del área debe tener al menos 2 caracteres.', 'danger')
        return redirect(url_for('mantenimiento.areas'))
    if AreaMantenimiento.query.filter_by(nombre=nombre).first():
        flash(f'Ya existe un área con el nombre "{nombre}".', 'warning')
        return redirect(url_for('mantenimiento.areas'))
    area = AreaMantenimiento(nombre=nombre, descripcion=desc or None)
    db.session.add(area)
    db.session.flush()
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='CREATE',
        table_name='mant_areas',
        record_id=str(area.id),
        new_values={'nombre': area.nombre, 'descripcion': area.descripcion},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    flash(f'Área "{nombre}" creada.', 'success')
    return redirect(url_for('mantenimiento.areas'))


@mantenimiento_bp.route('/areas/<int:area_id>/editar', methods=['POST'])
@login_required
@permission_required('manage_mantenimiento')
def area_editar(area_id):
    area = AreaMantenimiento.query.get_or_404(area_id)
    area.nombre      = request.form.get('nombre', area.nombre).strip()
    area.descripcion = request.form.get('descripcion', '').strip() or None
    area.activo      = request.form.get('activo') == '1'
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='UPDATE',
        table_name='mant_areas',
        record_id=str(area.id),
        new_values={'nombre': area.nombre, 'descripcion': area.descripcion,
                    'activo': area.activo},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    flash('Área actualizada.', 'success')
    return redirect(url_for('mantenimiento.areas'))


# ── Planes ────────────────────────────────────────────────────────────────────

@mantenimiento_bp.route('/planes')
@login_required
@permission_required('manage_mantenimiento')
def planes():
    area_filter     = request.args.get('area', type=int)
    programa_filter = request.args.get('programa', '').strip() or None
    q = (PlanMantenimiento.query
         .join(AreaMantenimiento, isouter=True)
         .order_by(AreaMantenimiento.nombre, PlanMantenimiento.nombre))
    if area_filter:
        q = q.filter(PlanMantenimiento.area_id == area_filter)
    if programa_filter:
        q = q.filter(PlanMantenimiento.programa == programa_filter)
    todos = q.all()
    areas = AreaMantenimiento.query.filter_by(activo=True).order_by(AreaMantenimiento.nombre).all()
    area_sel = AreaMantenimiento.query.get(area_filter) if area_filter else None
    programa_label = dict(PROGRAMAS_MANTENIMIENTO).get(programa_filter) if programa_filter else None
    return render_template('mantenimiento/planes.html',
                           planes=todos, areas=areas,
                           periodicidades=PERIODICIDADES,
                           area_sel=area_sel,
                           programa_filter=programa_filter,
                           programa_label=programa_label,
                           programas=PROGRAMAS_MANTENIMIENTO)


@mantenimiento_bp.route('/planes/nuevo', methods=['GET', 'POST'])
@login_required
@permission_required('manage_mantenimiento')
def plan_nuevo():
    areas = AreaMantenimiento.query.filter_by(activo=True).order_by(AreaMantenimiento.nombre).all()
    if request.method == 'POST':
        tipo         = request.form.get('tipo', 'preventivo')
        bitacora_tipo = request.form.get('bitacora_tipo', '').strip() or None
        if tipo != 'bitacora':
            bitacora_tipo = None
        plan = PlanMantenimiento(
            area_id             = request.form.get('area_id', type=int) or None,
            nombre              = request.form['nombre'].strip(),
            descripcion         = request.form.get('descripcion', '').strip() or None,
            periodicidad        = request.form.get('periodicidad'),
            instrucciones       = request.form.get('instrucciones', '').strip() or None,
            requiere_aprobacion = request.form.get('requiere_aprobacion') == '1',
            tipo                = tipo,
            bitacora_tipo       = bitacora_tipo,
            programa            = request.form.get('programa', 'general'),
        )
        db.session.add(plan)
        db.session.flush()
        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='mant_planes',
            record_id=str(plan.id),
            new_values={'nombre': plan.nombre, 'area_id': plan.area_id,
                        'tipo': plan.tipo, 'periodicidad': plan.periodicidad,
                        'programa': plan.programa},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
        flash(f'Plan "{plan.nombre}" creado.', 'success')
        return redirect(url_for('mantenimiento.planes'))
    return render_template('mantenimiento/plan_form.html',
                           areas=areas, periodicidades=PERIODICIDADES,
                           programas=PROGRAMAS_MANTENIMIENTO, plan=None)


@mantenimiento_bp.route('/planes/<int:plan_id>/editar', methods=['GET', 'POST'])
@login_required
@permission_required('manage_mantenimiento')
def plan_editar(plan_id):
    plan  = PlanMantenimiento.query.get_or_404(plan_id)
    areas = AreaMantenimiento.query.filter_by(activo=True).order_by(AreaMantenimiento.nombre).all()
    if request.method == 'POST':
        tipo         = request.form.get('tipo', 'preventivo')
        bitacora_tipo = request.form.get('bitacora_tipo', '').strip() or None
        if tipo != 'bitacora':
            bitacora_tipo = None
        plan.area_id             = request.form.get('area_id', type=int) or None
        plan.nombre              = request.form['nombre'].strip()
        plan.descripcion         = request.form.get('descripcion', '').strip() or None
        plan.periodicidad        = request.form.get('periodicidad')
        plan.instrucciones       = request.form.get('instrucciones', '').strip() or None
        plan.requiere_aprobacion = request.form.get('requiere_aprobacion') == '1'
        plan.activo              = request.form.get('activo') == '1'
        plan.tipo                = tipo
        plan.bitacora_tipo       = bitacora_tipo
        plan.programa            = request.form.get('programa', 'general')
        db.session.add(AuditLog(
            user_id=current_user.id,
            action='UPDATE',
            table_name='mant_planes',
            record_id=str(plan.id),
            new_values={'nombre': plan.nombre, 'area_id': plan.area_id,
                        'tipo': plan.tipo, 'periodicidad': plan.periodicidad,
                        'programa': plan.programa, 'activo': plan.activo},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
        flash('Plan actualizado.', 'success')
        return redirect(url_for('mantenimiento.planes'))
    return render_template('mantenimiento/plan_form.html',
                           areas=areas, periodicidades=PERIODICIDADES,
                           programas=PROGRAMAS_MANTENIMIENTO, plan=plan)


# ── Registros ─────────────────────────────────────────────────────────────────

@mantenimiento_bp.route('/registros')
@login_required
@fill_or_manage_mant
def registros():
    q      = RegistroMantenimiento.query
    area_f = request.args.get('area', type=int)
    tipo_f = request.args.get('tipo')
    mes_f  = request.args.get('mes')    # YYYY-MM

    if area_f:
        q = q.filter(RegistroMantenimiento.area_id == area_f)
    if tipo_f:
        q = q.filter(RegistroMantenimiento.tipo == tipo_f)
    if mes_f:
        try:
            y, m = map(int, mes_f.split('-'))
            desde = date(y, m, 1)
            hasta = date(y, m+1, 1) if m < 12 else date(y+1, 1, 1)
            q = q.filter(RegistroMantenimiento.fecha >= desde,
                         RegistroMantenimiento.fecha < hasta)
        except Exception:
            pass

    registros_list = q.order_by(RegistroMantenimiento.fecha.desc()).all()
    areas = AreaMantenimiento.query.order_by(AreaMantenimiento.nombre).all()

    return render_template('mantenimiento/registros.html',
                           registros=registros_list,
                           areas=areas,
                           area_f=area_f, tipo_f=tipo_f, mes_f=mes_f)


@mantenimiento_bp.route('/registros/nuevo', methods=['GET', 'POST'])
@login_required
@fill_or_manage_mant
def registro_nuevo():
    areas = AreaMantenimiento.query.filter_by(activo=True).order_by(AreaMantenimiento.nombre).all()
    planes_activos = PlanMantenimiento.query.filter_by(activo=True).order_by(PlanMantenimiento.nombre).all()

    if request.method == 'POST':
        tipo      = request.form.get('tipo', 'no_programado')
        plan_id   = request.form.get('plan_id', type=int) or None
        area_id   = request.form.get('area_id', type=int) or None
        equipo_ref = request.form.get('equipo_ref', '').strip() or None

        fecha_str = request.form.get('fecha', '')
        try:
            fecha = datetime.strptime(fecha_str, '%Y-%m-%d').date()
        except ValueError:
            fecha = date.today()

        reg = RegistroMantenimiento(
            plan_id          = plan_id,
            area_id          = area_id,
            tipo             = tipo,
            equipo_ref       = equipo_ref,
            fecha            = fecha,
            realizado_por_id = current_user.id,
            observaciones    = request.form.get('observaciones', '').strip() or None,
            estado           = request.form.get('estado', 'completado'),
        )
        db.session.add(reg)
        db.session.flush()   # get reg.id
        auto_aprobado_jefe = False

        if current_user.has_permission('aprobar_jefe_mant'):
            db.session.add(AprobacionRegistroMant(
                registro_id=reg.id,
                aprobador_id=current_user.id,
                rol='jefe_mantenimiento',
                fecha=_now(),
            ))
            auto_aprobado_jefe = True

        for foto in request.files.getlist('fotos'):
            if foto and foto.filename and _allowed_foto(foto.filename):
                tipo_foto = request.form.get('tipo_foto', 'general')
                db.session.add(_guardar_foto_registro(reg, foto, tipo_foto))

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='mant_registros',
            record_id=str(reg.id),
            new_values={'fecha': str(reg.fecha), 'plan_id': reg.plan_id,
                        'area_id': reg.area_id, 'tipo': reg.tipo,
                        'estado': reg.estado,
                        'auto_aprobado_jefe': auto_aprobado_jefe},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
        if auto_aprobado_jefe:
            flash('Registro guardado y aprobado como Jefe de Mantenimiento.', 'success')
        else:
            flash('Registro guardado.', 'success')
        return redirect(url_for('mantenimiento.registro_detalle', registro_id=reg.id))

    plan_pre = request.args.get('plan', type=int)
    return render_template('mantenimiento/registro_form.html',
                           areas=areas,
                           planes=planes_activos,
                           plan_pre=plan_pre,
                           hoy=date.today().strftime('%Y-%m-%d'))


@mantenimiento_bp.route('/registros/<registro_id>')
@login_required
@fill_or_manage_mant
def registro_detalle(registro_id):
    reg = RegistroMantenimiento.query.get_or_404(registro_id)
    return render_template('mantenimiento/registro_detalle.html', reg=reg)


@mantenimiento_bp.route('/fotos/<int:foto_id>')
@login_required
@fill_or_manage_mant
def registro_foto_ver(foto_id):
    foto = FotoRegistroMant.query.get_or_404(foto_id)
    path = _foto_path_for(foto.filename)
    if not path:
        current_app.logger.warning(
            'Foto de mantenimiento no encontrada: id=%s filename=%s',
            foto.id, foto.filename,
        )
        return _foto_placeholder_response()
    return send_file(path)


@mantenimiento_bp.route('/registros/<registro_id>/foto', methods=['POST'])
@login_required
@fill_or_manage_mant
def registro_foto(registro_id):
    reg  = RegistroMantenimiento.query.get_or_404(registro_id)
    foto = request.files.get('foto')
    if not foto or not foto.filename or not _allowed_foto(foto.filename):
        flash('Archivo no válido.', 'danger')
        return redirect(url_for('mantenimiento.registro_detalle', registro_id=registro_id))

    tipo_foto = request.form.get('tipo_foto', 'general')
    foto_reg = _guardar_foto_registro(reg, foto, tipo_foto)
    db.session.add(foto_reg)
    db.session.flush()
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='CREATE',
        table_name='mant_fotos',
        record_id=str(foto_reg.id),
        new_values={'registro_id': reg.id, 'filename': foto_reg.filename, 'tipo': tipo_foto},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    flash('Foto agregada.', 'success')
    return redirect(url_for('mantenimiento.registro_detalle', registro_id=registro_id))


@mantenimiento_bp.route('/registros/<registro_id>/aprobar', methods=['POST'])
@login_required
@permission_required('manage_mantenimiento')
def registro_aprobar(registro_id):
    reg = RegistroMantenimiento.query.get_or_404(registro_id)
    # A-6: el rol de firma se valida contra una lista cerrada y el permiso del
    # usuario real (antes era texto libre del form, sin validar ni deduplicar).
    rol = request.form.get('rol')
    perm = {'jefe_mantenimiento': 'aprobar_jefe_mant',
            'responsable_sanitario': 'aprobar_sanitario'}.get(rol)
    if perm is None:
        flash('Rol de aprobación inválido.', 'danger')
        return redirect(url_for('mantenimiento.registro_detalle', registro_id=registro_id))
    if not current_user.has_permission(perm):
        abort(403)
    if reg.realizado_por_id == current_user.id and not _puede_aprobar_registro_propio(reg, rol, current_user):
        flash('El Responsable Sanitario no puede aprobar su propio registro.', 'warning')
        return redirect(url_for('mantenimiento.registro_detalle', registro_id=registro_id))
    # Deduplicar: una sola aprobación por (registro, rol)
    if AprobacionRegistroMant.query.filter_by(registro_id=reg.id, rol=rol).first():
        flash('Esa aprobación ya está registrada.', 'warning')
        return redirect(url_for('mantenimiento.registro_detalle', registro_id=registro_id))
    ap  = AprobacionRegistroMant(
        registro_id  = reg.id,
        aprobador_id = current_user.id,
        rol          = rol,
        fecha        = _now(),
    )
    db.session.add(ap)
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='UPDATE',
        table_name='mant_registros',
        record_id=str(reg.id),
        new_values={'rol': rol},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    flash('Aprobación registrada.', 'success')
    return redirect(url_for('mantenimiento.registro_detalle', registro_id=registro_id))


@mantenimiento_bp.route('/registros/<registro_id>/eliminar', methods=['POST'])
@login_required
@permission_required('manage_mantenimiento')
def registro_eliminar(registro_id):
    reg = RegistroMantenimiento.query.get_or_404(registro_id)
    if AprobacionRegistroMant.query.filter_by(registro_id=reg.id).first():
        flash('No se puede eliminar un registro de mantenimiento ya aprobado.', 'danger')
        return redirect(url_for('mantenimiento.registro_detalle', registro_id=registro_id))
    plan_id = reg.plan_id
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='DELETE',
        table_name='mant_registros',
        record_id=str(reg.id),
        old_values={'fecha': str(reg.fecha), 'plan_id': plan_id},
        ip_address=request.remote_addr,
    ))
    FotoRegistroMant.query.filter_by(registro_id=reg.id).delete()
    AprobacionRegistroMant.query.filter_by(registro_id=reg.id).delete()
    db.session.delete(reg)
    db.session.commit()
    flash('Registro eliminado.', 'success')
    if plan_id:
        return redirect(url_for('mantenimiento.planes'))
    return redirect(url_for('mantenimiento.registros'))


@mantenimiento_bp.route('/registros/<registro_id>/pdf')
@login_required
@fill_or_manage_mant
def registro_pdf(registro_id):
    reg = RegistroMantenimiento.query.get_or_404(registro_id)
    from weasyprint import HTML
    html_str = render_template('mantenimiento/registro_pdf.html', reg=reg)
    pdf = HTML(string=html_str, base_url=request.host_url).write_pdf()
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='PRINT',
        table_name='mant_registros',
        record_id=str(reg.id),
        new_values={'fecha': str(reg.fecha)},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    from io import BytesIO
    return send_file(BytesIO(pdf),
                     mimetype='application/pdf',
                     as_attachment=True,
                     download_name=f'mantenimiento_{reg.fecha}.pdf')


# ── Bitácora Genérica — REDIRIGIDA a /bitacoras/control/ ─────────────────────

@mantenimiento_bp.route('/bitacora/nueva', methods=['GET', 'POST'])
@login_required
@permission_required('manage_mantenimiento')
def bitacora_generica_nuevo():
    # Shim de compatibilidad: la captura vive en ctrl_bitacoras.generica_nuevo
    # (requiere un plan). Sin plan → historial de genéricas.
    plan_id = request.args.get('plan', type=int) or request.form.get('plan_id', type=int)
    if plan_id:
        return redirect(url_for('ctrl_bitacoras.generica_nuevo', plan=plan_id))
    return redirect(url_for('ctrl_bitacoras.generica_hub'))


@mantenimiento_bp.route('/bitacora/<int:bitacora_id>')
@login_required
@permission_required('manage_mantenimiento')
def bitacora_generica_detalle(bitacora_id):
    return redirect(url_for('ctrl_bitacoras.generica_detalle', bitacora_id=bitacora_id))


# ── Bitácora Cloración — REDIRIGIDA a /bitacoras/control/cloracion/ ───────────

@mantenimiento_bp.route('/cloracion')
@login_required
def cloracion_hub():
    return redirect(url_for('ctrl_bitacoras.cloracion_hub'))


@mantenimiento_bp.route('/cloracion/nuevo', methods=['GET', 'POST'])
@login_required
def cloracion_nuevo():
    return redirect(url_for('ctrl_bitacoras.cloracion_nuevo'))


@mantenimiento_bp.route('/cloracion/<int:cloracion_id>')
@login_required
def cloracion_detalle(cloracion_id):
    return redirect(url_for('ctrl_bitacoras.cloracion_detalle', cloracion_id=cloracion_id))


@mantenimiento_bp.route('/cloracion/<int:cloracion_id>/aprobar', methods=['POST'])
@login_required
def cloracion_aprobar(cloracion_id):
    # Shim: preserva método + body (307) hacia la ruta funcional que sí aprueba (B-29).
    return redirect(url_for('ctrl_bitacoras.cloracion_aprobar', cloracion_id=cloracion_id), code=307)


@mantenimiento_bp.route('/cloracion/<int:cloracion_id>/pdf/<tipo>')
@login_required
def cloracion_pdf(cloracion_id, tipo):
    return redirect(url_for('ctrl_bitacoras.cloracion_pdf', cloracion_id=cloracion_id, tipo=tipo))


@mantenimiento_bp.route('/cloracion/mes/<int:anio>/<int:mes>/pdf/<tipo>')
@login_required
def cloracion_pdf_mes(anio, mes, tipo):
    return redirect(url_for('ctrl_bitacoras.cloracion_pdf_mes', anio=anio, mes=mes, tipo=tipo))


# ── API: planes por área (para el select dinámico en registro_form) ───────────

@mantenimiento_bp.route('/api/planes-por-area')
@login_required
@permission_required('manage_mantenimiento')
def api_planes_por_area():
    area_id = request.args.get('area', type=int)
    planes  = PlanMantenimiento.query.filter_by(area_id=area_id, activo=True).all()
    return jsonify([{'id': p.id, 'nombre': p.nombre} for p in planes])
