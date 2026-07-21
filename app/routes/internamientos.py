import threading
from datetime import datetime, timezone
from flask import Blueprint, render_template, redirect, url_for, flash, request, abort, current_app
from app import TZ_LOCAL
from flask_login import login_required, current_user
from flask_wtf import FlaskForm
from wtforms import SelectField, TextAreaField, DateTimeLocalField, IntegerField, DecimalField, StringField, HiddenField
from wtforms.validators import DataRequired, InputRequired, Optional, NumberRange, Length
from flask import jsonify
from flask_wtf.csrf import generate_csrf

from app import db, socketio
from app.models.internamiento import Internamiento, Cuenta, Cargo
from app.models.expediente import (ExpedienteMedico, Consentimiento, INEUpload,
                                    HistoriaClinica, NotaIngreso, NotaEvolucion,
                                    OrdenMedica, NotaPreanestesica, NotaPrequirurgica,
                                    ChecklistQuirurgico, NotaPostquirurgica,
                                    OtroDocumento, NotaEgreso, RegEnfQuirofano)
from app.models.solicitud import SolicitudMedicamento
from app.models.medico import Medico
from app.models.patient import Patient
from app.models.audit import AuditLog
from app.models.inventario import Producto, StockMovimiento
from app.utils.decorators import permission_required
from app.utils.pdf import pdf_response

internamientos_bp = Blueprint('internamientos', __name__, url_prefix='/internamientos')

TIPOS = [
    ('urgencia', 'Urgencia'),
    ('cirugia_programada', 'Cirugía programada'),
    ('consulta_externa', 'Consulta externa'),
    ('hospitalizacion', 'Hospitalización'),
]


HABITACIONES_CHOICES = [
    ('', '— Sin asignar —'),
    ('101',   'Hab. 101 — Estándar'),
    ('104',   'Hab. 104 — Estándar'),
    ('305',   'Hab. 305 — Master Suite'),
    ('306',   'Hab. 306 — Master Suite'),
    ('307',   'Hab. 307 — Master Suite'),
    ('308',   'Hab. 308 — Estándar'),
    ('309',   'Hab. 309 — Estándar'),
    ('310',   'Hab. 310 — Estándar'),
    ('311',   'Hab. 311 — Estándar'),
    ('312',   'Hab. 312 — Estándar'),
    ('REC-1', 'Recuperación 1'),
    ('REC-2', 'Recuperación 2'),
    ('REC-3', 'Recuperación 3'),
    ('REC-4', 'Recuperación 4'),
]

ROOMS_LAYOUT = [
    # (numero, tipo, nota, seccion)
    ('101',   'estandar',    'Estándar',    'hab'),
    ('104',   'estandar',    'Estándar',    'hab'),
    ('305',   'suite',       'Master Suite','hab'),
    ('306',   'suite',       'Master Suite','hab'),
    ('307',   'suite',       'Master Suite','hab'),
    ('308',   'estandar',    'Estándar',    'hab'),
    ('309',   'estandar',    'Estándar',    'hab'),
    ('310',   'estandar',    'Estándar',    'hab'),
    ('311',   'estandar',    'Estándar',    'hab'),
    ('312',   'estandar',    'Estándar',    'hab'),
    ('REC-1', 'recuperacion', None,         'rec'),
    ('REC-2', 'recuperacion', None,         'rec'),
    ('REC-3', 'recuperacion', None,         'rec'),
    ('REC-4', 'recuperacion', None,         'rec'),
]


class InternamientoForm(FlaskForm):
    tipo = SelectField('Tipo de ingreso', choices=TIPOS,
                       default='cirugia_programada', validators=[DataRequired()])
    fecha_ingreso = DateTimeLocalField('Fecha y hora de ingreso',
                                       format='%Y-%m-%dT%H:%M', validators=[DataRequired()])
    medico_id = HiddenField('Médico responsable', validators=[Optional()])
    numero_habitacion = SelectField('Habitación / Espacio', choices=HABITACIONES_CHOICES,
                                    validators=[Optional()])
    motivo_ingreso = TextAreaField('Motivo de ingreso', validators=[Optional()])
    diagnostico_ingreso = TextAreaField('Diagnóstico de ingreso', validators=[Optional()])
    notas_clinicas = TextAreaField('Notas clínicas', validators=[Optional()])


