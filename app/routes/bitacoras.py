"""
Módulo Bitácoras — registros electrónicos de enfermería (y futuras áreas).
"""
import json
import os
import uuid
from datetime import datetime, timezone, date, timedelta

import bcrypt
from flask import (Blueprint, render_template, redirect, url_for,
                   flash, request, abort, jsonify, current_app)
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename

from app import db, TZ_LOCAL
from app.models.bitacora import (Bitacora, BitacoraItem, BitacoraColumna,
                                  BitacoraRegistro, BitacoraEntrada,
                                  BitacoraAsignacion,
                                  RegistroHabitacion, EntradaHabitacion)
from app.models.user import User, Role
from app.models.audit import AuditLog
from app.utils.decorators import permission_required, role_required

bitacoras_bp = Blueprint('bitacoras', __name__, url_prefix='/bitacoras')

_FOTO_EXTS = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'heic', 'heif'}

_HABITACIONES = [
    'HAB_101', 'HAB_104',
    'HAB_305', 'HAB_306', 'HAB_307', 'HAB_308',
    'HAB_309', 'HAB_310', 'HAB_311', 'HAB_312',
]
_TURNOS = ['T/M', 'T/V', 'T/N']


# ── Utilidades ────────────────────────────────────────────────────────────────

def _calcular_semaforo(fecha_cad):
    """Calcula semáforo verde/amarillo/fiusha según fecha de caducidad."""
    if not fecha_cad:
        return None
    delta = (fecha_cad - date.today()).days
    if delta > 365:
        return 'verde'
    if delta > 180:
        return 'amarillo'
    return 'fiusha'


def _verificar_pin(user, pin):
    if not user.pin_firma:
        return False
    return bcrypt.checkpw(pin.encode('utf-8'), user.pin_firma.encode('utf-8'))


def _bitacoras_del_usuario(user):
    """Devuelve las bitácoras asignadas al usuario, o todas si manage_bitacoras."""
    if user.has_permission('manage_bitacoras'):
        return Bitacora.query.filter_by(is_active=True).order_by(Bitacora.area, Bitacora.nombre).all()
    assigned_ids = [a.bitacora_id for a in
                    BitacoraAsignacion.query.filter_by(user_id=user.id).all()]
    if not assigned_ids:
        return []
    return (Bitacora.query
            .filter(Bitacora.id.in_(assigned_ids), Bitacora.is_active == True)
            .order_by(Bitacora.nombre).all())


def _inicio_periodo(frecuencia: str, hoy: date) -> date:
    """Retorna la fecha de inicio del período actual según la frecuencia."""
    if frecuencia == 'semanal':
        return hoy - timedelta(days=hoy.weekday())   # lunes de la semana actual
    if frecuencia == 'mensual':
        return hoy.replace(day=1)
    return hoy   # diaria


def _esta_al_dia(bitacora_id: int, frecuencia: str) -> bool:
    """True si hay al menos un registro en el período actual de la bitácora.
    Las bitácoras 'evento' nunca se marcan como pendientes."""
    if frecuencia in ('evento', 'por_evento'):
        return True
    hoy    = date.today()
    inicio = _inicio_periodo(frecuencia, hoy)
    return BitacoraRegistro.query.filter(
        BitacoraRegistro.bitacora_id == bitacora_id,
        BitacoraRegistro.fecha >= inicio,
        BitacoraRegistro.fecha <= hoy,
    ).first() is not None


def _es_dia_asignado(asignacion) -> bool:
    """True si hoy corresponde a los días asignados del usuario para esa bitácora."""
    if not asignacion.dias:
        return True   # sin restricción = todos los días
    hoy_num = str(date.today().weekday())   # 0=lun … 6=dom
    return hoy_num in json.loads(asignacion.dias)


# ── Hub ───────────────────────────────────────────────────────────────────────

@bitacoras_bp.route('/')
@login_required
@permission_required('fill_bitacoras')
def hub():
    bitacoras_lista = _bitacoras_del_usuario(current_user)

    hoy = date.today()
    from sqlalchemy import extract
    conteos         = {}
    pendientes_hoy  = set()   # no al día Y es su turno hoy (rojo)
    pendientes_otro = set()   # no al día pero no es su turno (amarillo)
    sin_registro    = set()   # no al día — vista supervisor, sin responsabilidad personal (gris)

    es_supervisor = current_user.has_permission('manage_bitacoras')

    # Asignaciones del usuario actual (solo para usuarios no-supervisor)
    asig_map = {}
    if not es_supervisor:
        for a in BitacoraAsignacion.query.filter_by(user_id=current_user.id).all():
            asig_map[a.bitacora_id] = a

    for b in bitacoras_lista:
        if b.tipo == 'habitaciones':
            conteos[b.id] = (RegistroHabitacion.query
                .filter_by(bitacora_id=b.id)
                .filter(extract('year',  RegistroHabitacion.fecha) == hoy.year,
                        extract('month', RegistroHabitacion.fecha) == hoy.month)
                .count())
            al_dia = RegistroHabitacion.query.filter(
                RegistroHabitacion.bitacora_id == b.id,
                RegistroHabitacion.fecha == hoy,
            ).first() is not None
        else:
            conteos[b.id] = (BitacoraRegistro.query
                .filter_by(bitacora_id=b.id)
                .filter(extract('year',  BitacoraRegistro.fecha) == hoy.year,
                        extract('month', BitacoraRegistro.fecha) == hoy.month)
                .count())
            al_dia = _esta_al_dia(b.id, b.frecuencia)
        if not al_dia:
            if es_supervisor:
                sin_registro.add(b.id)   # gris informativo, sin alerta personal
            else:
                asig = asig_map.get(b.id)
                if asig is None or _es_dia_asignado(asig):
                    pendientes_hoy.add(b.id)
                else:
                    pendientes_otro.add(b.id)

    # Últimos 6 meses para dropdown de reporte
    meses_reporte = []
    mes_es = ['','Ene','Feb','Mar','Abr','May','Jun','Jul','Ago','Sep','Oct','Nov','Dic']
    m, a = hoy.month - 1, hoy.year
    if m == 0:
        m, a = 12, a - 1
    for _ in range(6):
        meses_reporte.append((a, m, mes_es[m]))
        m -= 1
        if m == 0:
            m, a = 12, a - 1

    return render_template('bitacoras/hub.html',
                           bitacoras=bitacoras_lista, conteos=conteos,
                           pendientes_hoy=pendientes_hoy,
                           pendientes_otro=pendientes_otro,
                           sin_registro=sin_registro,
                           es_supervisor=es_supervisor,
                           meses_reporte=meses_reporte)


# ── Historial de registros ────────────────────────────────────────────────────

