import csv
import os
from datetime import datetime, timezone
from flask import (Blueprint, render_template, redirect, url_for,
                   flash, request, abort, current_app, jsonify)
from flask_login import login_required, current_user
from flask_wtf import FlaskForm
from wtforms import StringField, SelectField, DecimalField, BooleanField, TextAreaField, IntegerField
from wtforms.validators import DataRequired, Optional, NumberRange, Length

from app import db
from app.models.inventario import Producto, StockMovimiento
from app.models.audit import AuditLog
from app.utils.decorators import permission_required

inventario_bp = Blueprint('inventario', __name__, url_prefix='/inventario')

FAMILIAS = Producto.FAMILIAS

PREFIJOS_CODIGO = {
    'MATERIAL':    'MA',
    'FARMACIA':    'ME',
    'HOSPITAL':    'SV',
    'BULTO':       'BL',
    'LABORATORIO': 'LB',
    'EQUIPO':      'EQ',
    'OTRO':        'OT',
}


def next_available_code(familia):
    """Devuelve el primer código libre del patrón <prefijo>### para la familia.
    Ej.: si SV001..SV007 y SV009 están en uso, devuelve 'SV008'.
    Códigos especiales fuera del patrón (ej. 'SV-LUI') se ignoran."""
    prefijo = PREFIJOS_CODIGO.get(familia)
    if not prefijo:
        return None
    rows = Producto.query.with_entities(Producto.codigo)\
        .filter(Producto.codigo.like(f'{prefijo}%')).all()
    usados = set()
    for (codigo,) in rows:
        if codigo and len(codigo) == 5 and codigo.startswith(prefijo) and codigo[2:].isdigit():
            usados.add(int(codigo[2:]))
    n = 1
    while n in usados:
        n += 1
    return f'{prefijo}{n:03d}'


class ProductoForm(FlaskForm):
    codigo = StringField('Código', validators=[Optional(), Length(max=30)])
    asignar_codigo_auto = BooleanField('Asignar código automáticamente')
    nombre = StringField('Nombre / Descripción', validators=[DataRequired(), Length(max=300)])
    familia = SelectField('Familia', choices=FAMILIAS, validators=[DataRequired()])
    unidad = StringField('Unidad', validators=[Optional(), Length(max=30)],
                         render_kw={'placeholder': 'pieza, frasco, ml...'})
    precio_venta = DecimalField('Precio de venta ($)', places=2,
                                validators=[Optional(), NumberRange(min=0)], default=0)
    controla_stock = BooleanField('Controla stock (inventario físico)')
    notas = TextAreaField('Notas', validators=[Optional()])


class EntradaStockForm(FlaskForm):
    cantidad = IntegerField('Cantidad', validators=[DataRequired(), NumberRange(min=1)])
    referencia = StringField('Referencia / Nota', validators=[Optional(), Length(max=200)])


class AjusteStockForm(FlaskForm):
    cantidad = IntegerField('Cantidad (positivo = suma, negativo = resta)',
                            validators=[DataRequired()])
    referencia = StringField('Motivo del ajuste', validators=[Optional(), Length(max=200)])


# ── Lista ──────────────────────────────────────────────────────────────────
@inventario_bp.route('/')
@login_required
@permission_required('view_catalog')
def list_productos():
    q = request.args.get('q', '').strip()
    familia = request.args.get('familia', '')
    solo_activos = request.args.get('activos', '1')
    page = request.args.get('page', 1, type=int)

    query = Producto.query

    if q:
        like = f'%{q}%'
        query = query.filter(
            db.or_(
                Producto.nombre.ilike(like),
                Producto.codigo.ilike(like),
            )
        )
    if familia:
        query = query.filter(Producto.familia == familia)
    if solo_activos == '1':
        query = query.filter(Producto.activo == True)  # noqa: E712

    productos = query.order_by(Producto.familia, Producto.nombre).paginate(
        page=page, per_page=50, error_out=False
    )
    familias = FAMILIAS
    return render_template('inventario/list.html',
                           productos=productos, q=q,
                           familia_sel=familia, solo_activos=solo_activos,
                           familias=familias)