class EgresoForm(FlaskForm):
    fecha_egreso = DateTimeLocalField('Fecha y hora de egreso',
                                      format='%Y-%m-%dT%H:%M', validators=[DataRequired()])
    diagnostico_egreso = TextAreaField('Diagnóstico de egreso', validators=[Optional()])
    procedimiento_realizado = TextAreaField('Procedimiento realizado', validators=[Optional()])
    notas_egreso = TextAreaField('Notas de egreso', validators=[Optional()])


class PagoForm(FlaskForm):
    fecha_pago      = DateTimeLocalField('Fecha de pago',
                                         format='%Y-%m-%dT%H:%M', validators=[DataRequired()])
    metodo_pago     = SelectField('Método de pago', choices=[
                          ('efectivo',      'Efectivo'),
                          ('tarjeta',       'Tarjeta débito/crédito'),
                          ('transferencia', 'Transferencia bancaria'),
                          ('cheque',        'Cheque'),
                      ], validators=[DataRequired()])
    referencia_pago = StringField('Referencia / No. de transacción',
                                  validators=[Optional(), Length(max=200)])


class CargoForm(FlaskForm):
    cantidad = IntegerField('Cantidad', default=1, validators=[
        DataRequired(message='La cantidad es requerida.'),
        NumberRange(min=1, message='La cantidad debe ser al menos 1.')
    ])
    precio_unitario = DecimalField('Precio unitario', places=2, validators=[
        InputRequired(message='El precio es requerido.'),
        NumberRange(min=0, message='El precio no puede ser negativo.')
    ])
    notas = TextAreaField('Notas', validators=[Optional()])


@internamientos_bp.route('/')
@login_required
@permission_required('view_encounter')
def list_internamientos():
    q = request.args.get('q', '').strip()
    estado = request.args.get('estado', '')
    vista = request.args.get('vista', 'habitaciones')
    page = request.args.get('page', 1, type=int)

    query = Internamiento.query.join(Internamiento.patient)

    if q:
        like = f'%{q}%'
        query = query.filter(
            db.or_(
                Patient.nombre.ilike(like),
                Patient.apellido_paterno.ilike(like),
                Patient.apellido_materno.ilike(like),
            )
        )
    if estado:
        query = query.filter(Internamiento.estado == estado)

    internamientos = query.order_by(Internamiento.fecha_ingreso.desc()).paginate(
        page=page, per_page=25, error_out=False
    )

    # Mapa de habitación → internamiento abierto
    abiertos_con_hab = {
        i.numero_habitacion: i
        for i in Internamiento.query.filter_by(estado='abierto').all()
        if i.numero_habitacion
    }
    rooms = [
        {'numero': num, 'tipo': tipo, 'nota': nota, 'seccion': sec,
         'internamiento': abiertos_con_hab.get(num)}
        for num, tipo, nota, sec in ROOMS_LAYOUT
    ]
    # Internamientos abiertos sin habitación asignada
    sin_hab = [i for i in Internamiento.query.filter_by(estado='abierto').all()
               if not i.numero_habitacion]

    return render_template('internamientos/list.html',
                           internamientos=internamientos, q=q, estado=estado,
                           vista=vista, rooms=rooms, sin_hab=sin_hab)