@bitacoras_bp.route('/<int:bitacora_id>')
@login_required
@permission_required('fill_bitacoras')
def detalle(bitacora_id):
    bitacora = Bitacora.query.get_or_404(bitacora_id)
    _check_acceso(bitacora)

    if bitacora.tipo == 'habitaciones':
        return redirect(url_for('bitacoras.detalle_hab', bitacora_id=bitacora_id))

    registros = (BitacoraRegistro.query
                 .filter_by(bitacora_id=bitacora_id)
                 .order_by(BitacoraRegistro.fecha.desc(),
                           BitacoraRegistro.created_at.desc())
                 .all())

    hoy = date.today()
    mes_es = ['','Ene','Feb','Mar','Abr','May','Jun','Jul','Ago','Sep','Oct','Nov','Dic']
    meses_reporte = []
    m, a = hoy.month - 1, hoy.year
    if m == 0:
        m, a = 12, a - 1
    for _ in range(6):
        meses_reporte.append((a, m, mes_es[m]))
        m -= 1
        if m == 0:
            m, a = 12, a - 1

    rol_jefe = Role.query.filter_by(name='jefe_enfermeria').first()
    usuarios_enf = (User.query.filter_by(role_id=rol_jefe.id, is_active=True)
                    .order_by(User.nombre_completo).all()) if rol_jefe else []

    return render_template('bitacoras/detalle.html',
                           bitacora=bitacora, registros=registros,
                           meses_reporte=meses_reporte,
                           usuarios_enf=usuarios_enf)


# ── Nuevo registro ────────────────────────────────────────────────────────────

@bitacoras_bp.route('/<int:bitacora_id>/nuevo', methods=['GET', 'POST'])
@login_required
@permission_required('fill_bitacoras')
def nuevo_registro(bitacora_id):
    bitacora = Bitacora.query.get_or_404(bitacora_id)
    _check_acceso(bitacora)

    if not current_user.pin_firma:
        flash('Necesitas configurar tu PIN de firma antes de llenar bitácoras. '
              'Ve a tu perfil para configurarlo.', 'warning')
        return redirect(url_for('firma.setup_pin',
                                next=url_for('bitacoras.nuevo_registro', bitacora_id=bitacora_id)))

    if request.method == 'POST':
        return _guardar_registro(bitacora)

    # GET: preparar contexto según tipo
    hoy = datetime.now(TZ_LOCAL).strftime('%d/%m/%Y')
    if bitacora.tipo == 'habitaciones':
        items_por_grupo = {}
        for item in bitacora.items.filter_by(es_separador=False).order_by('orden').all():
            items_por_grupo.setdefault(item.grupo, []).append(item)
        return render_template('bitacoras/form_habitaciones.html',
                               bitacora=bitacora, hoy=hoy,
                               habitaciones=_HABITACIONES, turnos=_TURNOS,
                               items_por_grupo=items_por_grupo)
    if bitacora.tipo == 'checklist':
        items = bitacora.items.filter_by(es_separador=False).all()
        items_all = bitacora.items.all()
        return render_template('bitacoras/form_checklist.html',
                               bitacora=bitacora, items=items,
                               items_all=items_all, hoy=hoy)
    elif bitacora.tipo == 'log':
        columnas    = bitacora.columnas.all()
        tiene_fotos = any(c.tipo_campo == 'foto' for c in columnas)
        return render_template('bitacoras/form_log.html',
                               bitacora=bitacora, columnas=columnas,
                               hoy=hoy, tiene_fotos=tiene_fotos)
    else:  # caducidades
        items_all = bitacora.items.all()
        return render_template('bitacoras/form_caducidades.html',
                               bitacora=bitacora, items_all=items_all, hoy=hoy)


