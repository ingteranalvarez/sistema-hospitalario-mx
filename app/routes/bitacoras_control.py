"""
Bitácoras de Control Operativo — Sistema Hospitalario MX
Módulo /bitacoras/control/ — cloración, temperatura, plagas, calibración, genérica.
Separado de las bitácoras de enfermería (/bitacoras/).
"""
import calendar
import json
import os
import re
import uuid
from datetime import datetime, date, timedelta
from io import BytesIO

from flask import (Blueprint, render_template, redirect, url_for,
                   flash, request, abort, current_app, send_file)
import bcrypt
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename

from app import db, TZ_LOCAL
from app.models.mantenimiento import (
    PlanMantenimiento, RegistroMantenimiento,
    BitacoraCloracion, BitacoraGenerica,
    BitacoraTemperatura, BitacoraPlagas, BitacoraCalibración,
    BitacoraFaunaNociva, FotoFaunaNociva,
    BitacoraGenerador, FotoBitacoraGenerador, ITEMS_GENERADOR,
    SISTEMAS_AGUA, RANGOS_CLORO, EQUIPOS_TEMPERATURA,
)
from app.models.user import User
from app.models.audit import AuditLog
from app.models.mantenimiento import area_temp_meta, AREA_TEMP_META
from app.utils.decorators import permission_required, fill_or_manage_mant
from app.utils.images import comprimir_imagen
from app.utils.temp_chart import build_temp_svg, parse_rango as _parse_rango

ctrl_bp = Blueprint('ctrl_bitacoras', __name__, url_prefix='/bitacoras/control')

_EXCEL_EXTS = {'xls', 'xlsx'}
_FOTO_EXTS = {'jpg', 'jpeg', 'png', 'webp', 'heic', 'heif'}


def _now():
    return datetime.now(TZ_LOCAL).replace(tzinfo=None)


def _verificar_pin(user, pin):
    if not user.pin_firma or not pin:
        return False
    return bcrypt.checkpw(pin.encode('utf-8'), user.pin_firma.encode('utf-8'))


def _registrar_aprobacion(reg, rol):
    """Separación de funciones en la doble aprobación jefe/RS de bitácoras.

    El rol de firma se valida contra los PERMISOS del usuario real, no se
    confía en el valor del form (antes cualquiera con manage_mantenimiento
    podía firmar como Responsable Sanitario). El jefe de mantenimiento puede
    validar registros que él mismo capturó; el Responsable Sanitario no puede
    aprobar su propio registro y nadie puede poner ambas firmas. Devuelve
    (ok, mensaje, categoria); aborta 403 si el usuario no tiene el permiso del
    rol que intenta firmar."""
    perm = {'jefe': 'aprobar_jefe_mant', 'rs': 'aprobar_sanitario'}.get(rol)
    if perm is None:
        return False, 'Rol de aprobación inválido.', 'danger'
    if not current_user.has_permission(perm):
        abort(403)
    if rol == 'jefe':
        if reg.aprobado_jefe:
            return False, 'La aprobación del Jefe de Mantenimiento ya está registrada.', 'warning'
        if getattr(reg, 'aprobacion_rs_id', None) == current_user.id:
            return False, 'La misma persona no puede poner ambas firmas.', 'warning'
        reg.aprobado_jefe = True
        reg.aprobacion_jefe_id = current_user.id
    else:  # 'rs'
        creador_id = getattr(reg, 'realizado_por_id', None) or getattr(reg, 'inspector_id', None)
        if creador_id == current_user.id:
            return False, 'El Responsable Sanitario no puede aprobar su propio registro.', 'warning'
        if reg.aprobado_rs:
            return False, 'La aprobación del Responsable Sanitario ya está registrada.', 'warning'
        if getattr(reg, 'aprobacion_jefe_id', None) == current_user.id:
            return False, 'La misma persona no puede poner ambas firmas.', 'warning'
        reg.aprobado_rs = True
        reg.aprobacion_rs_id = current_user.id
    return True, 'Aprobación registrada.', 'success'


def _excel_dir():
    d = os.path.join(current_app.static_folder, 'uploads', 'temperatura')
    os.makedirs(d, exist_ok=True)
    return d