@internamientos_bp.route('/nuevo', methods=['GET', 'POST'])
@login_required
@permission_required('create_encounter')
def nuevo_internamiento():
    patient_id = request.args.get('paciente') or request.form.get('patient_id')
    patient = Patient.query.get_or_404(patient_id) if patient_id else None
    if not patient or not patient.activo:
        abort(404)

    form = InternamientoForm()
    if not form.fecha_ingreso.data:
        form.fecha_ingreso.data = datetime.now(TZ_LOCAL).replace(tzinfo=None)

    if form.validate_on_submit():
        internamiento = Internamiento(
            patient_id=patient.id,
            medico_id=form.medico_id.data or None,
            tipo=form.tipo.data,
            fecha_ingreso=form.fecha_ingreso.data,
            numero_habitacion=form.numero_habitacion.data or None,
            motivo_ingreso=form.motivo_ingreso.data or None,
            diagnostico_ingreso=form.diagnostico_ingreso.data or None,
            notas_clinicas=form.notas_clinicas.data or None,
            created_by=current_user.id,
        )
        db.session.add(internamiento)
        db.session.flush()

        # Crear cuenta automáticamente
        cuenta = Cuenta(internamiento_id=internamiento.id)
        db.session.add(cuenta)

        # Crear expediente médico automáticamente
        expediente = ExpedienteMedico(
            internamiento_id=internamiento.id,
            numero=ExpedienteMedico.generar_numero(),
            created_by=current_user.id,
        )
        db.session.add(expediente)

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='internamientos',
            record_id=internamiento.id,
            new_values={'patient': patient.nombre_completo, 'tipo': internamiento.tipo},
            ip_address=request.remote_addr,
        ))
        db.session.commit()

        # Notificación WhatsApp de ingreso (background, no bloquea la respuesta)
        try:
            from app.routes.whatsapp_bot import notificar_ingreso_paciente
            app = current_app._get_current_object()
            threading.Thread(
                target=notificar_ingreso_paciente,
                args=(app, internamiento.id),
                daemon=True,
            ).start()
        except Exception:
            pass  # nunca bloquear el flujo por un error de notificación

        socketio.emit('nuevo_internamiento', {
            'id': internamiento.id,
            'paciente': patient.nombre_completo,
            'tipo': internamiento.tipo,
            'habitacion': internamiento.numero_habitacion,
        }, room='staff')

        flash(f'Internamiento registrado. Cuenta #{cuenta.id[:8]} abierta automáticamente.', 'success')
        return redirect(url_for('internamientos.detalle_internamiento',
                                internamiento_id=internamiento.id))

    return render_template('internamientos/form.html', form=form, patient=patient,
                           title='Nuevo internamiento')


@internamientos_bp.route('/<internamiento_id>')
@login_required
@permission_required('view_encounter')
def detalle_internamiento(internamiento_id):
    internamiento = Internamiento.query.get_or_404(internamiento_id)
    egreso_form = EgresoForm()
    if not egreso_form.fecha_egreso.data:
        egreso_form.fecha_egreso.data = datetime.now(TZ_LOCAL).replace(tzinfo=None)
    cargo_form = CargoForm()
    pago_form = PagoForm()
    pago_form.fecha_pago.data = datetime.now(TZ_LOCAL).replace(tzinfo=None)
    return render_template('internamientos/detail.html',
                           internamiento=internamiento, egreso_form=egreso_form,
                           cargo_form=cargo_form, pago_form=pago_form,
                           habitaciones_choices=HABITACIONES_CHOICES)


@internamientos_bp.route('/<internamiento_id>/asignar-habitacion', methods=['POST'])
@login_required
@permission_required('edit_encounter')
def asignar_habitacion(internamiento_id):
    internamiento = Internamiento.query.get_or_404(internamiento_id)
    hab = request.form.get('numero_habitacion', '').strip() or None
    internamiento.numero_habitacion = hab
    db.session.commit()
    flash(f'Habitación {"asignada: " + hab if hab else "removida"}.', 'success')
    return redirect(url_for('internamientos.detalle_internamiento',
                            internamiento_id=internamiento_id))