def _guardar_registro(bitacora):
    if bitacora.tipo == 'habitaciones':
        return _guardar_habitaciones(bitacora)

    pin = request.form.get('pin', '').strip()
    if not _verificar_pin(current_user, pin):
        flash('PIN incorrecto.', 'danger')
        return redirect(url_for('bitacoras.nuevo_registro', bitacora_id=bitacora.id))

    fecha_str = request.form.get('fecha', '').strip()
    try:
        from datetime import datetime as _dt
        fecha = _dt.strptime(fecha_str, '%d/%m/%Y').date()
    except ValueError:
        flash('Fecha inválida.', 'danger')
        return redirect(url_for('bitacoras.nuevo_registro', bitacora_id=bitacora.id))

    firma_hash = bcrypt.hashpw(pin.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    try:
        _dur = int(request.form.get('duracion_segundos', 0))
        duracion = _dur if 1 <= _dur <= 7200 else None  # sanity: 1s–2h
    except (ValueError, TypeError):
        duracion = None

    registro = BitacoraRegistro(
        bitacora_id=bitacora.id,
        fecha=fecha,
        user_id=current_user.id,
        firma_hash=firma_hash,
        firmado_at=now,
        observaciones=request.form.get('observaciones', '').strip() or None,
        duracion_segundos=duracion,
        created_at=now,
    )
    db.session.add(registro)
    db.session.flush()

    if bitacora.tipo == 'checklist':
        _guardar_entradas_checklist(registro, bitacora)
    elif bitacora.tipo == 'log':
        _guardar_entradas_log(registro, bitacora)
    else:
        _guardar_entradas_caducidades(registro, bitacora)

    db.session.add(AuditLog(
        user_id=current_user.id,
        action='CREATE',
        table_name='bitacora_registros',
        record_id=registro.id,
        new_values={'bitacora': bitacora.clave, 'fecha': str(fecha)},
        ip_address=request.remote_addr,
    ))
    db.session.commit()

    flash(f'Registro del {fecha_str} guardado y firmado.', 'success')
    return redirect(url_for('bitacoras.detalle', bitacora_id=bitacora.id))


def _guardar_entradas_checklist(registro, bitacora):
    for item in bitacora.items.filter_by(es_separador=False).all():
        valor = request.form.get(f'item_{item.id}', '').strip()
        db.session.add(BitacoraEntrada(
            registro_id=registro.id,
            item_id=item.id,
            valor=valor if valor else None,
        ))


def _guardar_entradas_log(registro, bitacora):
    upload_dir = os.path.join(current_app.static_folder, 'uploads', 'bitacoras')
    for col in bitacora.columnas.all():
        if col.tipo_campo == 'foto':
            archivo = request.files.get(f'col_{col.id}')
            valor = None
            if archivo and archivo.filename:
                ext = archivo.filename.rsplit('.', 1)[-1].lower()
                if ext in _FOTO_EXTS:
                    from app.routes.expediente import _normalizar_imagen
                    data, _ = _normalizar_imagen(archivo, archivo.filename,
                                                 max_px=900, quality=80)
                    nombre = f'{uuid.uuid4().hex}.jpg'
                    os.makedirs(upload_dir, exist_ok=True)
                    with open(os.path.join(upload_dir, nombre), 'wb') as fout:
                        fout.write(data)
                    valor = f'uploads/bitacoras/{nombre}'
        else:
            valor = request.form.get(f'col_{col.id}', '').strip() or None
        db.session.add(BitacoraEntrada(
            registro_id=registro.id,
            columna_id=col.id,
            valor=valor,
        ))


def _guardar_entradas_caducidades(registro, bitacora):
    for item in bitacora.items.filter_by(es_separador=False).all():
        cant     = request.form.get(f'cant_{item.id}', '').strip()
        fecha_cad_str = request.form.get(f'fecha_cad_{item.id}', '').strip()
        lote     = request.form.get(f'lote_{item.id}', '').strip()

        fecha_cad = None
        if fecha_cad_str:
            try:
                from datetime import datetime as _dt
                fecha_cad = _dt.strptime(fecha_cad_str, '%d/%m/%Y').date()
            except ValueError:
                pass

        semaforo = _calcular_semaforo(fecha_cad)
        valor_json = json.dumps({
            'cant': cant,
            'fecha_cad': fecha_cad_str,
            'lote': lote,
        })
        db.session.add(BitacoraEntrada(
            registro_id=registro.id,
            item_id=item.id,
            valor=valor_json,
            semaforo=semaforo,
        ))


def _guardar_habitaciones(bitacora):
    pin = request.form.get('pin', '').strip()
    if not _verificar_pin(current_user, pin):
        flash('PIN incorrecto.', 'danger')
        return redirect(url_for('bitacoras.nuevo_registro', bitacora_id=bitacora.id))

    fecha_str = request.form.get('fecha', '').strip()
    try:
        from datetime import datetime as _dt
        fecha = _dt.strptime(fecha_str, '%d/%m/%Y').date()
    except ValueError:
        flash('Fecha inválida.', 'danger')
        return redirect(url_for('bitacoras.nuevo_registro', bitacora_id=bitacora.id))

    habitacion = request.form.get('habitacion', '').strip()
    turno      = request.form.get('turno', '').strip()

    if habitacion not in _HABITACIONES or turno not in _TURNOS:
        flash('Habitación o turno inválido.', 'danger')
        return redirect(url_for('bitacoras.nuevo_registro', bitacora_id=bitacora.id))

    existing = RegistroHabitacion.query.filter_by(
        bitacora_id=bitacora.id, fecha=fecha,
        habitacion=habitacion, turno=turno
    ).first()
    if existing:
        flash(f'Ya existe un registro para {habitacion} — {turno} en esa fecha.', 'warning')
        return redirect(url_for('bitacoras.nuevo_registro', bitacora_id=bitacora.id))

    firma_hash = bcrypt.hashpw(pin.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    try:
        _dur = int(request.form.get('duracion_segundos', 0))
        duracion_hab = _dur if 1 <= _dur <= 7200 else None
    except (ValueError, TypeError):
        duracion_hab = None

    reg = RegistroHabitacion(
        bitacora_id=bitacora.id,
        fecha=fecha,
        habitacion=habitacion,
        turno=turno,
        user_id=current_user.id,
        firma_hash=firma_hash,
        firmado_at=now,
        nombre_responsable=request.form.get('nombre_responsable', '').strip() or None,
        supervisa=request.form.get('supervisa', '').strip() or None,
        otros_observacion=request.form.get('otros_observacion', '').strip() or None,
        duracion_segundos=duracion_hab,
        created_at=now,
    )
    db.session.add(reg)
    db.session.flush()

    for item in bitacora.items.filter_by(es_separador=False).all():
        valor = request.form.get(f'item_{item.id}', '').strip()
        db.session.add(EntradaHabitacion(
            registro_id=reg.id,
            item_id=item.id,
            valor=valor if valor else None,
        ))

    db.session.add(AuditLog(
        user_id=current_user.id,
        action='CREATE',
        table_name='bitacora_hab_registros',
        record_id=reg.id,
        new_values={'bitacora': bitacora.clave, 'fecha': str(fecha),
                    'hab': habitacion, 'turno': turno},
        ip_address=request.remote_addr,
    ))
    db.session.commit()

    flash(f'Registro de {habitacion} — {turno} del {fecha_str} guardado.', 'success')
    return redirect(url_for('bitacoras.detalle_hab', bitacora_id=bitacora.id))


# ── Ver registro ──────────────────────────────────────────────────────────────

@bitacoras_bp.route('/registros/<reg_id>')
@login_required
@permission_required('fill_bitacoras')
def ver_registro(reg_id):
    registro = BitacoraRegistro.query.get_or_404(reg_id)
    bitacora = registro.bitacora
    _check_acceso(bitacora)

    # Mapear entradas por item_id o columna_id
    entradas_map = {}
    for e in registro.entradas:
        if e.item_id:
            entradas_map[f'item_{e.item_id}'] = e
        elif e.columna_id:
            entradas_map[f'col_{e.columna_id}'] = e

    items_all  = bitacora.items.all()   if bitacora.tipo != 'log' else []
    columnas   = bitacora.columnas.all() if bitacora.tipo == 'log' else []

    puede_supervisar = (registro.firmado_at is not None
                        and registro.supervisor_firmado_at is None
                        and current_user.has_permission('manage_bitacoras')
                        and current_user.id != registro.user_id)

    back = request.args.get('back', '')
    back_qs = request.args.get('qs', '')

    return render_template('bitacoras/registro_ver.html',
                           bitacora=bitacora, registro=registro,
                           entradas_map=entradas_map,
                           items_all=items_all, columnas=columnas,
                           puede_supervisar=puede_supervisar,
                           back=back, back_qs=back_qs)


# ── Firma supervisor ──────────────────────────────────────────────────────────

@bitacoras_bp.route('/registros/<reg_id>/supervisar', methods=['POST'])
@login_required
@permission_required('manage_bitacoras')
def supervisar_registro(reg_id):
    registro = BitacoraRegistro.query.get_or_404(reg_id)
    if registro.supervisor_firmado_at:
        flash('Este registro ya tiene firma de supervisión.', 'warning')
        return _redir_supervision_o_ver(reg_id)
    if current_user.id == registro.user_id:
        flash('No puedes supervisar un registro que tú mismo creaste.', 'danger')
        return _redir_supervision_o_ver(reg_id)

    pin = request.form.get('pin', '').strip()
    if not _verificar_pin(current_user, pin):
        flash('PIN incorrecto.', 'danger')
        return _redir_supervision_o_ver(reg_id)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    registro.supervisor_id         = current_user.id
    registro.supervisor_firma_hash = bcrypt.hashpw(pin.encode(), bcrypt.gensalt()).decode()
    registro.supervisor_firmado_at = now

    db.session.add(AuditLog(
        user_id=current_user.id,
        action='UPDATE',
        table_name='bitacora_registros',
        record_id=registro.id,
        new_values={'accion': 'supervision', 'supervisor': current_user.username},
        ip_address=request.remote_addr,
    ))
    db.session.commit()

    flash('Supervisión registrada correctamente.', 'success')
    return _redir_supervision_o_ver(reg_id)


def _redir_supervision_o_ver(reg_id):
    """Redirige de vuelta a la página de supervisión si viene de ahí, si no al detalle del registro."""
    if request.form.get('from_supervision'):
        qs = request.form.get('qs', '')
        return redirect(url_for('bitacoras.supervision') + ('?' + qs if qs else ''))
    return redirect(url_for('bitacoras.ver_registro', reg_id=reg_id))


@bitacoras_bp.route('/registros-hab/<reg_id>/supervisar', methods=['POST'])
@login_required
@permission_required('manage_bitacoras')
def supervisar_hab_registro(reg_id):
    registro = RegistroHabitacion.query.get_or_404(reg_id)
    if registro.supervisor_firmado_at:
        flash('Este registro ya tiene supervisión.', 'warning')
        return redirect(url_for('bitacoras.supervision'))
    if current_user.id == registro.user_id:
        flash('No puedes supervisar un registro que tú mismo creaste.', 'danger')
        return redirect(url_for('bitacoras.supervision'))

    pin = request.form.get('pin', '').strip()
    if not _verificar_pin(current_user, pin):
        flash('PIN incorrecto.', 'danger')
        qs = request.form.get('qs', '')
        return redirect(url_for('bitacoras.supervision') + ('?' + qs if qs else ''))

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    registro.supervisor_id         = current_user.id
    registro.supervisor_firmado_at = now

    db.session.add(AuditLog(
        user_id=current_user.id,
        action='UPDATE',
        table_name='bitacora_hab_registros',
        record_id=registro.id,
        new_values={'accion': 'supervision', 'supervisor': current_user.username},
        ip_address=request.remote_addr,
    ))
    db.session.commit()

    flash('Supervisión registrada correctamente.', 'success')
    qs = request.form.get('qs', '')
    return redirect(url_for('bitacoras.supervision') + ('?' + qs if qs else ''))


@bitacoras_bp.route('/supervision')
@login_required
@permission_required('manage_bitacoras')
def supervision():
    from sqlalchemy.orm import joinedload

    f_area       = request.args.get('area', '').strip()
    f_bitacora   = request.args.get('bitacora_id', '', type=int) or None
    f_desde      = request.args.get('fecha_desde', '').strip()
    f_hasta      = request.args.get('fecha_hasta', '').strip()
    f_estado     = request.args.get('estado', '')      # '' | 'pendiente' | 'supervisado'
    f_user_id    = request.args.get('user_id', '').strip()
    page         = request.args.get('page', 1, type=int)
    per_page     = 30

    fecha_desde = date.fromisoformat(f_desde) if f_desde else None
    fecha_hasta = date.fromisoformat(f_hasta) if f_hasta else None

    # ── BitacoraRegistro ──────────────────────────────────────────────────────
    qr = (BitacoraRegistro.query
          .join(Bitacora)
          .options(joinedload(BitacoraRegistro.user),
                   joinedload(BitacoraRegistro.supervisor)))
    if f_area:
        qr = qr.filter(Bitacora.area == f_area)
    if f_bitacora:
        qr = qr.filter(BitacoraRegistro.bitacora_id == f_bitacora)
    if fecha_desde:
        qr = qr.filter(BitacoraRegistro.fecha >= fecha_desde)
    if fecha_hasta:
        qr = qr.filter(BitacoraRegistro.fecha <= fecha_hasta)
    if f_user_id:
        qr = qr.filter(BitacoraRegistro.user_id == f_user_id)
    if f_estado == 'pendiente':
        qr = qr.filter(BitacoraRegistro.supervisor_firmado_at == None)
    elif f_estado == 'supervisado':
        qr = qr.filter(BitacoraRegistro.supervisor_firmado_at != None)

    registros = qr.order_by(BitacoraRegistro.fecha.desc(),
                             BitacoraRegistro.created_at.desc()).all()

    # ── RegistroHabitacion ────────────────────────────────────────────────────
    qh = (RegistroHabitacion.query
          .join(Bitacora)
          .options(joinedload(RegistroHabitacion.user),
                   joinedload(RegistroHabitacion.supervisor)))
    if f_area:
        qh = qh.filter(Bitacora.area == f_area)
    if f_bitacora:
        qh = qh.filter(RegistroHabitacion.bitacora_id == f_bitacora)
    if fecha_desde:
        qh = qh.filter(RegistroHabitacion.fecha >= fecha_desde)
    if fecha_hasta:
        qh = qh.filter(RegistroHabitacion.fecha <= fecha_hasta)
    if f_user_id:
        qh = qh.filter(RegistroHabitacion.user_id == f_user_id)
    if f_estado == 'pendiente':
        qh = qh.filter(RegistroHabitacion.supervisor_firmado_at == None)
    elif f_estado == 'supervisado':
        qh = qh.filter(RegistroHabitacion.supervisor_firmado_at != None)

    registros_hab = qh.order_by(RegistroHabitacion.fecha.desc(),
                                 RegistroHabitacion.created_at.desc()).all()

    # ── Combinar y paginar ────────────────────────────────────────────────────
    todos = []
    for r in registros:
        todos.append({
            'tipo': 'reg', 'fecha': r.fecha, 'created_at': r.created_at,
            'obj': r, 'bitacora': r.bitacora,
            'firmado_at': r.firmado_at, 'firmado_por': r.user,
            'supervisado_at': r.supervisor_firmado_at, 'supervisado_por': r.supervisor,
            'puede_supervisar': (r.firmado_at is not None
                                 and r.supervisor_firmado_at is None
                                 and current_user.id != r.user_id),
        })
    for r in registros_hab:
        todos.append({
            'tipo': 'hab', 'fecha': r.fecha, 'created_at': r.created_at,
            'obj': r, 'bitacora': r.bitacora,
            'firmado_at': r.firmado_at, 'firmado_por': r.user,
            'supervisado_at': r.supervisor_firmado_at, 'supervisado_por': r.supervisor,
            'puede_supervisar': (r.firmado_at is not None
                                 and r.supervisor_firmado_at is None
                                 and current_user.id != r.user_id),
        })

    todos.sort(key=lambda x: (x['fecha'], x['created_at'] or datetime.min), reverse=True)

    total      = len(todos)
    offset     = (page - 1) * per_page
    items      = todos[offset:offset + per_page]
    total_pags = (total + per_page - 1) // per_page

    # Para filtros
    todas_bits = (Bitacora.query.filter_by(is_active=True)
                  .order_by(Bitacora.area, Bitacora.nombre).all())
    areas      = sorted({b.area for b in todas_bits})
    usuarios   = (User.query.filter_by(is_active=True)
                  .order_by(User.nombre_completo).all())

    pendientes_total = sum(1 for i in todos if i['supervisado_at'] is None and i['firmado_at'] is not None)

    return render_template('bitacoras/supervision.html',
                           items=items, page=page, total=total,
                           total_pags=total_pags, per_page=per_page,
                           todas_bits=todas_bits, areas=areas, usuarios=usuarios,
                           pendientes_total=pendientes_total,
                           f_area=f_area, f_bitacora=f_bitacora,
                           f_desde=f_desde, f_hasta=f_hasta,
                           f_estado=f_estado, f_user_id=f_user_id)


# ── Habitaciones — detalle y vista ───────────────────────────────────────────

@bitacoras_bp.route('/<int:bitacora_id>/habitaciones')
@login_required
@permission_required('fill_bitacoras')
def detalle_hab(bitacora_id):
    bitacora = Bitacora.query.get_or_404(bitacora_id)
    _check_acceso(bitacora)

    registros = (RegistroHabitacion.query
                 .filter_by(bitacora_id=bitacora_id)
                 .order_by(RegistroHabitacion.fecha.desc(),
                           RegistroHabitacion.habitacion,
                           RegistroHabitacion.turno)
                 .all())

    hoy = date.today()
    mes_es = ['','Ene','Feb','Mar','Abr','May','Jun','Jul','Ago','Sep','Oct','Nov','Dic']
    meses_reporte = []
    m, a = hoy.month - 1, hoy.year
    if m == 0:
        m, a = 12, a - 1
    for _ in range(6):
        meses_reporte.append((a, m, mes_es[m]))
        m -= 1
        if m == 0:
            m, a = 12, a - 1

    rol_jefe = Role.query.filter_by(name='jefe_enfermeria').first()
    usuarios_enf = (User.query.filter_by(role_id=rol_jefe.id, is_active=True)
                    .order_by(User.nombre_completo).all()) if rol_jefe else []

    return render_template('bitacoras/detalle_hab.html',
                           bitacora=bitacora, registros=registros,
                           meses_reporte=meses_reporte,
                           usuarios_enf=usuarios_enf)


@bitacoras_bp.route('/hab/<reg_id>')
@login_required
@permission_required('fill_bitacoras')
def ver_hab_registro(reg_id):
    registro = RegistroHabitacion.query.get_or_404(reg_id)
    bitacora = registro.bitacora
    _check_acceso(bitacora)

    items_por_grupo = {}
    entradas_map = {e.item_id: e.valor for e in registro.entradas}
    for e in registro.entradas:
        items_por_grupo.setdefault(e.item.grupo, []).append(e)

    puede_supervisar = (registro.firmado_at is not None
                        and registro.supervisor_firmado_at is None
                        and current_user.has_permission('manage_bitacoras')
                        and current_user.id != registro.user_id)

    back = request.args.get('back', '')
    back_qs = request.args.get('qs', '')

    return render_template('bitacoras/ver_hab_registro.html',
                           bitacora=bitacora, registro=registro,
                           items_por_grupo=items_por_grupo,
                           entradas_map=entradas_map,
                           puede_supervisar=puede_supervisar,
                           back=back, back_qs=back_qs)


# ── Panel de control (bitácoras atrasadas) ───────────────────────────────────

@bitacoras_bp.route('/panel')
@login_required
@permission_required('manage_bitacoras')
def panel():
    hoy = date.today()

    # Agrupar asignaciones por usuario con lógica de frecuencia y días
    asignaciones = BitacoraAsignacion.query.all()
    usuarios_map = {}
    for a in asignaciones:
        uid = a.user_id
        if uid not in usuarios_map:
            usuarios_map[uid] = {'user': a.user, 'asigs': []}
        al_dia    = _esta_al_dia(a.bitacora_id, a.bitacora.frecuencia)
        turno_hoy = _es_dia_asignado(a)
        ultimo = (BitacoraRegistro.query
                  .filter_by(bitacora_id=a.bitacora_id)
                  .order_by(BitacoraRegistro.fecha.desc())
                  .first())
        # estado: 'ok' | 'pendiente_hoy' | 'pendiente_otro'
        if al_dia:
            estado = 'ok'
        elif turno_hoy:
            estado = 'pendiente_hoy'
        else:
            estado = 'pendiente_otro'

        usuarios_map[uid]['asigs'].append({
            'bitacora': a.bitacora,
            'al_dia':   al_dia,
            'turno_hoy': turno_hoy,
            'estado':   estado,
            'ultimo':   ultimo,
        })

    # Ordenar: primero los usuarios con pendientes urgentes (pendiente_hoy)
    def _orden(fila):
        tiene_urgente = any(i['estado'] == 'pendiente_hoy' for i in fila['asigs'])
        tiene_otro    = any(i['estado'] == 'pendiente_otro' for i in fila['asigs'])
        return (0 if tiene_urgente else (1 if tiene_otro else 2),
                fila['user'].nombre_completo)

    filas = sorted(usuarios_map.values(), key=_orden)

    return render_template('bitacoras/panel.html', filas=filas, hoy=hoy)


# ── Panel de administración ───────────────────────────────────────────────────

@bitacoras_bp.route('/admin')
@login_required
@permission_required('manage_bitacoras')
def admin():
    bitacoras = Bitacora.query.filter_by(is_active=True).order_by(Bitacora.area, Bitacora.nombre).all()
    usuarios  = User.query.filter_by(is_active=True).order_by(User.nombre_completo).all()

    # Índice: bitacora_id → set(user_ids)
    asignaciones = {}
    # Índice: (bitacora_id, user_id) → list[str] de días (o None)
    dias_asig = {}
    for a in BitacoraAsignacion.query.all():
        asignaciones.setdefault(a.bitacora_id, set()).add(a.user_id)
        dias_asig[(a.bitacora_id, a.user_id)] = json.loads(a.dias) if a.dias else []

    return render_template('bitacoras/admin.html',
                           bitacoras=bitacoras, usuarios=usuarios,
                           asignaciones=asignaciones, dias_asig=dias_asig)


@bitacoras_bp.route('/admin/<int:bitacora_id>/toggle-user/<user_id>', methods=['POST'])
@login_required
@permission_required('manage_bitacoras')
def toggle_asignacion(bitacora_id, user_id):
    bitacora = Bitacora.query.get_or_404(bitacora_id)
    user     = User.query.get_or_404(user_id)

    existing = BitacoraAsignacion.query.filter_by(
        bitacora_id=bitacora_id, user_id=user_id).first()

    if existing:
        db.session.delete(existing)
        assigned = False
    else:
        db.session.add(BitacoraAsignacion(
            bitacora_id=bitacora_id,
            user_id=user_id,
            created_by=current_user.id,
        ))
        assigned = True

    db.session.add(AuditLog(
        user_id=current_user.id,
        action='UPDATE',
        table_name='bitacora_asignaciones',
        record_id=str(bitacora_id),
        new_values={'accion': 'asignar' if assigned else 'desasignar',
                    'usuario': user.username, 'bitacora': bitacora.clave},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    return jsonify({'assigned': assigned,
                    'user_name': user.nombre_completo,
                    'bitacora_nombre': bitacora.nombre})


@bitacoras_bp.route('/admin/<int:bitacora_id>/frecuencia', methods=['POST'])
@login_required
@permission_required('manage_bitacoras')
def set_frecuencia(bitacora_id):
    bitacora = Bitacora.query.get_or_404(bitacora_id)
    data = request.get_json(silent=True) or {}
    freq = data.get('frecuencia', '').strip()
    if freq not in ('diaria', 'semanal', 'mensual', 'evento'):
        return jsonify({'error': 'Frecuencia inválida'}), 400
    bitacora.frecuencia = freq
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='UPDATE',
        table_name='bitacoras',
        record_id=str(bitacora.id),
        new_values={'campo': 'frecuencia', 'frecuencia': freq,
                    'bitacora': bitacora.clave},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    return jsonify({'frecuencia': freq})


@bitacoras_bp.route('/admin/<int:bitacora_id>/asignacion/<user_id>/dias', methods=['POST'])
@login_required
@permission_required('manage_bitacoras')
def set_dias_asignacion(bitacora_id, user_id):
    asig = BitacoraAsignacion.query.filter_by(
        bitacora_id=bitacora_id, user_id=user_id).first_or_404()
    data = request.get_json(silent=True) or {}
    dias = data.get('dias', [])   # lista de strings "0"–"6"
    dias = [str(d) for d in dias if str(d) in ('0','1','2','3','4','5','6')]
    asig.dias = json.dumps(dias) if dias else None
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='UPDATE',
        table_name='bitacora_asignaciones',
        record_id=str(bitacora_id),
        new_values={'campo': 'dias', 'usuario_id': str(user_id), 'dias': dias},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    return jsonify({'dias': dias})


# ── Helpers ───────────────────────────────────────────────────────────────────

def _check_acceso(bitacora):
    """Si no tiene manage_bitacoras, verifica que la bitácora esté asignada al usuario."""
    if current_user.has_permission('manage_bitacoras'):
        return
    assigned_ids = [a.bitacora_id for a in
                    BitacoraAsignacion.query.filter_by(user_id=current_user.id).all()]
    if bitacora.id not in assigned_ids:
        abort(403)

# ── Reporte mensual PDF ───────────────────────────────────────────────────────

@bitacoras_bp.route('/estadisticas')
@login_required
@role_required('admin', 'jefe_enfermeria')
def estadisticas():
    from sqlalchemy import func
    from calendar import monthrange
    import json as _json

    hoy = date.today()
    anio = int(request.args.get('anio', hoy.year))
    mes  = int(request.args.get('mes',  hoy.month))

    primer_dia = date(anio, mes, 1)
    ultimo_dia = date(anio, mes, monthrange(anio, mes)[1])
    dias_mes   = (ultimo_dia - primer_dia).days + 1

    # Cuántos días del período ya pasaron (para no penalizar el mes en curso)
    corte = min(ultimo_dia, hoy)

    meses_es = ['','Enero','Febrero','Marzo','Abril','Mayo','Junio',
                'Julio','Agosto','Septiembre','Octubre','Noviembre','Diciembre']

    # ── Stats por bitácora ───────────────────────────────────────────────────
    stats_bit = (db.session.query(
        Bitacora.id,
        Bitacora.nombre,
        Bitacora.clave,
        Bitacora.tipo,
        func.count(BitacoraRegistro.id).label('total'),
        func.avg(BitacoraRegistro.duracion_segundos).label('avg_seg'),
        func.min(BitacoraRegistro.duracion_segundos).label('min_seg'),
        func.max(BitacoraRegistro.duracion_segundos).label('max_seg'),
    )
    .outerjoin(BitacoraRegistro, (BitacoraRegistro.bitacora_id == Bitacora.id) &
               (BitacoraRegistro.fecha >= primer_dia) &
               (BitacoraRegistro.fecha <= ultimo_dia))
    .filter(Bitacora.is_active == True)
    .group_by(Bitacora.id)
    .order_by(Bitacora.nombre)
    .all())

    # ── Stats por usuario × bitácora ─────────────────────────────────────────
    stats_user = (db.session.query(
        User.nombre_completo.label('usuario'),
        Bitacora.nombre.label('bitacora'),
        Bitacora.clave,
        func.count(BitacoraRegistro.id).label('total'),
        func.avg(BitacoraRegistro.duracion_segundos).label('avg_seg'),
        func.min(BitacoraRegistro.duracion_segundos).label('min_seg'),
        func.max(BitacoraRegistro.duracion_segundos).label('max_seg'),
    )
    .join(BitacoraRegistro, BitacoraRegistro.user_id == User.id)
    .join(Bitacora, Bitacora.id == BitacoraRegistro.bitacora_id)
    .filter(BitacoraRegistro.fecha >= primer_dia,
            BitacoraRegistro.fecha <= ultimo_dia)
    .group_by(User.id, Bitacora.id)
    .order_by(User.nombre_completo, Bitacora.nombre)
    .all())

    # ── Cumplimiento por empleado ─────────────────────────────────────────────
    # Para cada asignación activa calcula: esperados en el período vs reales
    def _esperados(bitacora, dias_json):
        """Cuántas veces debería registrarse la bitácora entre primer_dia y corte."""
        if bitacora.frecuencia == 'mensual':
            return 1
        if bitacora.frecuencia == 'semanal':
            dias_transcurridos = (corte - primer_dia).days + 1
            return max(1, round(dias_transcurridos / 7))
        # diaria: contar días del período (hasta corte) que caigan en los días permitidos
        dias_permitidos = None
        if dias_json:
            try:
                dias_permitidos = {int(d) for d in _json.loads(dias_json)}
            except Exception:
                pass
        from datetime import timedelta as _td
        count = 0
        d = primer_dia
        while d <= corte:
            if dias_permitidos is None or d.weekday() in dias_permitidos:
                count += 1
            d += _td(days=1)
        return count

    # Reales: {(user_id, bitacora_id): count}
    reales_rows = (db.session.query(
        BitacoraRegistro.user_id,
        BitacoraRegistro.bitacora_id,
        func.count(BitacoraRegistro.id).label('n'),
    )
    .filter(BitacoraRegistro.fecha >= primer_dia,
            BitacoraRegistro.fecha <= corte)
    .group_by(BitacoraRegistro.user_id, BitacoraRegistro.bitacora_id)
    .all())
    reales = {(r.user_id, r.bitacora_id): r.n for r in reales_rows}

    asignaciones = (BitacoraAsignacion.query
                    .join(Bitacora, Bitacora.id == BitacoraAsignacion.bitacora_id)
                    .filter(Bitacora.is_active == True)
                    .order_by(BitacoraAsignacion.user_id, Bitacora.nombre)
                    .all())

    cumplimiento = []
    for asig in asignaciones:
        if not asig.user or not asig.bitacora:
            continue
        esp = _esperados(asig.bitacora, asig.dias)
        real = reales.get((asig.user_id, asig.bitacora_id), 0)
        pct  = min(100, round(real / esp * 100)) if esp > 0 else None
        cumplimiento.append({
            'usuario':  asig.user.nombre_completo,
            'bitacora': asig.bitacora.nombre,
            'clave':    asig.bitacora.clave,
            'esperados': esp,
            'reales':    real,
            'pct':       pct,
        })

    # Resumen por empleado: promedio de % sobre todas sus bitácoras
    from collections import defaultdict
    emp_totals = defaultdict(lambda: {'sum_pct': 0, 'n': 0, 'reales': 0, 'esperados': 0})
    for r in cumplimiento:
        if r['pct'] is not None:
            emp_totals[r['usuario']]['sum_pct']   += r['pct']
            emp_totals[r['usuario']]['n']          += 1
        emp_totals[r['usuario']]['reales']     += r['reales']
        emp_totals[r['usuario']]['esperados']  += r['esperados']
    resumen_empleados = sorted([
        {
            'usuario':   u,
            'pct_avg':   round(v['sum_pct'] / v['n']) if v['n'] else None,
            'reales':    v['reales'],
            'esperados': v['esperados'],
        }
        for u, v in emp_totals.items()
    ], key=lambda x: (x['pct_avg'] or 0))  # ascendente: peor primero

    # ── Meses disponibles para el selector ───────────────────────────────────
    meses_disponibles = []
    a, m = hoy.year, hoy.month
    for _ in range(12):
        meses_disponibles.append((a, m, meses_es[m]))
        m -= 1
        if m == 0:
            m, a = 12, a - 1

    return render_template(
        'bitacoras/estadisticas.html',
        stats_bit=stats_bit,
        stats_user=stats_user,
        cumplimiento=cumplimiento,
        resumen_empleados=resumen_empleados,
        anio=anio, mes=mes,
        mes_nombre=meses_es[mes],
        meses_disponibles=meses_disponibles,
        corte=corte,
    )


@bitacoras_bp.route('/reporte-mensual')
@login_required
@permission_required('manage_bitacoras')
def reporte_mensual():
    """Genera PDF del reporte mensual de todas las bitácoras activas."""
    from calendar import monthrange
    import base64

    # Parámetros: año y mes (default: mes anterior)
    hoy = date.today()
    anio = int(request.args.get('anio', hoy.year if hoy.month > 1 else hoy.year - 1))
    mes  = int(request.args.get('mes',  hoy.month - 1 if hoy.month > 1 else 12))

    primer_dia = date(anio, mes, 1)
    ultimo_dia = date(anio, mes, monthrange(anio, mes)[1])

    bitacoras = Bitacora.query.filter_by(is_active=True).order_by(Bitacora.area, Bitacora.clave).all()

    # Para cada bitácora: registros del mes + estadísticas
    datos = []
    for bit in bitacoras:
        registros = (BitacoraRegistro.query
                     .filter_by(bitacora_id=bit.id)
                     .filter(BitacoraRegistro.fecha >= primer_dia,
                             BitacoraRegistro.fecha <= ultimo_dia)
                     .order_by(BitacoraRegistro.fecha)
                     .all())

        dias_esperados = 0
        if bit.frecuencia == 'diaria':
            dias_esperados = (ultimo_dia - primer_dia).days + 1
        elif bit.frecuencia == 'semanal':
            dias_esperados = ((ultimo_dia - primer_dia).days + 1) // 7
        elif bit.frecuencia == 'mensual':
            dias_esperados = 1

        firmados   = sum(1 for r in registros if r.firmado_at)
        completos  = sum(1 for r in registros if r.completo)
        cumplimiento = round(len(registros) / dias_esperados * 100) if dias_esperados else 0
        cumplimiento = min(cumplimiento, 100)

        # Para checklist: calcular % ítems ok
        items_ok_pct = None
        if bit.tipo == 'checklist' and registros:
            total_entradas = 0
            ok_entradas = 0
            for reg in registros:
                for e in reg.entradas:
                    total_entradas += 1
                    if e.valor and e.valor.lower() == 'ok':
                        ok_entradas += 1
            if total_entradas:
                items_ok_pct = round(ok_entradas / total_entradas * 100)

        # Para caducidades: contar alertas fiusha/amarillo del último registro
        alertas_cad = None
        if bit.tipo == 'caducidades' and registros:
            ultimo = registros[-1]
            fiusha  = sum(1 for e in ultimo.entradas if e.semaforo == 'fiusha')
            amarillo = sum(1 for e in ultimo.entradas if e.semaforo == 'amarillo')
            alertas_cad = {'fiusha': fiusha, 'amarillo': amarillo}

        datos.append({
            'bitacora':      bit,
            'registros':     registros,
            'total':         len(registros),
            'firmados':      firmados,
            'completos':     completos,
            'dias_esperados': dias_esperados,
            'cumplimiento':  cumplimiento,
            'items_ok_pct':  items_ok_pct,
            'alertas_cad':   alertas_cad,
        })

    # Agrupar por área
    areas = {}
    for d in datos:
        area = d['bitacora'].area
        areas.setdefault(area, []).append(d)

    logo_path = 'file://' + os.path.join(current_app.root_path, 'static', 'img', 'Full_Logo.svg')
    meses_es = ['', 'Enero','Febrero','Marzo','Abril','Mayo','Junio',
                'Julio','Agosto','Septiembre','Octubre','Noviembre','Diciembre']

    html = render_template(
        'bitacoras/reporte_mensual_pdf.html',
        areas=areas,
        anio=anio, mes=mes,
        mes_nombre=meses_es[mes],
        primer_dia=primer_dia,
        ultimo_dia=ultimo_dia,
        logo_path=logo_path,
        now=datetime.now(TZ_LOCAL),
    )

    from weasyprint import HTML as WeasyprintHTML
    pdf = WeasyprintHTML(string=html, base_url='file://' + current_app.root_path + '/').write_pdf()
    nombre = f'bitacoras_{anio}_{mes:02d}.pdf'

    db.session.add(AuditLog(
        user_id=current_user.id,
        action='PRINT',
        table_name='bitacora_registros',
        record_id=f'reporte-mensual-{anio}-{mes:02d}',
        new_values={'reporte': 'mensual', 'anio': anio, 'mes': mes},
        ip_address=request.remote_addr,
    ))
    db.session.commit()

    from flask import Response
    return Response(pdf, mimetype='application/pdf',
                    headers={'Content-Disposition': f'inline; filename={nombre}'})

# ── Reporte PDF por bitácora (formato hoja física) ────────────────────────────

@bitacoras_bp.route('/<int:bitacora_id>/reporte-pdf')
@login_required
@permission_required('manage_bitacoras')
def reporte_pdf_bitacora(bitacora_id):
    from calendar import monthrange
    bitacora = Bitacora.query.get_or_404(bitacora_id)

    hoy  = date.today()
    anio = int(request.args.get('anio', hoy.year if hoy.month > 1 else hoy.year - 1))
    mes  = int(request.args.get('mes',  hoy.month - 1 if hoy.month > 1 else 12))

    primer_dia = date(anio, mes, 1)
    ultimo_dia = date(anio, mes, monthrange(anio, mes)[1])
    dias_mes   = (ultimo_dia - primer_dia).days + 1

    registros = (BitacoraRegistro.query
                 .filter_by(bitacora_id=bitacora_id)
                 .filter(BitacoraRegistro.fecha >= primer_dia,
                         BitacoraRegistro.fecha <= ultimo_dia)
                 .order_by(BitacoraRegistro.fecha)
                 .all())

    meses_es = ['','Enero','Febrero','Marzo','Abril','Mayo','Junio',
                'Julio','Agosto','Septiembre','Octubre','Noviembre','Diciembre']
    logo_path = 'file://' + os.path.join(current_app.root_path, 'static', 'img', 'Full_Logo.svg')

    # Jefe de Enfermería configurable via param jefe_id
    jefe_id = request.args.get('jefe_id')
    jefe = (User.query.get(jefe_id) if jefe_id else None) or current_user

    # Usuarios únicos que hicieron registros en el mes (excluye al jefe del PDF)
    _seen_firmantes = set()
    usuarios_firmantes = []
    for r in registros:
        if r.user and r.user_id not in _seen_firmantes and r.user_id != jefe.id:
            _seen_firmantes.add(r.user_id)
            usuarios_firmantes.append(r.user)
    usuarios_firmantes.sort(key=lambda u: u.nombre_completo)

    # Firma vigente en el momento en que cada usuario firmó (no la actual), para
    # que el PDF de un mes pasado conserve la firma con la que se firmó.
    from app.utils.firmas import firmas_resueltas
    firmas_firmantes = firmas_resueltas(registros, usuarios_firmantes)

    ctx = dict(
        bitacora=bitacora, registros=registros,
        anio=anio, mes=mes, mes_nombre=meses_es[mes],
        primer_dia=primer_dia, ultimo_dia=ultimo_dia, dias_mes=dias_mes,
        logo_path=logo_path, now=datetime.now(TZ_LOCAL),
        firma_jefe=jefe.firma_imagen,   # jefe = aprobador al imprimir → firma actual
        nombre_jefe=jefe.nombre_completo,
        usuarios_firmantes=usuarios_firmantes,
        firmas_firmantes=firmas_firmantes,
    )

    if bitacora.tipo == 'checklist':
        items = BitacoraItem.query.filter_by(bitacora_id=bitacora_id).order_by('orden').all()
        reg_by_date = {r.fecha: r for r in registros}
        entradas_by_reg = {}
        for r in registros:
            entradas_by_reg[r.id] = {e.item_id: e.valor for e in r.entradas if e.item_id}
        ctx.update(items=items, reg_by_date=reg_by_date, entradas_by_reg=entradas_by_reg,
                   timedelta=timedelta)
        tpl = 'bitacoras/reporte_bitacora_checklist.html'

    elif bitacora.tipo == 'log':
        columnas = BitacoraColumna.query.filter_by(bitacora_id=bitacora_id).order_by('orden').all()
        entradas_by_reg = {}
        for r in registros:
            entradas_by_reg[r.id] = {e.columna_id: e.valor for e in r.entradas if e.columna_id}
        ctx.update(columnas=columnas, entradas_by_reg=entradas_by_reg)
        tpl = 'bitacoras/reporte_bitacora_log.html'

    elif bitacora.tipo == 'habitaciones':
        hab_registros = (RegistroHabitacion.query
                         .filter_by(bitacora_id=bitacora_id)
                         .filter(RegistroHabitacion.fecha >= primer_dia,
                                 RegistroHabitacion.fecha <= ultimo_dia)
                         .order_by(RegistroHabitacion.fecha,
                                   RegistroHabitacion.habitacion,
                                   RegistroHabitacion.turno)
                         .all())
        items = BitacoraItem.query.filter_by(bitacora_id=bitacora_id).order_by('orden').all()
        # {reg_id: {item_id: valor}}
        entradas_by_reg = {}
        for r in hab_registros:
            entradas_by_reg[r.id] = {e.item_id: e.valor for e in r.entradas}
        # Firmantes de habitaciones (pueden diferir de los de BitacoraRegistro)
        _seen_hab = set()
        usuarios_firmantes_hab = []
        for r in hab_registros:
            if r.user and r.user_id not in _seen_hab and r.user_id != current_user.id:
                _seen_hab.add(r.user_id)
                usuarios_firmantes_hab.append(r.user)
        usuarios_firmantes_hab.sort(key=lambda u: u.nombre_completo)
        ctx.update(hab_registros=hab_registros, items=items,
                   entradas_by_reg=entradas_by_reg,
                   habitaciones=_HABITACIONES, turnos=_TURNOS,
                   timedelta=timedelta,
                   usuarios_firmantes=usuarios_firmantes_hab,
                   firmas_firmantes=firmas_resueltas(hab_registros, usuarios_firmantes_hab))
        tpl = 'bitacoras/reporte_bitacora_habitaciones.html'

    else:  # caducidades
        items = BitacoraItem.query.filter_by(bitacora_id=bitacora_id).order_by('orden').all()
        ultimo_reg = registros[-1] if registros else None
        entradas_map = {}
        if ultimo_reg:
            entradas_map = {e.item_id: e for e in ultimo_reg.entradas if e.item_id}
        ctx.update(items=items, ultimo_reg=ultimo_reg, entradas_map=entradas_map)
        tpl = 'bitacoras/reporte_bitacora_caducidades.html'

    html = render_template(tpl, **ctx)
    from weasyprint import HTML as WeasyprintHTML
    pdf = WeasyprintHTML(string=html, base_url='file://' + current_app.root_path + '/').write_pdf()
    from flask import Response
    nombre = f'{bitacora.clave}_{anio}_{mes:02d}.pdf'

    db.session.add(AuditLog(
        user_id=current_user.id,
        action='PRINT',
        table_name='bitacora_registros',
        record_id=str(bitacora.id),
        new_values={'reporte': 'bitacora', 'bitacora': bitacora.clave,
                    'anio': anio, 'mes': mes},
        ip_address=request.remote_addr,
    ))
    db.session.commit()

    return Response(pdf, mimetype='application/pdf',
                    headers={'Content-Disposition': f'inline; filename={nombre}'})
