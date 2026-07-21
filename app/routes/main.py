import os
from datetime import date, datetime, timedelta
from flask import Blueprint, render_template, send_file
from flask_login import login_required, current_user
from app import TZ_LOCAL

main_bp = Blueprint('main', __name__)


def _dashboard_bitacoras(user):
    """Devuelve lista de dicts {bitacora, al_dia} para mostrar en el panel."""
    from flask import current_app
    from app.modules import module_enabled
    if not module_enabled(current_app.config, 'bitacoras'):
        return []
    if not user.has_permission('fill_bitacoras'):
        return []
    # Supervisores ven todo en el hub; no saturar su dashboard con la lista completa
    if user.has_permission('manage_bitacoras'):
        return []

    from app.models.bitacora import (Bitacora, BitacoraAsignacion,
                                     BitacoraRegistro, RegistroHabitacion)

    assigned = BitacoraAsignacion.query.filter_by(user_id=user.id).all()
    if not assigned:
        return []

    ids = [a.bitacora_id for a in assigned]
    bitacoras = (Bitacora.query
                 .filter(Bitacora.id.in_(ids), Bitacora.is_active == True)
                 .order_by(Bitacora.nombre).all())

    hoy = datetime.now(TZ_LOCAL).date()
    resultado = []
    for b in bitacoras:
        if b.frecuencia in ('por_evento', 'evento'):
            al_dia = None   # no aplica estado pendiente/al dia
        elif b.tipo == 'habitaciones':
            al_dia = RegistroHabitacion.query.filter(
                RegistroHabitacion.bitacora_id == b.id,
                RegistroHabitacion.fecha == hoy,
            ).first() is not None
        else:
            if b.frecuencia == 'semanal':
                inicio = hoy - timedelta(days=hoy.weekday())
            elif b.frecuencia == 'mensual':
                inicio = hoy.replace(day=1)
            else:
                inicio = hoy
            al_dia = BitacoraRegistro.query.filter(
                BitacoraRegistro.bitacora_id == b.id,
                BitacoraRegistro.fecha >= inicio,
                BitacoraRegistro.fecha <= hoy,
            ).first() is not None

        resultado.append({'bitacora': b, 'al_dia': al_dia})

    return resultado


def _dashboard_medicos_documental(user):
    """Widgets de Expediente GMM: incompletos y docs por vencer.
    Sólo se computa para usuarios con `view_medicos_documental_all` porque
    agregan información de TODOS los médicos — no tiene sentido para un
    médico que solo ve su propio expediente."""
    from flask import current_app
    from app.modules import module_enabled
    if not module_enabled(current_app.config, 'professional-documents'):
        return None
    if not user.has_permission('view_medicos_documental_all'):
        return None
    from app.services import medicos_documental as svc
    incompletos = svc.medicos_gmm_incompletos()
    por_vencer = svc.medicos_con_documentos_por_vencer()
    return {
        'gmm_incompletos_count': len(incompletos),
        'gmm_incompletos': incompletos[:5],   # top 5 para mostrar
        'por_vencer_count': len(por_vencer),
        'por_vencer': por_vencer[:5],         # top 5 más próximos
    }


@main_bp.route('/')
@login_required
def dashboard():
    mis_bitacoras = _dashboard_bitacoras(current_user)
    medicos_doc = _dashboard_medicos_documental(current_user)
    from flask import current_app
    from app.modules import module_enabled
    aprob_pendientes = None
    if module_enabled(current_app.config, 'aprobaciones'):
        from app.routes.aprobaciones import es_aprobador, pendientes_count
        aprob_pendientes = pendientes_count(current_user) if es_aprobador(current_user) else None
    return render_template('main/dashboard.html',
                           mis_bitacoras=mis_bitacoras,
                           medicos_doc=medicos_doc,
                           aprob_pendientes=aprob_pendientes)


@main_bp.route('/gmm-2026')
def dossier_gmm():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
                        'HMS MXWeb', 'brochure_embedded.html')
    return send_file(path, mimetype='text/html')


@main_bp.app_errorhandler(403)
def forbidden(e):
    return render_template('errors/403.html'), 403


@main_bp.app_errorhandler(404)
def not_found(e):
    return render_template('errors/404.html'), 404