@internamientos_bp.route('/<internamiento_id>/editar', methods=['GET', 'POST'])
@login_required
@permission_required('edit_encounter')
def editar_internamiento(internamiento_id):
    internamiento = Internamiento.query.get_or_404(internamiento_id)
    if internamiento.estado == 'cerrado':
        flash('No se puede editar un internamiento cerrado.', 'warning')
        return redirect(url_for('internamientos.detalle_internamiento',
                                internamiento_id=internamiento.id))

    form = InternamientoForm(obj=internamiento)

    if form.validate_on_submit():
        internamiento.tipo = form.tipo.data
        internamiento.fecha_ingreso = form.fecha_ingreso.data
        internamiento.medico_id = form.medico_id.data or None
        internamiento.numero_habitacion = form.numero_habitacion.data or None
        internamiento.motivo_ingreso = form.motivo_ingreso.data or None
        internamiento.diagnostico_ingreso = form.diagnostico_ingreso.data or None
        internamiento.notas_clinicas = form.notas_clinicas.data or None
        internamiento.updated_at = datetime.now(timezone.utc)

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='UPDATE',
            table_name='internamientos',
            record_id=internamiento.id,
            new_values={'tipo': internamiento.tipo},
            ip_address=request.remote_addr,
        ))
        db.session.commit()

        flash('Internamiento actualizado.', 'success')
        return redirect(url_for('internamientos.detalle_internamiento',
                                internamiento_id=internamiento.id))

    return render_template('internamientos/form.html', form=form,
                           patient=internamiento.patient,
                           internamiento=internamiento, title='Editar internamiento')


@internamientos_bp.route('/<internamiento_id>/cerrar', methods=['POST'])
@login_required
@permission_required('edit_encounter')
def cerrar_internamiento(internamiento_id):
    internamiento = Internamiento.query.get_or_404(internamiento_id)
    if internamiento.estado == 'cerrado':
        flash('Este internamiento ya está cerrado.', 'warning')
        return redirect(url_for('internamientos.detalle_internamiento',
                                internamiento_id=internamiento.id))

    form = EgresoForm()
    if form.validate_on_submit():
        internamiento.estado = 'cerrado'
        internamiento.fecha_egreso = form.fecha_egreso.data
        internamiento.diagnostico_egreso = form.diagnostico_egreso.data or None
        internamiento.procedimiento_realizado = form.procedimiento_realizado.data or None
        internamiento.notas_egreso = form.notas_egreso.data or None
        internamiento.updated_at = datetime.now(timezone.utc)

        if internamiento.cuenta:
            internamiento.cuenta.estado = 'cerrada'

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='UPDATE',
            table_name='internamientos',
            record_id=internamiento.id,
            new_values={'estado': 'cerrado'},
            ip_address=request.remote_addr,
        ))
        db.session.commit()

        flash('Internamiento cerrado y cuenta actualizada.', 'success')
        return redirect(url_for('internamientos.detalle_internamiento',
                                internamiento_id=internamiento.id))

    flash('Error al procesar el egreso.', 'danger')
    return redirect(url_for('internamientos.detalle_internamiento',
                            internamiento_id=internamiento.id))


@internamientos_bp.route('/api/productos')
@login_required
def api_productos():
    q = request.args.get('q', '').strip()
    query = Producto.query.filter_by(activo=True)
    if q:
        query = query.filter(
            db.or_(
                Producto.nombre.ilike(f'%{q}%'),
                Producto.codigo.ilike(f'%{q}%'),
            )
        )
    productos = query.order_by(Producto.familia, Producto.nombre).limit(50).all()
    return jsonify([{
        'id': p.id,
        'codigo': p.codigo or '',
        'nombre': p.nombre,
        'familia': p.familia,
        'precio': float(p.precio_venta or 0),
    } for p in productos])