# ── Nuevo ──────────────────────────────────────────────────────────────────
@inventario_bp.route('/nuevo', methods=['GET', 'POST'])
@login_required
@permission_required('edit_catalog')
def nuevo_producto():
    form = ProductoForm()
    if form.validate_on_submit():
        codigo_final = (form.codigo.data or '').strip() or None

        if form.asignar_codigo_auto.data:
            codigo_auto = next_available_code(form.familia.data)
            if codigo_auto:
                codigo_final = codigo_auto
            else:
                flash('No se pudo generar código automático para esta familia.', 'warning')

        if codigo_final:
            existing = Producto.query.filter_by(codigo=codigo_final).first()
            if existing:
                flash(f'El código "{codigo_final}" ya está registrado.', 'danger')
                return render_template('inventario/form.html', form=form, title='Nuevo producto')

        producto = Producto(
            codigo=codigo_final,
            nombre=form.nombre.data.strip(),
            familia=form.familia.data,
            unidad=form.unidad.data.strip() or None,
            precio_venta=form.precio_venta.data or 0,
            controla_stock=form.controla_stock.data,
            notas=form.notas.data or None,
            created_by=current_user.id,
        )
        db.session.add(producto)
        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='productos',
            record_id=producto.id,
            new_values={'nombre': producto.nombre, 'familia': producto.familia},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
        flash(f'Producto "{producto.nombre}" registrado.', 'success')
        return redirect(url_for('inventario.detalle_producto', producto_id=producto.id))

    return render_template('inventario/form.html', form=form, title='Nuevo producto')


# ── API: siguiente código disponible ──────────────────────────────────────
@inventario_bp.route('/api/siguiente-codigo')
@login_required
@permission_required('edit_catalog')
def api_siguiente_codigo():
    familia = request.args.get('familia', '').strip()
    codigo = next_available_code(familia) if familia else None
    return jsonify({'familia': familia, 'codigo': codigo})


# ── Detalle ────────────────────────────────────────────────────────────────
@inventario_bp.route('/<producto_id>')
@login_required
@permission_required('view_catalog')
def detalle_producto(producto_id):
    producto = Producto.query.get_or_404(producto_id)
    entrada_form = EntradaStockForm()
    ajuste_form = AjusteStockForm()
    movimientos = StockMovimiento.query.filter_by(producto_id=producto.id)\
        .order_by(StockMovimiento.created_at.desc()).limit(50).all()
    return render_template('inventario/detail.html',
                           producto=producto,
                           entrada_form=entrada_form,
                           ajuste_form=ajuste_form,
                           movimientos=movimientos)


# ── Editar ─────────────────────────────────────────────────────────────────
@inventario_bp.route('/<producto_id>/editar', methods=['GET', 'POST'])
@login_required
@permission_required('edit_catalog')
def editar_producto(producto_id):
    producto = Producto.query.get_or_404(producto_id)
    form = ProductoForm(obj=producto)

    if form.validate_on_submit():
        nuevo_codigo = form.codigo.data.strip() or None
        if nuevo_codigo and nuevo_codigo != producto.codigo:
            existing = Producto.query.filter_by(codigo=nuevo_codigo).first()
            if existing:
                flash(f'El código "{nuevo_codigo}" ya está en uso.', 'danger')
                return render_template('inventario/form.html', form=form,
                                       producto=producto, title='Editar producto')

        producto.codigo = nuevo_codigo
        producto.nombre = form.nombre.data.strip()
        producto.familia = form.familia.data
        producto.unidad = form.unidad.data.strip() or None
        producto.precio_venta = form.precio_venta.data or 0
        producto.controla_stock = form.controla_stock.data
        producto.notas = form.notas.data or None
        producto.updated_at = datetime.now(timezone.utc)

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='UPDATE',
            table_name='productos',
            record_id=producto.id,
            new_values={'nombre': producto.nombre, 'precio_venta': str(producto.precio_venta)},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
        flash('Producto actualizado.', 'success')
        return redirect(url_for('inventario.detalle_producto', producto_id=producto.id))

    return render_template('inventario/form.html', form=form,
                           producto=producto, title='Editar producto')


# ── Entrada de stock ───────────────────────────────────────────────────────
@inventario_bp.route('/<producto_id>/entrada', methods=['POST'])
@login_required
@permission_required('manage_stock')
def registrar_entrada(producto_id):
    producto = Producto.query.get_or_404(producto_id)
    if not producto.controla_stock:
        flash('Este producto no controla stock.', 'warning')
        return redirect(url_for('inventario.detalle_producto', producto_id=producto.id))

    form = EntradaStockForm()
    if form.validate_on_submit():
        mov = StockMovimiento(
            producto_id=producto.id,
            tipo='entrada',
            cantidad=form.cantidad.data,
            referencia=form.referencia.data or None,
            created_by=current_user.id,
        )
        db.session.add(mov)
        db.session.flush()          # poblar mov.id antes del audit
        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='stock_movimientos',
            record_id=str(mov.id),
            new_values={'producto_id': mov.producto_id, 'tipo': mov.tipo, 'cantidad': mov.cantidad},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
        flash(f'Entrada de {form.cantidad.data} unidad(es) registrada.', 'success')
    else:
        flash('Error en el formulario de entrada.', 'danger')

    return redirect(url_for('inventario.detalle_producto', producto_id=producto.id))


