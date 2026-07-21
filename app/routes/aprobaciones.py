"""Bandeja de Aprobaciones — concentra en un solo lugar todo lo que el usuario
puede aprobar/firmar, según su permiso (Responsable Sanitario y/o Jefe de
Mantenimiento). Pensada para que el RS entre, vea sus pendientes y apruebe de
un clic.

Reusa la lógica de seguridad existente (`_registrar_aprobacion`: valida permiso,
permite visto bueno propio solo al jefe de mantenimiento y prohíbe doble firma
de la misma persona). No reimplementa reglas de autorización.
"""
from datetime import date

from flask import (Blueprint, render_template, redirect, url_for, request,
                   flash, abort)
from flask_login import login_required, current_user
from sqlalchemy import or_

from app import db
from app.models.audit import AuditLog
from app.models.mantenimiento import (
    BitacoraTemperatura, BitacoraCloracion, BitacoraPlagas, BitacoraGenerador,
    BitacoraFaunaNociva, BitacoraCalibración,
    RegistroMantenimiento, AprobacionRegistroMant, PlanMantenimiento,
)
from app.routes.bitacoras_control import _registrar_aprobacion, _now
from app.routes.mantenimiento import _puede_aprobar_registro_propio

aprobaciones_bp = Blueprint('aprobaciones', __name__, url_prefix='/aprobaciones')

ROL_PERM  = {'jefe': 'aprobar_jefe_mant', 'rs': 'aprobar_sanitario'}
ROL_LABEL = {'jefe': 'Jefe de Mantenimiento', 'rs': 'Responsable Sanitario'}

# Fuentes que comparten el flujo aprobado_jefe/aprobado_rs + _registrar_aprobacion.
_SOURCES = {
    'temperatura': dict(
        model=BitacoraTemperatura, label='Temperatura', icon='thermometer-half',
        color='danger', detalle='ctrl_bitacoras.temperatura_detalle', id_kw='temp_id',
        pdf='ctrl_bitacoras.temperatura_pdf', roles=('jefe', 'rs'),
        table='mant_bitacora_temperatura',
        desc=lambda r: f"{r.equipo_label} · {r.nombre_mes.capitalize()} {r.anio}",
    ),
    'cloracion': dict(
        model=BitacoraCloracion, label='Cloración', icon='droplet-half',
        color='info', detalle='ctrl_bitacoras.cloracion_detalle', id_kw='cloracion_id',
        pdf=None, roles=('jefe', 'rs'), table='mant_cloracion',
        desc=lambda r: f"Semana {r.semana} · {r.anio}",
    ),
    'plagas': dict(
        model=BitacoraPlagas, label='Control de plagas', icon='bug',
        color='success', detalle='ctrl_bitacoras.plagas_detalle', id_kw='plagas_id',
        pdf='ctrl_bitacoras.plagas_pdf', roles=('jefe', 'rs'), table='mant_bitacora_plagas',
        desc=lambda r: f"{r.empresa or 'Fumigación'} · {r.fecha.strftime('%d/%m/%Y')}",
    ),
    'generador': dict(
        model=BitacoraGenerador, label='Generador eléctrico', icon='lightning-charge',
        color='warning', detalle='ctrl_bitacoras.generador_detalle', id_kw='gen_id',
        pdf='ctrl_bitacoras.generador_pdf', roles=('jefe', 'rs'), table='mant_bitacora_generador',
        desc=lambda r: f"Prueba · {r.fecha.strftime('%d/%m/%Y')}",
    ),
    'fauna': dict(
        model=BitacoraFaunaNociva, label='Fauna nociva', icon='bug-fill',
        color='secondary', detalle='ctrl_bitacoras.fauna_detalle', id_kw='fauna_id',
        pdf='ctrl_bitacoras.fauna_pdf', roles=('rs',), table='mant_bitacora_fauna_nociva',
        desc=lambda r: f"Inspección · {r.fecha.strftime('%d/%m/%Y')}",
    ),
    'calibracion': dict(
        model=BitacoraCalibración, label='Calibración', icon='rulers',
        color='secondary', detalle='ctrl_bitacoras.calibracion_detalle', id_kw='cal_id',
        pdf='ctrl_bitacoras.calibracion_pdf', roles=('jefe',), table='mant_bitacora_calibracion',
        desc=lambda r: f"{getattr(r, 'equipo', None) or 'Equipo'} · {r.fecha.strftime('%d/%m/%Y')}",
    ),
}

# Registros genéricos de mantenimiento (otro modelo de aprobación: AprobacionRegistroMant)
_REG_ROL = {'jefe': 'jefe_mantenimiento', 'rs': 'responsable_sanitario'}


def _fecha(reg):
    return getattr(reg, 'fecha', None) or getattr(reg, 'fecha_registro', None)


def _puede(user, rol):
    return user.has_permission(ROL_PERM[rol])


def es_aprobador(user):
    return _puede(user, 'jefe') or _puede(user, 'rs')