@internamientos_bp.route('/<internamiento_id>/cargos/nuevo', methods=['POST'])
@login_required
@permission_required('edit_encounter')
def nuevo_cargo(internamiento_id):
    wants_json = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    internamiento = Internamiento.query.get_or_404(internamiento_id)
    if internamiento.estado != 'abierto' or not internamiento.cuenta or internamiento.cuenta.estado != 'abierta':
        msg = 'No se pueden agregar cargos a un internamiento o cuenta cerrados.'
        if wants_json:
            return jsonify({'ok': False, 'error': msg}), 400
        flash(msg, 'warning')
        return redirect(url_for('internamientos.detalle_internamiento',
                                internamiento_id=internamiento_id))

    form = CargoForm()
    producto_id = request.form.get('producto_id', '').strip()
    if not producto_id:
        msg = 'Selecciona un producto.'
        if wants_json:
            return jsonify({'ok': False, 'error': msg}), 400
        flash(msg, 'danger')
        return redirect(url_for('internamientos.detalle_internamiento',
                                internamiento_id=internamiento_id))
    if form.validate_on_submit():
        producto = Producto.query.get_or_404(producto_id)

        cargo = Cargo(
            cuenta_id=internamiento.cuenta.id,
            producto_id=producto.id,
            descripcion=producto.nombre,
            cantidad=form.cantidad.data,
            precio_unitario=form.precio_unitario.data,
            notas=form.notas.data or None,
            created_by=current_user.id,
        )
        db.session.add(cargo)

        if producto.controla_stock:
            mov = StockMovimiento(
                producto_id=producto.id,
                tipo='salida',
                cantidad=-form.cantidad.data,
                referencia=f'Cargo internamiento {internamiento_id[:8]}',
                created_by=current_user.id,
            )
            db.session.add(mov)

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='cargos',
            record_id=cargo.id,
            new_values={'producto': producto.nombre, 'cantidad': form.cantidad.data},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
        if wants_json:
            return jsonify({
                'ok': True,
                'cargo': {
                    'id': cargo.id,
                    'descripcion': cargo.descripcion,
                    'cantidad': cargo.cantidad,
                    'precio_unitario': float(cargo.precio_unitario),
                    'subtotal': float(cargo.subtotal),
                    'notas': cargo.notas or '',
                    'eliminar_url': url_for('internamientos.eliminar_cargo',
                                            internamiento_id=internamiento_id,
                                            cargo_id=cargo.id),
                    'cantidad_url': url_for('internamientos.actualizar_cantidad_cargo',
                                            internamiento_id=internamiento_id,
                                            cargo_id=cargo.id),
                    'csrf_token': generate_csrf(),
                },
                'total': float(internamiento.cuenta.total),
            })
        flash(f'Cargo "{producto.nombre}" agregado correctamente.', 'success')
    else:
        errores = [err for errs in form.errors.values() for err in errs]
        if wants_json:
            return jsonify({'ok': False, 'error': ' · '.join(errores) or 'Formulario inválido.'}), 400
        for err in errores:
            flash(err, 'danger')

    return redirect(url_for('internamientos.detalle_internamiento',
                            internamiento_id=internamiento_id))


@internamientos_bp.route('/<internamiento_id>/cargos/<cargo_id>/eliminar', methods=['POST'])
@login_required
@permission_required('edit_encounter')
def eliminar_cargo(internamiento_id, cargo_id):
    internamiento = Internamiento.query.get_or_404(internamiento_id)
    if not internamiento.cuenta or internamiento.cuenta.estado != 'abierta':
        flash('No se pueden eliminar cargos de una cuenta cerrada.', 'warning')
        return redirect(url_for('internamientos.detalle_internamiento',
                                internamiento_id=internamiento_id))

    # Scope al cargo de ESTA cuenta: sin esto se podría borrar un cargo de
    # otra cuenta (incluso cerrada/pagada) pasando un internamiento_id con
    # cuenta abierta. Mismo patrón que actualizar_cantidad_cargo / toggle_cortesia.
    cargo = Cargo.query.filter_by(id=cargo_id, cuenta_id=internamiento.cuenta.id).first_or_404()
    producto = cargo.producto

    if producto and producto.controla_stock:
        mov = StockMovimiento(
            producto_id=producto.id,
            tipo='ajuste',
            cantidad=cargo.cantidad,
            referencia='Cargo eliminado',
            created_by=current_user.id,
        )
        db.session.add(mov)

    db.session.add(AuditLog(
        user_id=current_user.id,
        action='DELETE',
        table_name='cargos',
        record_id=cargo.id,
        new_values={'descripcion': cargo.descripcion, 'cantidad': cargo.cantidad},
        ip_address=request.remote_addr,
    ))
    db.session.delete(cargo)
    db.session.commit()
    flash('Cargo eliminado.', 'success')
    return redirect(url_for('internamientos.detalle_internamiento',
                            internamiento_id=internamiento_id))