# ── Ajuste de stock ────────────────────────────────────────────────────────
@inventario_bp.route('/<producto_id>/ajuste', methods=['POST'])
@login_required
@permission_required('manage_stock')
def ajuste_stock(producto_id):
    producto = Producto.query.get_or_404(producto_id)
    if not producto.controla_stock:
        flash('Este producto no controla stock.', 'warning')
        return redirect(url_for('inventario.detalle_producto', producto_id=producto.id))

    form = AjusteStockForm()
    if form.validate_on_submit():
        mov = StockMovimiento(
            producto_id=producto.id,
            tipo='ajuste',
            cantidad=form.cantidad.data,
            referencia=form.referencia.data or None,
            created_by=current_user.id,
        )
        db.session.add(mov)
        db.session.flush()          # poblar mov.id antes del audit
        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='stock_movimientos',
            record_id=str(mov.id),
            new_values={'producto_id': mov.producto_id, 'tipo': mov.tipo, 'cantidad': mov.cantidad},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
        flash(f'Ajuste de {form.cantidad.data:+d} unidad(es) aplicado.', 'success')
    else:
        flash('Error en el formulario de ajuste.', 'danger')

    return redirect(url_for('inventario.detalle_producto', producto_id=producto.id))


# ── Activar / Desactivar ───────────────────────────────────────────────────
@inventario_bp.route('/<producto_id>/toggle', methods=['POST'])
@login_required
@permission_required('edit_catalog')
def toggle_producto(producto_id):
    producto = Producto.query.get_or_404(producto_id)
    producto.activo = not producto.activo
    db.session.commit()
    estado = 'activado' if producto.activo else 'desactivado'
    flash(f'Producto {estado}.', 'success')
    return redirect(url_for('inventario.detalle_producto', producto_id=producto.id))


# ── Importar CSV ───────────────────────────────────────────────────────────
@inventario_bp.route('/importar', methods=['POST'])
@login_required
@permission_required('manage_stock')
def importar_csv():
    csv_path = os.path.join(current_app.root_path, '..', 'Inventario2024.csv')
    csv_path = os.path.normpath(csv_path)

    if not os.path.exists(csv_path):
        flash('No se encontró el archivo Inventario2024.csv.', 'danger')
        return redirect(url_for('inventario.list_productos'))

    creados = 0
    saltados = 0

    with open(csv_path, encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        for row in reader:
            familia_raw = (row.get('Familia') or '').strip()
            descripcion = (row.get('Descripción') or '').strip()
            codigo_raw = (row.get('Código') or '').strip() or None

            if not descripcion:
                continue

            # Normalizar familia
            familia_map = {
                'material / insumo': 'MATERIAL',
                'material':          'MATERIAL',
                'medicamento':       'FARMACIA',
                'farmacia':          'FARMACIA',
                'servicio hospitalario': 'HOSPITAL',
                'hospital':          'HOSPITAL',
                'bulto / paquete':   'BULTO',
                'bulto':             'BULTO',
                'laboratorial':      'LABORATORIO',
                'laboratorio':       'LABORATORIO',
                'equipo':            'EQUIPO',
            }
            familia = familia_map.get(familia_raw.lower(), 'OTRO')
            controla_stock = familia in ('MATERIAL', 'FARMACIA', 'BULTO')

            # Buscar duplicado por código o nombre
            if codigo_raw:
                existing = Producto.query.filter_by(codigo=codigo_raw).first()
            else:
                existing = Producto.query.filter(
                    Producto.nombre.ilike(descripcion)
                ).first()

            if existing:
                saltados += 1
                continue

            producto = Producto(
                codigo=codigo_raw,
                nombre=descripcion,
                familia=familia,
                controla_stock=controla_stock,
                created_by=current_user.id,
            )
            db.session.add(producto)
            creados += 1

    db.session.commit()
    flash(f'Importación completada: {creados} productos creados, {saltados} ya existían.', 'success')
    return redirect(url_for('inventario.list_productos'))
