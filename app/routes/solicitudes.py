import re
from datetime import datetime, timezone
from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify
from flask_login import login_required, current_user

from app import db, socketio
from app.models.solicitud import SolicitudMedicamento
from app.models.internamiento import Internamiento, Cargo, Cuenta
from app.models.inventario import Producto, StockMovimiento
from app.models.audit import AuditLog
from app.utils.decorators import permission_required

solicitudes_bp = Blueprint('solicitudes', __name__, url_prefix='/solicitudes')


# ── Lista para farmacia/admin (agrupada por paciente) ───────────────────────

@solicitudes_bp.route('/')
@login_required
@permission_required('view_solicitudes')
def lista():
    estado = request.args.get('estado', 'pendiente')
    q = SolicitudMedicamento.query
    if estado != 'todas':
        q = q.filter_by(estado=estado)
    solicitudes_raw = q.order_by(SolicitudMedicamento.created_at.asc()).all()

    # Agrupar por internamiento
    grupos = {}
    for sol in solicitudes_raw:
        iid = sol.internamiento_id
        if iid not in grupos:
            grupos[iid] = {'internamiento': sol.internamiento, 'solicitudes': []}
        grupos[iid]['solicitudes'].append(sol)

    return render_template('solicitudes/lista.html',
                           grupos=list(grupos.values()),
                           estado_filtro=estado)


# ── Crear solicitud (enfermería desde internamiento) ─────────────────────────

@solicitudes_bp.route('/nueva/<internamiento_id>', methods=['POST'])
@login_required
@permission_required('solicitar_medicamento')
def nueva(internamiento_id):
    internamiento = Internamiento.query.get_or_404(internamiento_id)
    medicamento = request.form.get('medicamento', '').strip()
    cantidad    = request.form.get('cantidad', '').strip()
    producto_id = request.form.get('producto_id', '').strip() or None
    notas       = request.form.get('notas', '').strip() or None

    if not medicamento or not cantidad:
        flash('Medicamento y cantidad son obligatorios.', 'danger')
        return redirect(url_for('internamientos.detalle_internamiento',
                                internamiento_id=internamiento_id))

    # Validar que el producto_id existe si se proporcionó
    if producto_id and not Producto.query.get(producto_id):
        producto_id = None

    sol = SolicitudMedicamento(
        internamiento_id=internamiento_id,
        producto_id=producto_id,
        medicamento=medicamento,
        cantidad=cantidad,
        notas=notas,
        created_by=current_user.id,
    )
    db.session.add(sol)
    db.session.flush()          # poblar sol.id antes del audit
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='CREATE',
        table_name='solicitudes_medicamento',
        record_id=sol.id,
        new_values={'medicamento': sol.medicamento, 'cantidad': sol.cantidad},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    socketio.emit('nueva_solicitud', {
        'id': sol.id,
        'medicamento': sol.medicamento,
        'cantidad': sol.cantidad,
        'urgencia': sol.urgencia,
        'paciente': sol.internamiento.patient.nombre_completo if sol.internamiento and sol.internamiento.patient else '',
    }, room='farmacia')
    return redirect(url_for('internamientos.detalle_internamiento',
                            internamiento_id=internamiento_id))


# ── Atender grupo (farmacia: responder todas las solicitudes de un paciente) ─