@internamientos_bp.route('/<internamiento_id>/cargos/<cargo_id>/cantidad', methods=['POST'])
@login_required
@permission_required('edit_encounter')
def actualizar_cantidad_cargo(internamiento_id, cargo_id):
    """Ajusta la cantidad de un cargo (stepper inline). AJAX-only.
    Reconcilia el stock con un movimiento por la diferencia y devuelve los
    totales actualizados de la cuenta para refrescar la tabla sin recargar."""
    internamiento = Internamiento.query.get_or_404(internamiento_id)
    if internamiento.estado != 'abierto' or not internamiento.cuenta or internamiento.cuenta.estado != 'abierta':
        return jsonify({'ok': False, 'error': 'No se pueden modificar cargos de un internamiento o cuenta cerrados.'}), 400

    cargo = Cargo.query.get_or_404(cargo_id)
    if cargo.cuenta_id != internamiento.cuenta.id:
        return jsonify({'ok': False, 'error': 'El cargo no pertenece a esta cuenta.'}), 400

    nueva = request.form.get('cantidad', type=int)
    if nueva is None or nueva < 1 or nueva > 9999:
        return jsonify({'ok': False, 'error': 'La cantidad debe ser un entero entre 1 y 9999.'}), 400

    anterior = cargo.cantidad
    if nueva == anterior:
        cuenta = internamiento.cuenta
        return jsonify({
            'ok': True,
            'cargo': {'id': cargo.id, 'cantidad': cargo.cantidad,
                      'subtotal': float(cargo.subtotal)},
            'totales': {
                'subtotal_pagable': float(cuenta.subtotal_pagable),
                'total_cortesia': float(cuenta.total_cortesia),
                'descuento_monto': float(cuenta.descuento_monto),
                'total': float(cuenta.total),
            },
        })

    delta = nueva - anterior  # >0 = se consume más; <0 = se devuelve
    producto = cargo.producto
    if producto and producto.controla_stock:
        # Movimiento firmado: negativo sale, positivo regresa (igual que crear/eliminar).
        mov = StockMovimiento(
            producto_id=producto.id,
            tipo='ajuste',
            cantidad=-delta,
            referencia=f'Ajuste cantidad cargo {internamiento_id[:8]}',
            created_by=current_user.id,
        )
        db.session.add(mov)

    cargo.cantidad = nueva
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='UPDATE',
        table_name='cargos',
        record_id=cargo.id,
        old_values={'cantidad': anterior},
        new_values={'cantidad': nueva, 'descripcion': cargo.descripcion},
        ip_address=request.remote_addr,
    ))
    db.session.commit()

    cuenta = internamiento.cuenta
    return jsonify({
        'ok': True,
        'cargo': {'id': cargo.id, 'cantidad': cargo.cantidad,
                  'subtotal': float(cargo.subtotal)},
        'totales': {
            'subtotal_pagable': float(cuenta.subtotal_pagable),
            'total_cortesia': float(cuenta.total_cortesia),
            'descuento_monto': float(cuenta.descuento_monto),
            'total': float(cuenta.total),
        },
    })