def _allowed_excel(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in _EXCEL_EXTS


def _foto_gen_dir():
    d = os.path.join(current_app.static_folder, 'uploads', 'generador')
    os.makedirs(d, exist_ok=True)
    return d


def _allowed_foto(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in _FOTO_EXTS


def _guardar_foto_generador(reg, foto):
    """Comprime (server-side, JPEG 1600px/82) y persiste una foto del generador.
    Retorna el FotoBitacoraGenerador agregado a la sesión, o None si no es válida."""
    if not foto or not foto.filename or not _allowed_foto(foto.filename):
        return None
    data, new_ext = comprimir_imagen(foto, max_px=1600, quality=82)
    if data:
        fname = f"gen_{reg.id}_{uuid.uuid4().hex[:8]}.{new_ext}"
        with open(os.path.join(_foto_gen_dir(), fname), 'wb') as fh:
            fh.write(data)
    else:
        # Fallback: guarda el original si Pillow no pudo procesarlo
        ext = foto.filename.rsplit('.', 1)[1].lower()
        fname = f"gen_{reg.id}_{uuid.uuid4().hex[:8]}.{ext}"
        foto.seek(0)
        foto.save(os.path.join(_foto_gen_dir(), fname))
    f = FotoBitacoraGenerador(generador_id=reg.id, filename=fname)
    db.session.add(f)
    return f


def _foto_fauna_dir():
    d = os.path.join(current_app.static_folder, 'uploads', 'fauna_nociva')
    os.makedirs(d, exist_ok=True)
    return d


def _guardar_foto_fauna(reg, foto, descripcion=None):
    """Comprime (server-side, JPEG 1600px/82) y persiste una foto del reporte
    de fauna nociva. Retorna el FotoFaunaNociva agregado, o None si no es válida."""
    if not foto or not foto.filename or not _allowed_foto(foto.filename):
        return None
    data, new_ext = comprimir_imagen(foto, max_px=1600, quality=82)
    if data:
        fname = f"fauna_{reg.id}_{uuid.uuid4().hex[:8]}.{new_ext}"
        with open(os.path.join(_foto_fauna_dir(), fname), 'wb') as fh:
            fh.write(data)
    else:
        ext = foto.filename.rsplit('.', 1)[1].lower()
        fname = f"fauna_{reg.id}_{uuid.uuid4().hex[:8]}.{ext}"
        foto.seek(0)
        foto.save(os.path.join(_foto_fauna_dir(), fname))
    f = FotoFaunaNociva(fauna_id=reg.id, filename=fname,
                        descripcion=(descripcion or '').strip() or None)
    db.session.add(f)
    return f


# ── Hub principal ─────────────────────────────────────────────────────────────

@ctrl_bp.route('/')
@login_required
@fill_or_manage_mant
def hub():
    hoy = date.today()
    # Últimas 5 cloraciones
    ult_clor = BitacoraCloracion.query.order_by(BitacoraCloracion.fecha_registro.desc()).limit(5).all()
    # Últimas 5 temperaturas
    ult_temp = BitacoraTemperatura.query.order_by(BitacoraTemperatura.created_at.desc()).limit(5).all()
    # Últimas 5 plagas
    ult_plag = BitacoraPlagas.query.order_by(BitacoraPlagas.fecha.desc()).limit(5).all()
    # Últimas 5 calibraciones
    ult_cal = BitacoraCalibración.query.order_by(BitacoraCalibración.fecha.desc()).limit(5).all()
    # Últimas 5 fauna nociva
    ult_fauna = BitacoraFaunaNociva.query.order_by(BitacoraFaunaNociva.fecha.desc()).limit(5).all()
    # Últimos 5 generador
    ult_gen = BitacoraGenerador.query.order_by(BitacoraGenerador.fecha.desc()).limit(5).all()
    # Últimas 5 genéricas
    ult_generica = BitacoraGenerica.query.order_by(BitacoraGenerica.created_at.desc()).limit(5).all()
    return render_template('bitacoras_control/hub.html',
                           hoy=hoy,
                           ult_clor=ult_clor,
                           ult_temp=ult_temp,
                           ult_plag=ult_plag,
                           ult_cal=ult_cal,
                           ult_fauna=ult_fauna,
                           ult_gen=ult_gen,
                           ult_generica=ult_generica,
                           equipos_temp=dict(EQUIPOS_TEMPERATURA))


# ── Cloración ─────────────────────────────────────────────────────────────────

@ctrl_bp.route('/cloracion')
@login_required
@fill_or_manage_mant
def cloracion_hub():
    anio = request.args.get('anio', date.today().year, type=int)
    registros_c = (BitacoraCloracion.query
                   .filter_by(anio=anio)
                   .order_by(BitacoraCloracion.semana.desc())
                   .all())
    meses_con_registros = {}
    for r in registros_c:
        m = r.fecha_registro.month
        if m not in meses_con_registros:
            meses_con_registros[m] = calendar.month_name[m].capitalize()
    meses_con_registros = sorted(meses_con_registros.items())
    return render_template('bitacoras_control/cloracion_hub.html',
                           registros=registros_c, anio=anio,
                           sistemas=SISTEMAS_AGUA,
                           meses_con_registros=meses_con_registros)


@ctrl_bp.route('/cloracion/nuevo', methods=['GET', 'POST'])
@login_required
@fill_or_manage_mant
def cloracion_nuevo():
    if request.method == 'POST':
        fecha_str = request.form.get('fecha_registro', '')
        try:
            fecha = datetime.strptime(fecha_str, '%Y-%m-%d').date()
        except ValueError:
            fecha = date.today()

        semana = fecha.isocalendar()[1]
        anio   = fecha.isocalendar()[0]

        lecturas = {}
        for s in [1, 2, 3]:
            key = f's{s}'
            lecturas[key] = []
            for area in SISTEMAS_AGUA[s]['areas']:
                rango = request.form.get(f'rango_s{s}_{area.replace(" ","_")}', '')
                if rango:
                    lecturas[key].append({'area': area, 'rango': rango})

        def _int(k):
            v = request.form.get(k, '').strip()
            return int(v) if v.isdigit() else None

        reg = BitacoraCloracion(
            semana           = semana,
            anio             = anio,
            fecha_registro   = fecha,
            realizado_por_id = current_user.id,
            lecturas_json    = json.dumps(lecturas, ensure_ascii=False),
            s1_algibe1 = _int('s1_algibe1'), s1_tinaco1 = _int('s1_tinaco1'),
            s2_algibe2 = _int('s2_algibe2'), s2_tinaco2 = _int('s2_tinaco2'),
            s2_tinaco3 = _int('s2_tinaco3'),
            s3_tinaco4 = _int('s3_tinaco4'), s3_tinaco5 = _int('s3_tinaco5'),
            observaciones = request.form.get('observaciones', '').strip() or None,
        )
        db.session.add(reg)
        db.session.flush()          # poblar reg.id para los espejos de mantenimiento y el audit

        for plan in PlanMantenimiento.query.filter(
            PlanMantenimiento.bitacora_tipo == 'cloracion',
            PlanMantenimiento.activo == True,
        ).all():
            db.session.add(RegistroMantenimiento(
                id=str(uuid.uuid4()), plan_id=plan.id, area_id=plan.area_id,
                tipo='programado', bitacora_tipo='cloracion', bitacora_id=str(reg.id),
                fecha=fecha, realizado_por_id=current_user.id, estado='completado',
                observaciones=f'Bitácora cloración — Semana {semana}/{anio}.',
            ))

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='mant_cloracion',
            record_id=str(reg.id),
            new_values={'semana': semana, 'anio': anio, 'fecha': str(fecha)},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
        flash(f'Registro semana {semana}/{anio} guardado.', 'success')
        return redirect(url_for('ctrl_bitacoras.cloracion_detalle', cloracion_id=reg.id))

    hoy    = date.today()
    semana = hoy.isocalendar()[1]
    ultimo = BitacoraCloracion.query.order_by(BitacoraCloracion.fecha_registro.desc()).first()
    return render_template('bitacoras_control/cloracion_form.html',
                           hoy=hoy.strftime('%Y-%m-%d'), semana=semana,
                           sistemas=SISTEMAS_AGUA, rangos=RANGOS_CLORO, ultimo=ultimo)


@ctrl_bp.route('/cloracion/<int:cloracion_id>')
@login_required
@fill_or_manage_mant
def cloracion_detalle(cloracion_id):
    reg = BitacoraCloracion.query.get_or_404(cloracion_id)
    return render_template('bitacoras_control/cloracion_detalle.html',
                           reg=reg, sistemas=SISTEMAS_AGUA, rangos=RANGOS_CLORO)


@ctrl_bp.route('/cloracion/<int:cloracion_id>/aprobar', methods=['POST'])
@login_required
@permission_required('manage_mantenimiento')
def cloracion_aprobar(cloracion_id):
    reg = BitacoraCloracion.query.get_or_404(cloracion_id)
    rol = request.form.get('rol')
    ok, msg, cat = _registrar_aprobacion(reg, rol)
    if ok:
        if reg.aprobado_mensual:
            reg.aprobacion_fecha = _now()
        db.session.add(AuditLog(
            user_id=current_user.id,
            action='UPDATE',
            table_name='mant_cloracion',
            record_id=str(cloracion_id),
            new_values={'rol': rol},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
    flash(msg, cat)
    return redirect(url_for('ctrl_bitacoras.cloracion_detalle', cloracion_id=cloracion_id))


@ctrl_bp.route('/cloracion/<int:cloracion_id>/eliminar', methods=['POST'])
@login_required
@permission_required('manage_mantenimiento')
def cloracion_eliminar(cloracion_id):
    reg = BitacoraCloracion.query.get_or_404(cloracion_id)
    if reg.aprobado_jefe or reg.aprobado_rs:
        flash('No se puede eliminar un registro de cloración ya aprobado.', 'danger')
        return redirect(url_for('ctrl_bitacoras.cloracion_detalle', cloracion_id=cloracion_id))
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='DELETE',
        table_name='mant_cloracion',
        record_id=str(cloracion_id),
        old_values={'fecha': str(reg.fecha)},
        ip_address=request.remote_addr,
    ))
    # Eliminar registros espejo de mantenimiento vinculados
    RegistroMantenimiento.query.filter_by(
        bitacora_tipo='cloracion',
        bitacora_id=str(cloracion_id),
    ).delete()
    db.session.delete(reg)
    db.session.commit()
    flash('Registro de cloración eliminado.', 'success')
    return redirect(url_for('ctrl_bitacoras.cloracion_hub'))


@ctrl_bp.route('/cloracion/<int:cloracion_id>/pdf/<tipo>')
@login_required
@fill_or_manage_mant
def cloracion_pdf(cloracion_id, tipo):
    if tipo not in ('suministro', 'libre'):
        abort(404)
    reg = BitacoraCloracion.query.get_or_404(cloracion_id)
    from weasyprint import HTML
    html_str = render_template(f'mantenimiento/cloracion_{tipo}_pdf.html',
                               reg=reg, sistemas=SISTEMAS_AGUA, rangos=RANGOS_CLORO)
    pdf = HTML(string=html_str, base_url=request.host_url).write_pdf()
    codigo = 'MNT-PR-001-01' if tipo == 'suministro' else 'MNT-PR-001-02'
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='PRINT',
        table_name='mant_cloracion',
        record_id=str(reg.id),
        new_values={'tipo': tipo},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    return send_file(BytesIO(pdf), mimetype='application/pdf', as_attachment=True,
                     download_name=f'{codigo}_sem{reg.semana}_{reg.anio}.pdf')


@ctrl_bp.route('/cloracion/mes/<int:anio>/<int:mes>/pdf/<tipo>')
@login_required
@fill_or_manage_mant
def cloracion_pdf_mes(anio, mes, tipo):
    if tipo not in ('suministro', 'libre'):
        abort(404)
    registros = (BitacoraCloracion.query.filter_by(anio=anio)
                 .filter(BitacoraCloracion.fecha_registro >= date(anio, mes, 1),
                         BitacoraCloracion.fecha_registro <= date(anio, mes,
                             calendar.monthrange(anio, mes)[1]))
                 .order_by(BitacoraCloracion.semana).all())
    if not registros:
        flash('Sin registros para ese mes.', 'warning')
        return redirect(url_for('ctrl_bitacoras.cloracion_hub'))
    rs_mes = next((r.aprobador_rs for r in registros if r.aprobador_rs), None)
    nombre_mes = calendar.month_name[mes].capitalize()
    from weasyprint import HTML
    html_str = render_template(f'mantenimiento/cloracion_{tipo}_mes_pdf.html',
                               registros=registros, anio=anio, mes=mes,
                               nombre_mes=nombre_mes, sistemas=SISTEMAS_AGUA,
                               rangos=RANGOS_CLORO, rs_mes=rs_mes)
    pdf = HTML(string=html_str, base_url=request.host_url).write_pdf()
    codigo = 'MNT-PR-001-01' if tipo == 'suministro' else 'MNT-PR-001-02'
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='PRINT',
        table_name='mant_cloracion',
        record_id=f'{anio}-{mes}',
        new_values={'tipo': tipo, 'mensual': True},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    return send_file(BytesIO(pdf), mimetype='application/pdf', as_attachment=True,
                     download_name=f'{codigo}_{nombre_mes}_{anio}.pdf')


# ── Bitácora Genérica ─────────────────────────────────────────────────────────

@ctrl_bp.route('/generica/nueva', methods=['GET', 'POST'])
@login_required
@fill_or_manage_mant
def generica_nuevo():
    plan_id = request.args.get('plan', type=int) or request.form.get('plan_id', type=int)
    plan = PlanMantenimiento.query.get_or_404(plan_id)

    if request.method == 'POST':
        def _date(k):
            try:
                return datetime.strptime(request.form.get(k, ''), '%Y-%m-%d').date()
            except ValueError:
                return date.today()

        fecha_inicio = _date('fecha_inicio')
        fecha_fin    = _date('fecha_fin')
        accion = request.form.get('accion_correctiva') == '1'

        reg = BitacoraGenerica(
            plan_id            = plan.id,
            fecha_inicio       = fecha_inicio,
            fecha_fin          = fecha_fin,
            cuerpo             = request.form.get('cuerpo', '').strip() or None,
            accion_correctiva  = accion,
            accion_descripcion = request.form.get('accion_descripcion', '').strip() or None,
            realizado_por_id   = current_user.id,
        )
        db.session.add(reg)
        db.session.flush()

        rm = RegistroMantenimiento(
            id=str(uuid.uuid4()), plan_id=plan.id, area_id=plan.area_id,
            tipo='programado', bitacora_tipo='generica', bitacora_id=str(reg.id),
            fecha=fecha_fin, realizado_por_id=current_user.id, estado='completado',
            observaciones=f'Bitácora genérica — {plan.nombre}.',
        )
        db.session.add(rm)
        reg.registro_mant_id = rm.id
        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='mant_bitacora_generica',
            record_id=str(reg.id),
            new_values={'plan_id': plan.id, 'fecha_fin': str(fecha_fin)},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
        flash('Bitácora registrada.', 'success')
        return redirect(url_for('ctrl_bitacoras.generica_detalle', bitacora_id=reg.id))

    hoy = date.today()
    delta_map = {
        'diaria': timedelta(days=1), 'semanal': timedelta(weeks=1),
        'quincenal': timedelta(days=15), 'mensual': timedelta(days=30),
        'trimestral': timedelta(days=90), 'semestral': timedelta(days=180),
        'anual': timedelta(days=365),
    }
    delta = delta_map.get(plan.periodicidad, timedelta(days=30))
    return render_template('bitacoras_control/generica_form.html',
                           plan=plan, hoy=hoy,
                           fecha_inicio_sug=(hoy - delta + timedelta(days=1)).strftime('%Y-%m-%d'),
                           fecha_fin_sug=hoy.strftime('%Y-%m-%d'))


@ctrl_bp.route('/generica')
@login_required
@fill_or_manage_mant
def generica_hub():
    anio = request.args.get('anio', date.today().year, type=int)
    registros = (BitacoraGenerica.query
                 .filter(db.extract('year', BitacoraGenerica.fecha_fin) == anio)
                 .order_by(BitacoraGenerica.fecha_fin.desc(),
                           BitacoraGenerica.created_at.desc())
                 .all())
    return render_template('bitacoras_control/generica_hub.html',
                           registros=registros, anio=anio)


@ctrl_bp.route('/generica/<int:bitacora_id>')
@login_required
@fill_or_manage_mant
def generica_detalle(bitacora_id):
    reg = BitacoraGenerica.query.get_or_404(bitacora_id)
    return render_template('bitacoras_control/generica_detalle.html', reg=reg)


# ── Temperatura ───────────────────────────────────────────────────────────────

def _parse_excel_temperatura(filepath):
    """Extrae estadísticas del sheet 'Resumen' de archivos RC-5/GSP-6G."""
    ext = filepath.rsplit('.', 1)[1].lower()
    rows = []
    if ext == 'xls':
        import xlrd
        wb = xlrd.open_workbook(filepath)
        sh = wb.sheet_by_name('Resumen') if 'Resumen' in wb.sheet_names() else wb.sheet_by_index(0)
        for i in range(sh.nrows):
            rows.append([str(sh.cell_value(i, j)).strip() for j in range(sh.ncols)])
    else:
        import openpyxl
        wb = openpyxl.load_workbook(filepath, data_only=True)
        sh = wb['Resumen'] if 'Resumen' in wb.sheetnames else wb.worksheets[0]
        for row in sh.iter_rows(values_only=True):
            rows.append([str(v).strip() if v is not None else '' for v in row])

    def _float(s):
        m = re.search(r'-?\d+\.?\d*', str(s))
        return float(m.group()) if m else None

    result = {
        'modelo': None, 'serial': None,
        'temp_max': None, 'temp_min': None, 'temp_avg': None,
        'hum_max': None, 'hum_min': None, 'hum_avg': None,
        'tiene_humedad': False,
    }
    for row in rows:
        if not row:
            continue
        c0 = row[0] if len(row) > 0 else ''
        c1 = row[1] if len(row) > 1 else ''
        c5 = row[5] if len(row) > 5 else ''

        if c0 == 'Modelo':
            result['modelo'] = c1
        elif c0 == 'S/N':
            result['serial'] = c1
        elif 'Máximo(Temperatura)' in c0:
            result['temp_max'] = _float(c1)
            result['temp_min'] = _float(c5)
        elif 'Promedio(Temperatura)' in c0:
            result['temp_avg'] = _float(c1)
        elif 'Máximo(Humedad)' in c0 and c1 not in ('N/A', ''):
            result['hum_max'] = _float(c1)
            result['hum_min'] = _float(c5)
            result['tiene_humedad'] = True
        elif 'Promedio(Humedad)' in c0 and c1 not in ('N/A', ''):
            result['hum_avg'] = _float(c1)

    return result


def _to_float(v):
    if v is None or v == '':
        return None
    try:
        return float(str(v).replace(',', '.').strip())
    except (ValueError, TypeError):
        m = re.search(r'-?\d+\.?\d*', str(v))
        return float(m.group()) if m else None


def _parse_dt(v):
    if isinstance(v, datetime):
        return v
    s = str(v).strip()
    for fmt in ('%d-%m-%Y %H:%M:%S', '%Y-%m-%d %H:%M:%S', '%d/%m/%Y %H:%M:%S',
                '%Y/%m/%d %H:%M:%S', '%d-%m-%Y %H:%M', '%m/%d/%Y %H:%M:%S'):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _parse_temperatura_series(filepath):
    """Parsea archivos Elitech 'Data Report' (RC-5 / GSP-6G): hoja 'Table' con
    encabezado 'Device Information' + tabla de serie 'No. | Time | Temp℃ | [Humi%RH]'.
    Devuelve {'modelo','serial','tiene_humedad','series':[(datetime,temp,hum)]}.
    La fila de encabezado de la serie se localiza por keyword (varía entre modelos)."""
    ext = filepath.rsplit('.', 1)[1].lower()
    rows = []
    if ext == 'xls':
        import xlrd
        wb = xlrd.open_workbook(filepath)
        sh = wb.sheet_by_name('Table') if 'Table' in wb.sheet_names() else wb.sheet_by_index(0)
        for i in range(sh.nrows):
            row = []
            for j in range(sh.ncols):
                val = sh.cell_value(i, j)
                # Celdas tipadas como fecha vienen como serial de Excel (float): convertir
                if sh.cell_type(i, j) == xlrd.XL_CELL_DATE:
                    try:
                        val = datetime(*xlrd.xldate_as_tuple(val, wb.datemode))
                    except Exception:
                        pass
                row.append(val)
            rows.append(row)
    else:
        import openpyxl
        wb = openpyxl.load_workbook(filepath, data_only=True, read_only=True)
        sh = wb['Table'] if 'Table' in wb.sheetnames else wb.worksheets[0]
        for row in sh.iter_rows(values_only=True):
            rows.append(list(row))
        wb.close()

    def cell(r, j):
        return r[j] if r and len(r) > j and r[j] is not None else ''

    modelo = serial = None
    hdr_idx = idx_time = idx_temp = idx_hum = None
    for i, r in enumerate(rows):
        c0 = str(cell(r, 0)).strip()
        if c0 == 'Model' and not modelo:
            modelo = str(cell(r, 1)).strip()
        elif c0 in ('S/N', 'SN', 'Serial') and not serial:
            serial = str(cell(r, 1)).strip()
        if hdr_idx is None:
            labels = [str(cell(r, j)).strip().lower() for j in range(len(r))]
            # Candidatos locales: solo aceptamos la fila como encabezado de la serie
            # si tiene a la vez columna Time exacta y columna de temperatura. Evita el
            # falso positivo de la fila "Start Time | ... | Temperature Unit | ℃".
            ct = ctemp = chum = None
            for j, lab in enumerate(labels):
                if lab == 'time' or lab == 'tiempo' or lab.startswith('time '):
                    ct = j
                elif lab.startswith('temp') or lab == '℃' or '℃' in lab:
                    ctemp = j
                elif 'humi' in lab or '%rh' in lab or 'humedad' in lab:
                    chum = j
            # Confirmar que es la cabecera real de la serie: debe tener columna índice
            # ('No.') o una unidad explícita (℃ / %RH). Evita filas de metadatos.
            has_index = any(l in ('no.', 'no', '#', 'index', 'no .') for l in labels)
            has_unit = any(('℃' in l) or ('%rh' in l) for l in labels)
            if ct is not None and ctemp is not None and (has_index or has_unit):
                idx_time, idx_temp, idx_hum = ct, ctemp, chum
                hdr_idx = i

    series = []
    if hdr_idx is not None:
        for r in rows[hdr_idx + 1:]:
            tv = cell(r, idx_time)
            if tv in ('', None):
                continue
            dt = _parse_dt(tv)
            temp = _to_float(cell(r, idx_temp))
            if dt is None or temp is None:
                continue
            hum = _to_float(cell(r, idx_hum)) if idx_hum is not None else None
            series.append((dt, temp, hum))

    return {
        'modelo': modelo, 'serial': serial,
        'tiene_humedad': any(h is not None for (_d, _t, h) in series),
        'series': series,
    }


def _stats(vals):
    vals = [v for v in vals if v is not None]
    if not vals:
        return (None, None, None)
    return (round(max(vals), 1), round(min(vals), 1), round(sum(vals) / len(vals), 1))


@ctrl_bp.route('/temperatura')
@login_required
@fill_or_manage_mant
def temperatura_hub():
    anio = request.args.get('anio', date.today().year, type=int)
    registros = (BitacoraTemperatura.query
                 .filter_by(anio=anio)
                 .order_by(BitacoraTemperatura.mes.desc(), BitacoraTemperatura.created_at.desc())
                 .all())
    return render_template('bitacoras_control/temperatura_hub.html',
                           registros=registros, anio=anio,
                           equipos=dict(EQUIPOS_TEMPERATURA))


@ctrl_bp.route('/temperatura/nueva', methods=['GET', 'POST'])
@login_required
@fill_or_manage_mant
def temperatura_nuevo():
    if request.method == 'POST':
        mes  = request.form.get('mes', type=int) or date.today().month
        anio = request.form.get('anio', type=int) or date.today().year
        equipo_tipo = request.form.get('equipo_tipo', '').strip()
        meta = area_temp_meta(equipo_tipo)

        # Aviso (no bloqueante) si ya existe un reporte del mismo equipo y periodo
        dup = BitacoraTemperatura.query.filter_by(
            mes=mes, anio=anio, equipo_tipo=equipo_tipo).first()
        if dup:
            flash(f'Ojo: ya existía un reporte de {dup.equipo_label} para {mes:02d}/{anio} '
                  f'(registro #{dup.id}). Ahora hay dos para el mismo periodo.', 'warning')

        # Fecha de realización del reporte (editable; a veces sale unos días tarde)
        fecha_reporte = _now().date()
        fr = request.form.get('fecha_reporte', '').strip()
        if fr:
            try:
                fecha_reporte = datetime.strptime(fr, '%Y-%m-%d').date()
            except ValueError:
                pass

        # Referencias y clave (default por área, editables)
        ref_temp    = request.form.get('ref_temp', '').strip() or meta['ref_temp']
        ref_humedad = request.form.get('ref_humedad', '').strip() or (meta['ref_humedad'] or '')

        # Subir y parsear el archivo crudo del termómetro (serie de tiempo completa)
        archivo_nombre = None
        parsed = {'modelo': None, 'serial': None, 'tiene_humedad': False, 'series': []}
        archivo = request.files.get('archivo_excel')
        if archivo and archivo.filename and _allowed_excel(archivo.filename):
            ext = archivo.filename.rsplit('.', 1)[1].lower()
            filename = secure_filename(
                f'temp_{equipo_tipo}_{anio}_{mes:02d}_{uuid.uuid4().hex[:6]}.{ext}'
            )
            filepath = os.path.join(_excel_dir(), filename)
            archivo.save(filepath)
            archivo_nombre = filename
            try:
                parsed = _parse_temperatura_series(filepath)
            except Exception as e:
                flash(f'No se pudo leer la serie del archivo ({e}). Captura las estadísticas manualmente.', 'warning')

        def _borrar_orfano():
            if archivo_nombre:
                try:
                    os.remove(os.path.join(_excel_dir(), archivo_nombre))
                except OSError:
                    pass

        # Filtrar la serie al mes calendario seleccionado
        full = parsed['series']
        usado = [(d, t, h) for (d, t, h) in full if d.year == anio and d.month == mes]
        if full and not usado:
            rango = '%s al %s' % (min(d for d, _t, _h in full).strftime('%d/%m/%Y'),
                                  max(d for d, _t, _h in full).strftime('%d/%m/%Y'))
            _borrar_orfano()
            flash(f'El archivo no contiene lecturas de {mes:02d}/{anio}. '
                  f'El archivo abarca del {rango}; selecciona un mes dentro de ese rango.', 'danger')
            return redirect(url_for('ctrl_bitacoras.temperatura_nuevo'))

        # ¿Hay humedad? La dicta el EQUIPO (formato oficial), no el archivo: si suben
        # el archivo equivocado no debe cambiar el formato del reporte en silencio.
        tiene_hum = equipo_tipo == 'farmacia_temp_hum' or meta['tiene_humedad']
        if parsed['series'] and parsed['tiene_humedad'] != tiene_hum:
            if parsed['tiene_humedad']:
                flash('Ojo: el archivo trae lecturas de humedad (¿es del sensor ambiental GSP-6G?) '
                      'pero el equipo seleccionado no maneja humedad. Se generó el reporte solo de '
                      'temperatura — verifica que subiste el archivo del equipo correcto.', 'warning')
            else:
                flash('Ojo: el equipo seleccionado maneja humedad pero el archivo no trae lecturas '
                      'de humedad — verifica que subiste el archivo correcto (GSP-6G).', 'warning')

        # Estadísticas desde la serie cruda; override si el usuario captura un valor
        t_max, t_min, t_avg = _stats([t for (_d, t, _h) in usado])
        h_max, h_min, h_avg = _stats([h for (_d, _t, h) in usado if h is not None])

        def _form_float(k, default):
            raw = request.form.get(k, '').strip()
            if raw == '':
                return default
            try:
                return float(raw)
            except ValueError:
                return default

        t_max = _form_float('temp_max', t_max)
        t_min = _form_float('temp_min', t_min)
        t_avg = _form_float('temp_avg', t_avg)
        if tiene_hum:
            h_max = _form_float('hum_max', h_max)
            h_min = _form_float('hum_min', h_min)
            h_avg = _form_float('hum_avg', h_avg)
        else:
            h_max = h_min = h_avg = None

        # No guardar un reporte vacío: requiere serie del archivo o estadísticas manuales
        if not usado and t_max is None and t_min is None and t_avg is None:
            _borrar_orfano()
            flash('No se leyó ninguna serie del archivo y no capturaste estadísticas. '
                  'Sube un archivo válido del termómetro (RC-5 / GSP-6G) o captura los valores a mano.', 'danger')
            return redirect(url_for('ctrl_bitacoras.temperatura_nuevo'))

        # Generar la gráfica del mes (SVG inline)
        grafica = None
        if usado:
            grafica = build_temp_svg(
                usado,
                ref_temp=_parse_rango(ref_temp),
                humidity=tiene_hum,
                ref_hum=_parse_rango(ref_humedad) if tiene_hum else (None, None),
            )

        reg = BitacoraTemperatura(
            fecha            = fecha_reporte,
            mes              = mes,
            anio             = anio,
            equipo_tipo      = equipo_tipo,
            modelo_equipo    = request.form.get('modelo_equipo', '').strip() or parsed.get('modelo'),
            numero_serie     = request.form.get('numero_serie', '').strip() or parsed.get('serial'),
            temp_max         = t_max,
            temp_min         = t_min,
            temp_avg         = t_avg,
            hum_max          = h_max,
            hum_min          = h_min,
            hum_avg          = h_avg,
            archivo_excel    = archivo_nombre,
            grafica_svg      = grafica,
            clave_doc        = request.form.get('clave_doc', '').strip() or meta['clave'],
            ref_temp         = ref_temp or None,
            ref_humedad      = (ref_humedad or None) if tiene_hum else None,
            firma_realizo_nombre = request.form.get('firma_realizo_nombre', '').strip() or current_user.nombre_completo,
            firma_rs_nombre      = request.form.get('firma_rs_nombre', '').strip() or 'Responsable sanitario',
            firma_tercero_nombre = request.form.get('firma_tercero_nombre', '').strip() or None,
            firma_tercero_rol    = request.form.get('firma_tercero_rol', '').strip() or meta['tercero_rol'],
            accion_correctiva  = None,
            accion_descripcion = None,
            observaciones      = request.form.get('observaciones', '').strip() or None,
            realizado_por_id   = current_user.id,
        )
        db.session.add(reg)
        db.session.flush()

        # Espejo en RegistroMantenimiento
        for plan in PlanMantenimiento.query.filter(
            PlanMantenimiento.bitacora_tipo == 'temperatura',
            PlanMantenimiento.activo == True,
        ).all():
            db.session.add(RegistroMantenimiento(
                id=str(uuid.uuid4()), plan_id=plan.id, area_id=plan.area_id,
                tipo='programado', bitacora_tipo='temperatura', bitacora_id=str(reg.id),
                fecha=date(anio, mes, 1), realizado_por_id=current_user.id, estado='completado',
                observaciones=f'Temperatura {reg.equipo_label} — {reg.nombre_mes.capitalize()} {anio}.',
            ))

        # (B2) No se asigna registro_mant_id: temperatura genera N espejos (uno por
        # plan), no hay back-link único y la columna nunca se lee. Se deja NULL como
        # plagas/calibración, en vez de apuntar al id de la propia bitácora (FK rota).
        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='mant_bitacora_temperatura',
            record_id=str(reg.id),
            new_values={'equipo_tipo': equipo_tipo, 'mes': mes, 'anio': anio,
                        'clave': reg.clave_doc},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
        flash('Registro de temperatura guardado.', 'success')
        return redirect(url_for('ctrl_bitacoras.temperatura_detalle', temp_id=reg.id))

    hoy = date.today()
    area_meta = {k: dict(v) for k, v in AREA_TEMP_META.items()}
    for equipo_tipo, meta in area_meta.items():
        ultimo = (BitacoraTemperatura.query
                  .filter(
                      BitacoraTemperatura.equipo_tipo == equipo_tipo,
                      BitacoraTemperatura.modelo_equipo.isnot(None),
                      BitacoraTemperatura.modelo_equipo != '',
                  )
                  .order_by(BitacoraTemperatura.created_at.desc(), BitacoraTemperatura.id.desc())
                  .first())
        meta['modelo_equipo'] = ultimo.modelo_equipo if ultimo else meta.get('modelo_default', '')

    return render_template('bitacoras_control/temperatura_form.html',
                           hoy=hoy, equipos=EQUIPOS_TEMPERATURA,
                           area_meta=area_meta,
                           mes_actual=hoy.month, anio_actual=hoy.year)


@ctrl_bp.route('/temperatura/<int:temp_id>')
@login_required
@fill_or_manage_mant
def temperatura_detalle(temp_id):
    reg = BitacoraTemperatura.query.get_or_404(temp_id)
    return render_template('bitacoras_control/temperatura_detalle.html', reg=reg)


@ctrl_bp.route('/temperatura/<int:temp_id>/accion-correctiva', methods=['POST'])
@login_required
@fill_or_manage_mant
def temperatura_accion_correctiva(temp_id):
    reg = BitacoraTemperatura.query.get_or_404(temp_id)
    if reg.aprobado_completo:
        flash('El reporte ya está aprobado; no se puede modificar la acción correctiva.', 'warning')
        return redirect(url_for('ctrl_bitacoras.temperatura_detalle', temp_id=temp_id))

    aplica = request.form.get('accion_correctiva') == '1'
    descripcion = request.form.get('accion_descripcion', '').strip()
    reg.accion_correctiva = aplica
    reg.accion_descripcion = descripcion if aplica else None
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='UPDATE',
        table_name='mant_bitacora_temperatura',
        record_id=str(temp_id),
        new_values={'accion_correctiva': aplica, 'accion_descripcion': reg.accion_descripcion},
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    flash('Acción correctiva actualizada.', 'success')
    return redirect(url_for('ctrl_bitacoras.temperatura_detalle', temp_id=temp_id))


@ctrl_bp.route('/temperatura/<int:temp_id>/aprobar', methods=['POST'])
@login_required
@permission_required('manage_mantenimiento')
def temperatura_aprobar(temp_id):
    reg = BitacoraTemperatura.query.get_or_404(temp_id)
    if reg.accion_correctiva is None:
        flash('Primero revisa la gráfica y guarda si aplica o no acción correctiva.', 'warning')
        return redirect(url_for('ctrl_bitacoras.temperatura_detalle', temp_id=temp_id))
    rol = request.form.get('rol')
    ok, msg, cat = _registrar_aprobacion(reg, rol)
    if ok:
        if reg.aprobado_completo:
            reg.aprobacion_fecha = _now()
        db.session.add(AuditLog(
            user_id=current_user.id,
            action='UPDATE',
            table_name='mant_bitacora_temperatura',
            record_id=str(temp_id),
            new_values={'rol': rol},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
    flash(msg, cat)
    return redirect(url_for('ctrl_bitacoras.temperatura_detalle', temp_id=temp_id))


@ctrl_bp.route('/temperatura/<int:temp_id>/pdf')
@login_required
@fill_or_manage_mant
def temperatura_pdf(temp_id):
    reg = BitacoraTemperatura.query.get_or_404(temp_id)
    from weasyprint import HTML
    html_str = render_template('bitacoras_control/temperatura_pdf.html', reg=reg)
    pdf = HTML(string=html_str, base_url=request.host_url).write_pdf()
    nombre_mes = reg.nombre_mes.capitalize() or f'{reg.mes:02d}'
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='PRINT',
        table_name='mant_bitacora_temperatura',
        record_id=str(reg.id),
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    return send_file(BytesIO(pdf), mimetype='application/pdf', as_attachment=True,
                     download_name=f'MNT-TEMP-{reg.equipo_tipo}_{nombre_mes}_{reg.anio}.pdf')


# ── Plagas ────────────────────────────────────────────────────────────────────

@ctrl_bp.route('/plagas')
@login_required
@fill_or_manage_mant
def plagas_hub():
    anio = request.args.get('anio', date.today().year, type=int)
    registros = (BitacoraPlagas.query
                 .filter(db.extract('year', BitacoraPlagas.fecha) == anio)
                 .order_by(BitacoraPlagas.fecha.desc())
                 .all())
    return render_template('bitacoras_control/plagas_hub.html',
                           registros=registros, anio=anio)


@ctrl_bp.route('/plagas/nueva', methods=['GET', 'POST'])
@login_required
@fill_or_manage_mant
def plagas_nuevo():
    if request.method == 'POST':
        def _date(k):
            try:
                return datetime.strptime(request.form.get(k, ''), '%Y-%m-%d').date()
            except ValueError:
                return date.today()

        reg = BitacoraPlagas(
            fecha           = _date('fecha'),
            empresa         = request.form.get('empresa', '').strip() or None,
            tecnico         = request.form.get('tecnico', '').strip() or None,
            tipo_servicio   = request.form.get('tipo_servicio', '').strip() or None,
            areas_tratadas  = request.form.get('areas_tratadas', '').strip() or None,
            productos       = request.form.get('productos', '').strip() or None,
            certificado_num = request.form.get('certificado_num', '').strip() or None,
            observaciones   = request.form.get('observaciones', '').strip() or None,
            realizado_por_id = current_user.id,
        )
        db.session.add(reg)
        db.session.flush()

        for plan in PlanMantenimiento.query.filter(
            PlanMantenimiento.bitacora_tipo == 'plagas',
            PlanMantenimiento.activo == True,
        ).all():
            db.session.add(RegistroMantenimiento(
                id=str(uuid.uuid4()), plan_id=plan.id, area_id=plan.area_id,
                tipo='programado', bitacora_tipo='plagas', bitacora_id=str(reg.id),
                fecha=reg.fecha, realizado_por_id=current_user.id, estado='completado',
                observaciones=f'Control plagas — {reg.empresa or "s/empresa"} — {reg.fecha}.',
            ))

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='mant_bitacora_plagas',
            record_id=str(reg.id),
            new_values={'fecha': str(reg.fecha), 'empresa': reg.empresa},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
        flash('Registro de control de plagas guardado.', 'success')
        return redirect(url_for('ctrl_bitacoras.plagas_detalle', plagas_id=reg.id))

    return render_template('bitacoras_control/plagas_form.html',
                           hoy=date.today().strftime('%Y-%m-%d'))


@ctrl_bp.route('/plagas/<int:plagas_id>')
@login_required
@fill_or_manage_mant
def plagas_detalle(plagas_id):
    reg = BitacoraPlagas.query.get_or_404(plagas_id)
    return render_template('bitacoras_control/plagas_detalle.html', reg=reg)


@ctrl_bp.route('/plagas/<int:plagas_id>/aprobar', methods=['POST'])
@login_required
@permission_required('manage_mantenimiento')
def plagas_aprobar(plagas_id):
    reg = BitacoraPlagas.query.get_or_404(plagas_id)
    rol = request.form.get('rol')
    ok, msg, cat = _registrar_aprobacion(reg, rol)
    if ok:
        if reg.aprobado_completo:
            reg.aprobacion_fecha = _now()
        db.session.add(AuditLog(
            user_id=current_user.id,
            action='UPDATE',
            table_name='mant_bitacora_plagas',
            record_id=str(plagas_id),
            new_values={'rol': rol},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
    flash(msg, cat)
    return redirect(url_for('ctrl_bitacoras.plagas_detalle', plagas_id=plagas_id))


@ctrl_bp.route('/plagas/<int:plagas_id>/pdf')
@login_required
@fill_or_manage_mant
def plagas_pdf(plagas_id):
    reg = BitacoraPlagas.query.get_or_404(plagas_id)
    from weasyprint import HTML
    html_str = render_template('bitacoras_control/plagas_pdf.html', reg=reg)
    pdf = HTML(string=html_str, base_url=request.host_url).write_pdf()
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='PRINT',
        table_name='mant_bitacora_plagas',
        record_id=str(reg.id),
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    return send_file(BytesIO(pdf), mimetype='application/pdf', as_attachment=True,
                     download_name=f'MNT-PLAGAS-{reg.fecha}.pdf')


# ── Calibración ───────────────────────────────────────────────────────────────

@ctrl_bp.route('/calibracion')
@login_required
@fill_or_manage_mant
def calibracion_hub():
    anio = request.args.get('anio', date.today().year, type=int)
    registros = (BitacoraCalibración.query
                 .filter(db.extract('year', BitacoraCalibración.fecha) == anio)
                 .order_by(BitacoraCalibración.fecha.desc())
                 .all())
    return render_template('bitacoras_control/calibracion_hub.html',
                           registros=registros, anio=anio)


@ctrl_bp.route('/calibracion/nueva', methods=['GET', 'POST'])
@login_required
@fill_or_manage_mant
def calibracion_nuevo():
    if request.method == 'POST':
        def _date(k, nullable=False):
            try:
                return datetime.strptime(request.form.get(k, ''), '%Y-%m-%d').date()
            except ValueError:
                return None if nullable else date.today()

        reg = BitacoraCalibración(
            fecha           = _date('fecha'),
            equipo          = request.form.get('equipo', '').strip() or None,
            numero_serie    = request.form.get('numero_serie', '').strip() or None,
            empresa         = request.form.get('empresa', '').strip() or None,
            resultado       = request.form.get('resultado', '').strip() or None,
            certificado_num = request.form.get('certificado_num', '').strip() or None,
            proxima_cal     = _date('proxima_cal', nullable=True),
            observaciones   = request.form.get('observaciones', '').strip() or None,
            realizado_por_id = current_user.id,
        )
        db.session.add(reg)
        db.session.flush()

        for plan in PlanMantenimiento.query.filter(
            PlanMantenimiento.bitacora_tipo == 'calibracion',
            PlanMantenimiento.activo == True,
        ).all():
            db.session.add(RegistroMantenimiento(
                id=str(uuid.uuid4()), plan_id=plan.id, area_id=plan.area_id,
                tipo='programado', bitacora_tipo='calibracion', bitacora_id=str(reg.id),
                fecha=reg.fecha, realizado_por_id=current_user.id, estado='completado',
                observaciones=f'Calibración — {reg.equipo or "s/equipo"} — {reg.fecha}.',
            ))

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='mant_bitacora_calibracion',
            record_id=str(reg.id),
            new_values={'fecha': str(reg.fecha), 'equipo': reg.equipo},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
        flash('Registro de calibración guardado.', 'success')
        return redirect(url_for('ctrl_bitacoras.calibracion_detalle', cal_id=reg.id))

    return render_template('bitacoras_control/calibracion_form.html',
                           hoy=date.today().strftime('%Y-%m-%d'))


@ctrl_bp.route('/calibracion/<int:cal_id>')
@login_required
@fill_or_manage_mant
def calibracion_detalle(cal_id):
    reg = BitacoraCalibración.query.get_or_404(cal_id)
    return render_template('bitacoras_control/calibracion_detalle.html', reg=reg)


@ctrl_bp.route('/calibracion/<int:cal_id>/aprobar', methods=['POST'])
@login_required
@permission_required('manage_mantenimiento')
def calibracion_aprobar(cal_id):
    # M-04: antes usaba @fill_or_manage_mant, que dejaba a un técnico
    # (fill_mantenimiento) auto-aprobar el visto bueno del jefe.
    reg = BitacoraCalibración.query.get_or_404(cal_id)
    ok, msg, cat = _registrar_aprobacion(reg, 'jefe')
    if ok:
        reg.aprobacion_fecha = _now()
        db.session.add(AuditLog(
            user_id=current_user.id,
            action='UPDATE',
            table_name='mant_bitacora_calibracion',
            record_id=str(cal_id),
            new_values={'rol': 'jefe'},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
    flash('Calibración aprobada.' if ok else msg, cat)
    return redirect(url_for('ctrl_bitacoras.calibracion_detalle', cal_id=cal_id))


@ctrl_bp.route('/calibracion/<int:cal_id>/pdf')
@login_required
@fill_or_manage_mant
def calibracion_pdf(cal_id):
    reg = BitacoraCalibración.query.get_or_404(cal_id)
    from weasyprint import HTML
    html_str = render_template('bitacoras_control/calibracion_pdf.html', reg=reg)
    pdf = HTML(string=html_str, base_url=request.host_url).write_pdf()
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='PRINT',
        table_name='mant_bitacora_calibracion',
        record_id=str(reg.id),
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    return send_file(BytesIO(pdf), mimetype='application/pdf', as_attachment=True,
                     download_name=f'MNT-CAL-{reg.equipo or "equipo"}_{reg.fecha}.pdf')


# ── Fauna Nociva (MNT-PR-003-01) ──────────────────────────────────────────────

@ctrl_bp.route('/fauna-nociva')
@login_required
@fill_or_manage_mant
def fauna_hub():
    anio = request.args.get('anio', date.today().year, type=int)
    registros = (BitacoraFaunaNociva.query
                 .filter(db.extract('year', BitacoraFaunaNociva.fecha) == anio)
                 .order_by(BitacoraFaunaNociva.fecha.desc(), BitacoraFaunaNociva.quincena.desc())
                 .all())
    return render_template('bitacoras_control/fauna_nociva_hub.html',
                           registros=registros, anio=anio)


@ctrl_bp.route('/fauna-nociva/nueva', methods=['GET', 'POST'])
@login_required
@fill_or_manage_mant
def fauna_nuevo():
    if request.method == 'POST':
        if not current_user.pin_firma:
            flash('Necesitas configurar tu PIN de firma antes de registrar. '
                  'Ve a tu perfil → Configurar PIN.', 'warning')
            return redirect(url_for('ctrl_bitacoras.fauna_nuevo'))

        pin = request.form.get('pin', '').strip()
        if not _verificar_pin(current_user, pin):
            flash('PIN incorrecto.', 'danger')
            return redirect(url_for('ctrl_bitacoras.fauna_nuevo'))

        fecha      = _parse_date_str(request.form.get('fecha', ''))
        quincena   = int(request.form.get('quincena', 1) or 1)
        acciones   = request.form.get('acciones_correctivas', '').strip() or None
        obs        = request.form.get('observaciones', '').strip() or None
        prox_str   = request.form.get('proxima_inspeccion', '').strip()
        prox       = _parse_date_str(prox_str) if prox_str else fecha + timedelta(days=15)

        reg = BitacoraFaunaNociva(
            fecha=fecha, quincena=quincena,
            areas_json=None,
            acciones_correctivas=acciones, observaciones=obs,
            proxima_inspeccion=prox, inspector_id=current_user.id,
        )
        db.session.add(reg)
        db.session.flush()   # obtener reg.id para nombrar las fotos

        n_fotos = 0
        for foto in request.files.getlist('fotos'):
            if _guardar_foto_fauna(reg, foto):
                n_fotos += 1

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='mant_bitacora_fauna_nociva',
            record_id=str(reg.id),
            new_values={'fecha': str(fecha), 'quincena': quincena},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
        msg = 'Reporte de fauna nociva guardado.'
        if n_fotos:
            msg += f' {n_fotos} foto{"s" if n_fotos != 1 else ""} adjunta{"s" if n_fotos != 1 else ""}.'
        flash(msg, 'success')
        return redirect(url_for('ctrl_bitacoras.fauna_detalle', fauna_id=reg.id))

    hoy = date.today()
    quincena_default = 1 if hoy.day <= 15 else 2
    return render_template('bitacoras_control/fauna_nociva_form.html',
                           hoy=hoy.strftime('%Y-%m-%d'),
                           quincena_default=quincena_default,
                           prox_default=(hoy + timedelta(days=15)).strftime('%Y-%m-%d'))


def _parse_date_str(s):
    try:
        return datetime.strptime(s, '%Y-%m-%d').date()
    except (ValueError, TypeError):
        return date.today()


@ctrl_bp.route('/fauna-nociva/<int:fauna_id>')
@login_required
@fill_or_manage_mant
def fauna_detalle(fauna_id):
    reg = BitacoraFaunaNociva.query.get_or_404(fauna_id)
    return render_template('bitacoras_control/fauna_nociva_detalle.html', reg=reg)


@ctrl_bp.route('/fauna-nociva/<int:fauna_id>/aprobar', methods=['POST'])
@login_required
def fauna_aprobar(fauna_id):
    reg = BitacoraFaunaNociva.query.get_or_404(fauna_id)
    ok, msg, cat = _registrar_aprobacion(reg, 'rs')
    if ok:
        reg.aprobacion_fecha    = _now()
        db.session.commit()
    flash(msg, cat)
    return redirect(url_for('ctrl_bitacoras.fauna_detalle', fauna_id=fauna_id))


@ctrl_bp.route('/fauna-nociva/<int:fauna_id>/pdf')
@login_required
@fill_or_manage_mant
def fauna_pdf(fauna_id):
    reg = BitacoraFaunaNociva.query.get_or_404(fauna_id)
    from weasyprint import HTML
    html_str = render_template('bitacoras_control/fauna_nociva_pdf.html', reg=reg)
    pdf = HTML(string=html_str, base_url=request.host_url).write_pdf()
    nombre = f'MNT-PR-003-01_{reg.fecha}_Q{reg.quincena}.pdf'
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='PRINT',
        table_name='mant_bitacora_fauna_nociva',
        record_id=str(reg.id),
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    return send_file(BytesIO(pdf), mimetype='application/pdf',
                     as_attachment=True, download_name=nombre)


@ctrl_bp.route('/fauna-nociva/<int:fauna_id>/foto', methods=['POST'])
@login_required
@fill_or_manage_mant
def fauna_foto(fauna_id):
    reg = BitacoraFaunaNociva.query.get_or_404(fauna_id)
    desc = request.form.get('descripcion', '')
    n = 0
    for foto in request.files.getlist('fotos'):
        if _guardar_foto_fauna(reg, foto, descripcion=desc):
            n += 1
    if n:
        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='mant_fauna_fotos',
            record_id=str(fauna_id),
            new_values={'fauna_id': str(fauna_id), 'fotos': n},
            ip_address=request.remote_addr,
        ))
    db.session.commit()
    if n:
        flash(f'{n} foto{"s" if n != 1 else ""} agregada{"s" if n != 1 else ""}.', 'success')
    else:
        flash('No se agregó ninguna foto (archivo no válido).', 'warning')
    return redirect(url_for('ctrl_bitacoras.fauna_detalle', fauna_id=fauna_id))


@ctrl_bp.route('/fauna-nociva/<int:fauna_id>/foto/<int:foto_id>/eliminar', methods=['POST'])
@login_required
@permission_required('manage_mantenimiento')
def fauna_foto_eliminar(fauna_id, foto_id):
    foto = FotoFaunaNociva.query.filter_by(id=foto_id, fauna_id=fauna_id).first_or_404()
    padre = BitacoraFaunaNociva.query.get_or_404(fauna_id)
    if padre.aprobado_jefe:
        flash('No se pueden eliminar fotos de un reporte de fauna ya aprobado.', 'danger')
        return redirect(url_for('ctrl_bitacoras.fauna_detalle', fauna_id=fauna_id))
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='DELETE',
        table_name='mant_fauna_fotos',
        record_id=str(foto_id),
        old_values={'filename': foto.filename, 'fauna_id': str(fauna_id)},
        ip_address=request.remote_addr,
    ))
    try:
        ruta = os.path.join(_foto_fauna_dir(), foto.filename)
        if os.path.exists(ruta):
            os.remove(ruta)
    except OSError:
        pass
    db.session.delete(foto)
    db.session.commit()
    flash('Foto eliminada.', 'success')
    return redirect(url_for('ctrl_bitacoras.fauna_detalle', fauna_id=fauna_id))


# ── Generador Eléctrico (MNT-PR-002-05) ──────────────────────────────────────

@ctrl_bp.route('/generador')
@login_required
@fill_or_manage_mant
def generador_hub():
    anio = request.args.get('anio', date.today().year, type=int)
    registros = (BitacoraGenerador.query
                 .filter(db.extract('year', BitacoraGenerador.fecha) == anio)
                 .order_by(BitacoraGenerador.fecha.desc())
                 .all())
    return render_template('bitacoras_control/generador_hub.html',
                           registros=registros, anio=anio)


@ctrl_bp.route('/generador/nuevo', methods=['GET', 'POST'])
@login_required
@fill_or_manage_mant
def generador_nuevo():
    if request.method == 'POST':
        try:
            fecha = datetime.strptime(request.form.get('fecha', ''), '%Y-%m-%d').date()
        except ValueError:
            fecha = date.today()

        items = []
        for i in range(len(ITEMS_GENERADOR)):
            ok = request.form.get(f'item_{i}_ok') == '1'
            comentario = request.form.get(f'item_{i}_comentario', '').strip()
            items.append({'ok': ok, 'comentario': comentario})

        reg = BitacoraGenerador(
            fecha=fecha,
            items_json=json.dumps(items),
            observaciones=request.form.get('observaciones', '').strip() or None,
            realizado_por_id=current_user.id,
        )
        db.session.add(reg)
        db.session.flush()   # obtener reg.id para nombrar las fotos

        n_fotos = 0
        for foto in request.files.getlist('fotos'):
            if _guardar_foto_generador(reg, foto):
                n_fotos += 1

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='mant_bitacora_generador',
            record_id=str(reg.id),
            new_values={'fecha': str(fecha)},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
        msg = 'Checklist del generador guardado.'
        if n_fotos:
            msg += f' {n_fotos} foto{"s" if n_fotos != 1 else ""} adjunta{"s" if n_fotos != 1 else ""}.'
        flash(msg, 'success')
        return redirect(url_for('ctrl_bitacoras.generador_detalle', gen_id=reg.id))

    return render_template('bitacoras_control/generador_form.html',
                           items=ITEMS_GENERADOR,
                           hoy=date.today().strftime('%Y-%m-%d'))


@ctrl_bp.route('/generador/<int:gen_id>')
@login_required
@fill_or_manage_mant
def generador_detalle(gen_id):
    reg = BitacoraGenerador.query.get_or_404(gen_id)
    return render_template('bitacoras_control/generador_detalle.html', reg=reg)


@ctrl_bp.route('/generador/<int:gen_id>/aprobar', methods=['POST'])
@login_required
@permission_required('manage_mantenimiento')
def generador_aprobar(gen_id):
    reg = BitacoraGenerador.query.get_or_404(gen_id)
    rol = request.form.get('rol')
    ok, msg, cat = _registrar_aprobacion(reg, rol)
    if ok:
        ahora = _now()
        if rol == 'jefe':
            reg.aprobacion_jefe_fecha = ahora
        elif rol == 'rs':
            reg.aprobacion_rs_fecha = ahora
        db.session.add(AuditLog(
            user_id=current_user.id,
            action='UPDATE',
            table_name='mant_bitacora_generador',
            record_id=str(gen_id),
            new_values={'rol': rol},
            ip_address=request.remote_addr,
        ))
        db.session.commit()
    flash(msg, cat)
    return redirect(url_for('ctrl_bitacoras.generador_detalle', gen_id=gen_id))


@ctrl_bp.route('/generador/<int:gen_id>/foto', methods=['POST'])
@login_required
@fill_or_manage_mant
def generador_foto(gen_id):
    reg = BitacoraGenerador.query.get_or_404(gen_id)
    n = 0
    for foto in request.files.getlist('fotos'):
        if _guardar_foto_generador(reg, foto):
            n += 1
    if n:
        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='mant_generador_fotos',
            record_id=str(gen_id),
            new_values={'generador_id': str(gen_id), 'fotos': n},
            ip_address=request.remote_addr,
        ))
    db.session.commit()
    if n:
        flash(f'{n} foto{"s" if n != 1 else ""} agregada{"s" if n != 1 else ""}.', 'success')
    else:
        flash('No se agregó ninguna foto (archivo no válido).', 'warning')
    return redirect(url_for('ctrl_bitacoras.generador_detalle', gen_id=gen_id))


@ctrl_bp.route('/generador/<int:gen_id>/foto/<int:foto_id>/eliminar', methods=['POST'])
@login_required
@permission_required('manage_mantenimiento')
def generador_foto_eliminar(gen_id, foto_id):
    foto = FotoBitacoraGenerador.query.filter_by(id=foto_id, generador_id=gen_id).first_or_404()
    padre = BitacoraGenerador.query.get_or_404(gen_id)
    if padre.aprobado_jefe or padre.aprobado_rs:
        flash('No se pueden eliminar fotos de un registro de generador ya aprobado.', 'danger')
        return redirect(url_for('ctrl_bitacoras.generador_detalle', gen_id=gen_id))
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='DELETE',
        table_name='mant_generador_fotos',
        record_id=str(foto_id),
        old_values={'filename': foto.filename, 'generador_id': str(gen_id)},
        ip_address=request.remote_addr,
    ))
    try:
        ruta = os.path.join(_foto_gen_dir(), foto.filename)
        if os.path.exists(ruta):
            os.remove(ruta)
    except OSError:
        pass
    db.session.delete(foto)
    db.session.commit()
    flash('Foto eliminada.', 'success')
    return redirect(url_for('ctrl_bitacoras.generador_detalle', gen_id=gen_id))


@ctrl_bp.route('/generador/<int:gen_id>/pdf')
@login_required
@fill_or_manage_mant
def generador_pdf(gen_id):
    reg = BitacoraGenerador.query.get_or_404(gen_id)
    from weasyprint import HTML
    html_str = render_template('bitacoras_control/generador_pdf.html', reg=reg)
    pdf = HTML(string=html_str, base_url=request.host_url).write_pdf()
    nombre = f'MNT-PR-002-05_{reg.fecha}.pdf'
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='PRINT',
        table_name='mant_bitacora_generador',
        record_id=str(reg.id),
        ip_address=request.remote_addr,
    ))
    db.session.commit()
    return send_file(BytesIO(pdf), mimetype='application/pdf',
                     as_attachment=True, download_name=nombre)