@solicitudes_bp.route('/atender-grupo/<internamiento_id>', methods=['POST'])
@login_required
@permission_required('manage_stock')
def atender_grupo(internamiento_id):
    internamiento = Internamiento.query.get_or_404(internamiento_id)
    accion    = request.form.get('accion', '')
    respuesta = request.form.get('respuesta', '').strip() or None

    if accion not in ('aprobada', 'entregada', 'rechazada'):
        flash('Acción no válida.', 'danger')
        return redirect(url_for('solicitudes.lista'))

    pendientes = SolicitudMedicamento.query.filter_by(
        internamiento_id=internamiento_id, estado='pendiente'
    ).all()

    if not pendientes:
        flash('No hay solicitudes pendientes para este paciente.', 'warning')
        return redirect(url_for('solicitudes.lista'))

    ahora = datetime.now(timezone.utc)
    cargos_creados = 0

    for sol in pendientes:
        sol.estado          = accion
        sol.respuesta       = respuesta
        sol.atendida_por_id = current_user.id
        sol.atendida_at     = ahora

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='UPDATE',
            table_name='solicitudes_medicamento',
            record_id=sol.id,
            new_values={'estado': accion},
            ip_address=request.remote_addr,
        ))

        # Crear cargo automático al entregar si hay producto vinculado
        if accion == 'entregada' and sol.producto_id:
            producto = Producto.query.get(sol.producto_id)
            cuenta   = internamiento.cuenta
            if producto and cuenta and cuenta.estado == 'abierta':
                # Parsear cantidad numérica del texto ("3 amp" → 3, "2" → 2)
                match = re.search(r'\d+', sol.cantidad or '1')
                qty = int(match.group()) if match else 1

                cargo = Cargo(
                    cuenta_id=cuenta.id,
                    producto_id=sol.producto_id,
                    descripcion=producto.nombre,
                    cantidad=qty,
                    precio_unitario=producto.precio_venta,
                    notas='Entregado por farmacia',
                    created_by=current_user.id,
                )
                db.session.add(cargo)
                db.session.flush()          # poblar cargo.id antes del audit
                db.session.add(AuditLog(
                    user_id=current_user.id,
                    action='CREATE',
                    table_name='cargos',
                    record_id=cargo.id,
                    new_values={'producto': producto.nombre, 'cantidad': qty},
                    ip_address=request.remote_addr,
                ))

                # Descontar stock si el producto lo controla.
                # El stock es derivado de los movimientos (Producto.stock_actual);
                # una salida se registra con cantidad NEGATIVA.
                if producto.controla_stock:
                    mov = StockMovimiento(
                        producto_id=sol.producto_id,
                        tipo='salida',
                        cantidad=-qty,
                        referencia=f'Solicitud farmacia — {internamiento.patient.nombre_completo}',
                        created_by=current_user.id,
                    )
                    db.session.add(mov)

                cargos_creados += 1

    db.session.commit()
    socketio.emit('solicitud_actualizada', {
        'internamiento_id': internamiento_id,
        'estado': accion,
        'count': len(pendientes),
        'paciente': internamiento.patient.nombre_completo if internamiento.patient else '',
    }, room='enfermeria')

    n = len(pendientes)
    msg = f'{n} solicitud(es) marcadas como "{accion}"'
    if cargos_creados:
        msg += f' · {cargos_creados} cargo(s) añadidos a la cuenta del paciente'
    flash(msg, 'success')
    return redirect(url_for('solicitudes.lista'))


# ── Atender solicitud individual (para casos aislados) ──────────────────────

@solicitudes_bp.route('/<solicitud_id>/atender', methods=['POST'])
@login_required
@permission_required('manage_stock')
def atender(solicitud_id):
    sol = SolicitudMedicamento.query.get_or_404(solicitud_id)
    accion    = request.form.get('accion', '')
    respuesta = request.form.get('respuesta', '').strip() or None

    if accion not in ('aprobada', 'entregada', 'rechazada'):
        flash('Acción no válida.', 'danger')
        return redirect(url_for('solicitudes.lista'))

    sol.estado          = accion
    sol.respuesta       = respuesta
    sol.atendida_por_id = current_user.id
    sol.atendida_at     = datetime.now(timezone.utc)
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='UPDATE',
        table_name='solicitudes_medicamento',
        record_id=sol.id,
        new_values={'estado': accion},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    socketio.emit('solicitud_actualizada', {
        'id': sol.id,
        'medicamento': sol.medicamento,
        'estado': accion,
        'respuesta': respuesta,
        'internamiento_id': sol.internamiento_id,
    }, room='enfermeria')

    flash(f'Solicitud {accion}: {sol.medicamento}.', 'success')
    return redirect(url_for('solicitudes.lista'))


# ── Badge de conteo para navbar (AJAX) ──────────────────────────────────────

@solicitudes_bp.route('/pendientes-count')
@login_required
def pendientes_count():
    if not current_user.has_permission('view_solicitudes'):
        return jsonify({'count': 0})
    count = SolicitudMedicamento.query.filter_by(estado='pendiente').count()
    return jsonify({'count': count})