@internamientos_bp.route('/<internamiento_id>/cargos/<cargo_id>/cortesia', methods=['POST'])
@login_required
@permission_required('apply_discount')
def toggle_cortesia(internamiento_id, cargo_id):
    """Marca/desmarca un cargo como cortesía del hospital. El cargo NO se borra:
    queda en la cuenta para no distorsionar las estadísticas de utilización,
    pero deja de sumar al total a cobrar y aparece desglosado en el PDF."""
    internamiento = Internamiento.query.get_or_404(internamiento_id)
    if not internamiento.cuenta or internamiento.cuenta.estado != 'abierta':
        flash('No se pueden modificar cortesías en una cuenta cerrada.', 'warning')
        return redirect(url_for('internamientos.detalle_internamiento',
                                internamiento_id=internamiento_id))

    cargo = Cargo.query.get_or_404(cargo_id)
    if cargo.cuenta_id != internamiento.cuenta.id:
        abort(404)

    nuevo_estado = not cargo.cortesia
    motivo = (request.form.get('cortesia_motivo') or '').strip() or None

    cargo.cortesia = nuevo_estado
    cargo.cortesia_motivo = motivo if nuevo_estado else None

    db.session.add(AuditLog(
        user_id=current_user.id,
        action='UPDATE',
        table_name='cargos',
        record_id=cargo.id,
        new_values={'cortesia': nuevo_estado, 'cortesia_motivo': motivo,
                    'descripcion': cargo.descripcion},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    flash(f'"{cargo.descripcion[:40]}" marcado como cortesía.' if nuevo_estado
          else f'"{cargo.descripcion[:40]}" ya no es cortesía.', 'success')
    return redirect(url_for('internamientos.detalle_internamiento',
                            internamiento_id=internamiento_id))


@internamientos_bp.route('/<internamiento_id>/cuenta/descuento', methods=['POST'])
@login_required
@permission_required('apply_discount')
def aplicar_descuento(internamiento_id):
    """Aplica/actualiza el descuento porcentual de la cuenta. Se aplica solo sobre
    el subtotal pagable (cargos NO cortesía). 0 = sin descuento."""
    from decimal import Decimal, InvalidOperation
    internamiento = Internamiento.query.get_or_404(internamiento_id)
    cuenta = internamiento.cuenta
    if not cuenta or cuenta.estado != 'abierta':
        flash('Solo se puede aplicar descuento en cuentas abiertas.', 'warning')
        return redirect(url_for('internamientos.detalle_internamiento',
                                internamiento_id=internamiento_id))

    raw_pct = (request.form.get('descuento_pct') or '0').strip().replace(',', '.')
    motivo  = (request.form.get('descuento_motivo') or '').strip() or None
    try:
        pct = Decimal(raw_pct)
    except (InvalidOperation, ValueError):
        flash('Porcentaje inválido.', 'error')
        return redirect(url_for('internamientos.detalle_internamiento',
                                internamiento_id=internamiento_id))
    if pct < 0 or pct > 100:
        flash('El porcentaje debe estar entre 0 y 100.', 'error')
        return redirect(url_for('internamientos.detalle_internamiento',
                                internamiento_id=internamiento_id))

    cuenta.descuento_pct    = pct
    cuenta.descuento_motivo = motivo if pct > 0 else None

    db.session.add(AuditLog(
        user_id=current_user.id,
        action='UPDATE',
        table_name='cuentas',
        record_id=cuenta.id,
        new_values={'descuento_pct': float(pct), 'descuento_motivo': motivo},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    if pct > 0:
        flash(f'Descuento del {pct}% aplicado.', 'success')
    else:
        flash('Descuento removido.', 'success')
    return redirect(url_for('internamientos.detalle_internamiento',
                            internamiento_id=internamiento_id))


@internamientos_bp.route('/<internamiento_id>/cuenta/notas', methods=['POST'])
@login_required
@permission_required('generate_bill')
def cuenta_notas(internamiento_id):
    """Guarda las notas/observaciones de la cuenta (aparecen en el detalle y en el PDF)."""
    internamiento = Internamiento.query.get_or_404(internamiento_id)
    cuenta = internamiento.cuenta
    if not cuenta:
        flash('Este internamiento no tiene cuenta asociada.', 'warning')
        return redirect(url_for('internamientos.detalle_internamiento',
                                internamiento_id=internamiento_id))
    notas = (request.form.get('notas') or '').strip()
    cuenta.notas = notas or None
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='UPDATE',
        table_name='cuentas',
        record_id=cuenta.id,
        new_values={'notas_len': len(notas)},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    flash('Notas de la cuenta actualizadas.', 'success')
    return redirect(url_for('internamientos.detalle_internamiento',
                            internamiento_id=internamiento_id))


@internamientos_bp.route('/<internamiento_id>/cuenta/pdf')
@login_required
@permission_required('generate_bill')
def cuenta_pdf(internamiento_id):
    internamiento = Internamiento.query.get_or_404(internamiento_id)
    cuenta = internamiento.cuenta
    if not cuenta:
        flash('Este internamiento no tiene cuenta asociada.', 'warning')
        return redirect(url_for('internamientos.detalle_internamiento',
                                internamiento_id=internamiento_id))

    expediente = getattr(internamiento, 'expediente', None)
    doc_medico = internamiento.medico.nombre_completo if internamiento.medico else None

    db.session.add(AuditLog(
        user_id=current_user.id,
        action='PRINT',
        table_name='cuentas',
        record_id=cuenta.id,
        new_values={'estado': cuenta.estado, 'total': float(cuenta.total)},
        ip_address=request.remote_addr,
    ))
    db.session.commit()

    return pdf_response(
        'internamientos/cuenta_pdf.html',
        f'cuenta_{internamiento_id[:8]}.pdf',
        internamiento=internamiento,
        cuenta=cuenta,
        cargos=cuenta.cargos,
        patient=internamiento.patient,
        expediente=expediente,
        doc_medico=doc_medico,
        fecha_impresion=datetime.now(TZ_LOCAL),
    )


@internamientos_bp.route('/<internamiento_id>/cuenta/pagar', methods=['POST'])
@login_required
@permission_required('generate_bill')
def pagar_cuenta(internamiento_id):
    internamiento = Internamiento.query.get_or_404(internamiento_id)
    cuenta = internamiento.cuenta

    if not cuenta:
        flash('Este internamiento no tiene cuenta asociada.', 'warning')
        return redirect(url_for('internamientos.detalle_internamiento',
                                internamiento_id=internamiento_id))

    if cuenta.estado == 'pagada':
        flash('Esta cuenta ya fue cobrada.', 'warning')
        return redirect(url_for('internamientos.detalle_internamiento',
                                internamiento_id=internamiento_id))

    if cuenta.estado == 'abierta':
        flash('Debes cerrar el internamiento primero.', 'warning')
        return redirect(url_for('internamientos.detalle_internamiento',
                                internamiento_id=internamiento_id))

    form = PagoForm()
    if form.validate_on_submit():
        cuenta.estado          = 'pagada'
        cuenta.fecha_pago      = form.fecha_pago.data
        cuenta.metodo_pago     = form.metodo_pago.data
        cuenta.referencia_pago = form.referencia_pago.data or None
        cuenta.cobrado_por_id  = current_user.id
        cuenta.updated_at      = datetime.now(timezone.utc)

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='UPDATE',
            table_name='cuentas',
            record_id=cuenta.id,
            new_values={'estado': 'pagada', 'metodo': form.metodo_pago.data},
            ip_address=request.remote_addr,
        ))
        db.session.commit()

        flash('Pago registrado correctamente.', 'success')
    else:
        for field, errors in form.errors.items():
            for err in errors:
                flash(f'{err}', 'danger')

    return redirect(url_for('internamientos.detalle_internamiento',
                            internamiento_id=internamiento_id))


# ── Eliminar internamiento (solo admin) ──────────────────────────────────────

@internamientos_bp.route('/<internamiento_id>/eliminar', methods=['POST'])
@login_required
def eliminar_internamiento(internamiento_id):
    if not current_user.has_role('admin'):
        abort(403)

    internamiento = Internamiento.query.get_or_404(internamiento_id)
    paciente_nombre = internamiento.patient.nombre_completo

    # Borrar hijos del expediente
    expediente = internamiento.expediente
    if expediente:
        for model in [Consentimiento, INEUpload, HistoriaClinica, NotaIngreso,
                      NotaEvolucion, OrdenMedica, NotaPreanestesica, NotaPrequirurgica,
                      ChecklistQuirurgico, NotaPostquirurgica, OtroDocumento,
                      NotaEgreso, RegEnfQuirofano]:
            model.query.filter_by(expediente_id=expediente.id).delete()
        db.session.delete(expediente)

    # Borrar solicitudes
    SolicitudMedicamento.query.filter_by(internamiento_id=internamiento_id).delete()

    # Borrar cargos y cuenta
    cuenta = internamiento.cuenta
    if cuenta:
        Cargo.query.filter_by(cuenta_id=cuenta.id).delete()
        db.session.delete(cuenta)

    db.session.add(AuditLog(
        user_id=current_user.id,
        action='DELETE',
        table_name='internamientos',
        record_id=internamiento_id,
        old_values={'paciente': paciente_nombre},
        new_values={'eliminado': True},
        ip_address=request.remote_addr,
    ))

    db.session.delete(internamiento)
    db.session.commit()

    flash(f'Internamiento de {paciente_nombre} eliminado permanentemente.', 'warning')
    return redirect(url_for('internamientos.list_internamientos'))