def _pendientes_control(user):
    items = []
    for tipo, cfg in _SOURCES.items():
        model = cfg['model']
        # El creador no siempre es 'realizado_por' (fauna usa 'inspector').
        creador = 'inspector' if tipo == 'fauna' else 'realizado_por'
        creador_col = getattr(model, creador + '_id', None)
        # Roles que ESTE usuario puede firmar en esta fuente.
        user_roles = [r for r in cfg['roles'] if _puede(user, r)]
        if not user_roles:
            continue
        flags = {r: ('aprobado_rs' if r == 'rs' else 'aprobado_jefe') for r in user_roles}

        q = model.query.filter(or_(*[getattr(model, flags[r]).is_(False) for r in user_roles]))
        for col in ('aprobacion_rs_id', 'aprobacion_jefe_id'):  # ya firmó (no doble firma)
            if hasattr(model, col):
                q = q.filter(or_(getattr(model, col).is_(None), getattr(model, col) != user.id))

        for reg in q.all():
            # Una persona solo pone UNA firma (separación de funciones): un solo
            # renglón por documento, prefiriendo el rol de Responsable Sanitario.
            creado_por_usuario = bool(creador_col is not None and getattr(reg, creador + '_id', None) == user.id)
            pend = [r for r in user_roles
                    if not getattr(reg, flags[r]) and not (r == 'rs' and creado_por_usuario)]
            if not pend:
                continue
            rol = 'rs' if 'rs' in pend else pend[0]
            autor = getattr(reg, creador, None)
            items.append({
                'tipo': tipo, 'id': reg.id, 'rol': rol, 'rol_label': ROL_LABEL[rol],
                'label': cfg['label'], 'icon': cfg['icon'], 'color': cfg['color'],
                'desc': cfg['desc'](reg), 'fecha': _fecha(reg),
                'detalle_url': url_for(cfg['detalle'], **{cfg['id_kw']: reg.id}),
                'pdf_url': url_for(cfg['pdf'], **{cfg['id_kw']: reg.id}) if cfg['pdf'] else None,
                'creado_por': autor.nombre_completo if autor else None,
            })
    return items


def _pendientes_registros(user):
    items = []
    roles = [rol for rol in ('jefe', 'rs') if _puede(user, rol)]
    if not roles:
        return items
    q = (RegistroMantenimiento.query
         .join(PlanMantenimiento, RegistroMantenimiento.plan_id == PlanMantenimiento.id)
         .filter(PlanMantenimiento.requiere_aprobacion.is_(True),
                 RegistroMantenimiento.bitacora_tipo.is_(None)))
    for reg in q.all():
        if reg.realizado_por_id == user.id:
            continue
        ya = {a.rol for a in reg.aprobaciones}
        # Un renglón por registro, prefiriendo Responsable Sanitario.
        pend = [r for r in roles if _REG_ROL[r] not in ya]
        if not pend:
            continue
        rol = 'rs' if 'rs' in pend else pend[0]
        items.append({
            'tipo': 'registro_mant', 'id': reg.id, 'rol': _REG_ROL[rol], 'rol_label': ROL_LABEL[rol],
            'label': 'Mantenimiento', 'icon': 'tools', 'color': 'dark',
            'desc': f"{reg.area_nombre} · {reg.fecha.strftime('%d/%m/%Y')}",
            'fecha': reg.fecha,
            'detalle_url': url_for('mantenimiento.registro_detalle', registro_id=reg.id),
            'pdf_url': None,
            'creado_por': reg.realizado_por.nombre_completo if reg.realizado_por else None,
        })
    return items


def pendientes(user):
    """Todas las aprobaciones que ESTE usuario puede firmar, más recientes primero."""
    if not es_aprobador(user):
        return []
    items = _pendientes_control(user) + _pendientes_registros(user)
    items.sort(key=lambda x: x['fecha'] or date(1900, 1, 1), reverse=True)
    return items


def pendientes_count(user):
    return len(pendientes(user))


def _fully_approved(reg):
    flags = [getattr(reg, f) for f in ('aprobado_jefe', 'aprobado_rs') if hasattr(reg, f)]
    return bool(flags) and all(flags)


@aprobaciones_bp.route('/')
@login_required
def bandeja():
    if not es_aprobador(current_user):
        abort(403)
    return render_template('aprobaciones/bandeja.html',
                           items=pendientes(current_user))


@aprobaciones_bp.route('/aprobar/<tipo>/<rid>', methods=['POST'])
@login_required
def aprobar(tipo, rid):
    if not es_aprobador(current_user):
        abort(403)

    if tipo in _SOURCES:
        cfg = _SOURCES[tipo]
        rol = request.form.get('rol')           # 'jefe' | 'rs'
        reg = cfg['model'].query.get_or_404(int(rid))
        ok, msg, cat = _registrar_aprobacion(reg, rol)
        if ok:
            if _fully_approved(reg) and hasattr(reg, 'aprobacion_fecha'):
                reg.aprobacion_fecha = _now()
            db.session.add(AuditLog(
                user_id=current_user.id, action='UPDATE', table_name=cfg['table'],
                record_id=str(rid), new_values={'rol': rol},
                ip_address=request.remote_addr,
            ))
            db.session.commit()
        flash(msg, cat)

    elif tipo == 'registro_mant':
        rol = request.form.get('rol')           # 'jefe_mantenimiento' | 'responsable_sanitario'
        perm = {'jefe_mantenimiento': 'aprobar_jefe_mant',
                'responsable_sanitario': 'aprobar_sanitario'}.get(rol)
        if perm is None or not current_user.has_permission(perm):
            abort(403)
        reg = RegistroMantenimiento.query.get_or_404(rid)
        if reg.realizado_por_id == current_user.id and not _puede_aprobar_registro_propio(reg, rol, current_user):
            flash('El Responsable Sanitario no puede aprobar su propio registro.', 'warning')
        elif AprobacionRegistroMant.query.filter_by(registro_id=reg.id, rol=rol).first():
            flash('Esa aprobación ya está registrada.', 'warning')
        else:
            db.session.add(AprobacionRegistroMant(
                registro_id=reg.id, aprobador_id=current_user.id, rol=rol, fecha=_now()))
            db.session.add(AuditLog(
                user_id=current_user.id, action='UPDATE', table_name='mant_registros',
                record_id=str(reg.id), new_values={'rol': rol},
                ip_address=request.remote_addr))
            db.session.commit()
            flash('Aprobación registrada.', 'success')
    else:
        abort(404)

    return redirect(url_for('aprobaciones.bandeja'))
