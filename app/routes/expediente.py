import os
import uuid as uuid_mod
from datetime import datetime, timezone as _tz
from zoneinfo import ZoneInfo

from flask import (Blueprint, render_template, abort, redirect, url_for,
                   flash, request, current_app, send_from_directory)
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename

from app import db
from app.utils.pdf import pdf_response as _pdf_response
from app.models.expediente import (ExpedienteMedico, Consentimiento, INEUpload,
                                   HistoriaClinica, NotaIngreso,
                                   NotaEvolucion, OrdenMedica,
                                   NotaPreanestesica, NotaPrequirurgica,
                                   ChecklistQuirurgico, NotaPostquirurgica,
                                   NotaEgreso, OtroDocumento,
                                   RegEnfQuirofano,
                                   RegEnfHospitalizacion, RegEnfRecuperacion)
from app.models.audit import AuditLog
from app.utils.decorators import permission_required


def _audit(action, table_name, record_id, old_values=None):
    db.session.add(AuditLog(
        user_id=current_user.id,
        action=action,
        table_name=table_name,
        record_id=str(record_id),
        old_values=old_values,
        ip_address=request.remote_addr,
    ))

expediente_bp = Blueprint('expediente', __name__, url_prefix='/expediente')

TZ_LOCAL = ZoneInfo('America/Mexico_City')

# ---------------------------------------------------------------------------
# Secciones del expediente
# ---------------------------------------------------------------------------
SECCIONES = [
    # --- Admisión ---
    {
        'id': 'datos_generales',
        'nombre': 'Datos generales',
        'grupo': 'Admisión',
        'icono': 'bi-person-vcard',
        'implementado': True,
        'solo_impresion': False,
        'descripcion': 'Ficha de identificación del paciente y familiar responsable.',
    },
    {
        'id': 'consentimiento_hospitalizacion',
        'nombre': 'Consentimientos de hospitalización',
        'grupo': 'Admisión',
        'icono': 'bi-file-earmark-check',
        'implementado': True,
        'solo_impresion': False,
        'descripcion': 'Consentimiento, no consentimiento, anestesia y procedimiento.',
    },
    {
        'id': 'ine_upload',
        'nombre': 'INE paciente y familiar',
        'grupo': 'Admisión',
        'icono': 'bi-credit-card-2-front',
        'implementado': True,
        'solo_impresion': False,
        'descripcion': 'Fotografía de identificación oficial del paciente y familiar responsable.',
    },
    # --- Clínico ---
    {
        'id': 'historia_clinica',
        'nombre': 'Historia clínica',
        'grupo': 'Clínico',
        'icono': 'bi-journal-medical',
        'implementado': True,
        'solo_impresion': False,
        'descripcion': 'Antecedentes heredofamiliares, personales, exploración física y plan.',
    },
    {
        'id': 'nota_ingreso',
        'nombre': 'Nota de ingreso',
        'grupo': 'Clínico',
        'icono': 'bi-door-open',
        'implementado': True,
        'solo_impresion': False,
        'descripcion': 'Nota médica de ingreso al hospital.',
    },
    {
        'id': 'nota_evolucion',
        'nombre': 'Notas de evolución',
        'grupo': 'Clínico',
        'icono': 'bi-activity',
        'implementado': True,
        'solo_impresion': False,
        'descripcion': 'Notas diarias de evolución del paciente (pueden ser múltiples).',
    },
    {
        'id': 'ordenes_medicas',
        'nombre': 'Órdenes médicas',
        'grupo': 'Clínico',
        'icono': 'bi-clipboard2-pulse',
        'implementado': True,
        'solo_impresion': False,
        'descripcion': 'Indicaciones médicas por fecha (pueden ser múltiples).',
    },
    {
        'id': 'nota_egreso',
        'nombre': 'Nota de egreso',
        'grupo': 'Clínico',
        'icono': 'bi-box-arrow-right',
        'implementado': True,
        'solo_impresion': False,
        'descripcion': 'Nota médica de egreso y diagnóstico final.',
    },
    # --- Quirúrgico ---
    {
        'id': 'nota_preanestesica',
        'nombre': 'Nota pre-anestésica',
        'grupo': 'Quirúrgico',
        'icono': 'bi-capsule',
        'implementado': True,
        'solo_impresion': False,
        'descripcion': 'Evaluación pre-anestésica del paciente.',
    },
    {
        'id': 'nota_prequirurgica',
        'nombre': 'Nota pre-quirúrgica',
        'grupo': 'Quirúrgico',
        'icono': 'bi-scissors',
        'implementado': True,
        'solo_impresion': False,
        'descripcion': 'Nota médica pre-operatoria.',
    },
    {
        'id': 'marcaje_quirurgico',
        'nombre': 'Autorización de marcaje quirúrgico',
        'grupo': 'Quirúrgico',
        'icono': 'bi-shield-check',
        'implementado': True,
        'solo_impresion': False,
        'descripcion': 'WHO Surgical Safety Checklist — 3 fases.',
    },
    {
        'id': 'hoja_anestesiologia',
        'nombre': 'Hoja de anestesiología',
        'grupo': 'Quirúrgico',
        'icono': 'bi-heart-pulse',
        'implementado': True,
        'solo_impresion': True,
        'descripcion': 'Registro intra-operatorio de anestesia (impresión en blanco).',
    },
    {
        'id': 'nota_postquirurgica',
        'nombre': 'Nota post-quirúrgica',
        'grupo': 'Quirúrgico',
        'icono': 'bi-bandaid',
        'implementado': True,
        'solo_impresion': False,
        'descripcion': 'Nota médica post-operatoria.',
    },
    # --- Enfermería ---
    {
        'id': 'reg_enf_quirofano',
        'nombre': 'Registro de enfermería — Quirófano',
        'grupo': 'Enfermería',
        'icono': 'bi-clipboard2-heart',
        'implementado': True,
        'solo_impresion': False,
        'descripcion': 'Registro de signos vitales y checklist intra-operatorio.',
    },
    {
        'id': 'reg_enf_hospitalizacion',
        'nombre': 'Registro de enfermería — Hospitalización',
        'grupo': 'Enfermería',
        'icono': 'bi-clipboard2-heart',
        'implementado': True,
        'solo_impresion': False,
        'descripcion': 'Registro de signos vitales por turno y control de líquidos.',
    },
    {
        'id': 'reg_enf_recuperacion',
        'nombre': 'Registro de enfermería — Recuperación post-qx',
        'grupo': 'Enfermería',
        'icono': 'bi-clipboard2-heart',
        'implementado': True,
        'solo_impresion': False,
        'descripcion': 'Valoración Aldrete y signos vitales post-operatorios.',
    },
    {
        'id': 'consumo_material',
        'nombre': 'Consumo de material',
        'grupo': 'Enfermería',
        'icono': 'bi-box-seam',
        'implementado': True,
        'solo_impresion': True,
        'descripcion': 'Registro general de material, medicamentos y equipo consumido durante la estancia.',
    },
    # --- Otros ---
    {
        'id': 'otros_documentos',
        'nombre': 'Otros documentos',
        'grupo': 'Otros',
        'icono': 'bi-paperclip',
        'implementado': True,
        'solo_impresion': False,
        'descripcion': 'Estudios pre-quirúrgicos, laboratorios, imágenes y otros archivos.',
    },
]

GRUPOS_ORDEN = ['Admisión', 'Clínico', 'Quirúrgico', 'Enfermería', 'Otros']

TIPOS_CONSENTIMIENTO = ['hospitalizacion', 'no_consentimiento', 'anestesia', 'procedimiento']


def _allowed_file(filename):
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    return ext in current_app.config.get('ALLOWED_UPLOAD_EXTENSIONS',
                                         {'jpg', 'jpeg', 'png', 'webp', 'pdf'})


def _build_ine_map(expediente):
    """Devuelve {'paciente': {'frente': rec, 'reverso': rec}, 'familiar': {...}}"""
    m = {}
    for rec in expediente.ine_uploads:
        m.setdefault(rec.tipo, {})[rec.lado] = rec
    return m


def _normalizar_imagen(file_obj, original_filename, max_px=2000, quality=85):
    """Convierte cualquier imagen (HEIC, HEIF, PNG, WEBP…) a JPEG optimizado.
    Aplica rotación EXIF y limita a max_px por lado.
    PDFs se devuelven sin cambios.
    Devuelve (bytes, extension_final)."""
    import io
    ext = original_filename.rsplit('.', 1)[-1].lower() if '.' in original_filename else ''
    if ext == 'pdf':
        return file_obj.read(), 'pdf'
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
        from PIL import Image, ImageOps
        img = Image.open(file_obj)
        img = ImageOps.exif_transpose(img)          # corregir orientación EXIF
        if img.mode not in ('RGB', 'L'):
            img = img.convert('RGB')
        if img.width > max_px or img.height > max_px:
            img.thumbnail((max_px, max_px), Image.LANCZOS)
        out = io.BytesIO()
        img.save(out, format='JPEG', quality=quality, optimize=True)
        return out.getvalue(), 'jpg'
    except Exception:
        file_obj.seek(0)
        return file_obj.read(), ext


# ---------------------------------------------------------------------------
# Hub principal
# ---------------------------------------------------------------------------
@expediente_bp.route('/<expediente_id>')
@login_required
@permission_required('view_encounter')
def hub(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient

    # Estado de consentimientos
    cons_map = {c.tipo: c for c in expediente.consentimientos}
    # Estado de INE
    ine_map = _build_ine_map(expediente)

    grupos = {}
    for g in GRUPOS_ORDEN:
        grupos[g] = [s for s in SECCIONES if s['grupo'] == g]

    return render_template('expediente/hub.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           patient=patient,
                           grupos=grupos,
                           grupos_orden=GRUPOS_ORDEN,
                           cons_map=cons_map,
                           ine_map=ine_map)


# ---------------------------------------------------------------------------
# Datos generales (ficha de identificación)
# ---------------------------------------------------------------------------
@expediente_bp.route('/<expediente_id>/datos-generales')
@login_required
@permission_required('view_encounter')
def datos_generales(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient
    return render_template('expediente/datos_generales.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           patient=patient)


@expediente_bp.route('/<expediente_id>/datos-generales/pdf')
@login_required
@permission_required('view_encounter')
def datos_generales_pdf(expediente_id):
    from app.models.firma import FirmaConsentimiento
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient
    firma_paciente = (FirmaConsentimiento.query
                      .filter_by(expediente_id=expediente_id)
                      .order_by(FirmaConsentimiento.signed_at.desc())
                      .first())
    doc_medico = internamiento.medico.nombre_completo if internamiento.medico else None
    _audit('PRINT', 'expedientes', expediente.id)
    db.session.commit()
    return _pdf_response('expediente/datos_generales_pdf.html',
                         f'ficha_identificacion_{expediente.numero}.pdf',
                         expediente=expediente,
                         internamiento=internamiento,
                         patient=patient,
                         firma_paciente=firma_paciente,
                         doc_medico=doc_medico)


# ---------------------------------------------------------------------------
# Consentimientos — sub-hub
# ---------------------------------------------------------------------------
@expediente_bp.route('/<expediente_id>/consentimientos')
@login_required
@permission_required('view_encounter')
def consentimientos_hub(expediente_id):
    from app.models.firma import FirmaConsentimiento
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient
    cons_map = {c.tipo: c for c in expediente.consentimientos}
    firma_paciente = (FirmaConsentimiento.query
                      .filter_by(expediente_id=expediente_id)
                      .order_by(FirmaConsentimiento.signed_at.desc())
                      .first())
    return render_template('expediente/consentimientos_hub.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           patient=patient,
                           cons_map=cons_map,
                           firma_paciente=firma_paciente,
                           tipos=TIPOS_CONSENTIMIENTO,
                           tipos_display=Consentimiento.TIPOS)


# ---------------------------------------------------------------------------
# Consentimiento individual — llenar e imprimir
# ---------------------------------------------------------------------------
@expediente_bp.route('/<expediente_id>/consentimiento/<tipo>', methods=['GET', 'POST'])
@login_required
@permission_required('view_encounter')
def consentimiento_form(expediente_id, tipo):
    if tipo not in TIPOS_CONSENTIMIENTO:
        abort(404)

    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient

    # Cargar o crear registro
    cons = Consentimiento.query.filter_by(
        expediente_id=expediente_id, tipo=tipo
    ).first()

    puede_editar = current_user.has_permission('edit_expediente_admision')

    if request.method == 'POST':
        if not puede_editar:
            flash('No tienes permiso para editar consentimientos.', 'danger')
            return redirect(url_for('expediente.consentimiento_form',
                                    expediente_id=expediente_id, tipo=tipo))
        diagnosticos = request.form.get('diagnosticos_presuntivos', '').strip()
        procedimiento = request.form.get('tipo_procedimiento', '').strip()
        nombre_medico = request.form.get('nombre_medico', '').strip()

        is_new = cons is None
        if cons is None:
            cons = Consentimiento(
                expediente_id=expediente_id,
                tipo=tipo,
                created_by=current_user.id,
            )
            db.session.add(cons)

        cons.diagnosticos_presuntivos = diagnosticos or None
        cons.tipo_procedimiento = procedimiento or None
        cons.nombre_medico = nombre_medico or None
        db.session.flush()
        _audit('CREATE' if is_new else 'UPDATE', 'consentimientos', cons.id)
        db.session.commit()
        flash('Consentimiento guardado.', 'success')
        return redirect(url_for('expediente.consentimiento_form',
                                expediente_id=expediente_id, tipo=tipo))

    # Pre-llenar médico desde internamiento si no hay override guardado
    nombre_medico_default = ''
    if internamiento.medico:
        m = internamiento.medico
        nombre_medico_default = (
            f'Dr. {m.nombre_completo}'
            + (f', especialista en {m.especialidad}' if m.especialidad else '')
            + (f', cédula profesional {m.cedula_profesional}' if m.cedula_profesional else '')
        )

    fecha_hoy = datetime.now(TZ_LOCAL)

    return render_template('expediente/consentimiento_form.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           patient=patient,
                           tipo=tipo,
                           cons=cons,
                           nombre_medico_default=nombre_medico_default,
                           fecha_hoy=fecha_hoy,
                           tipo_display=Consentimiento.TIPOS.get(tipo, tipo),
                           puede_editar=puede_editar)


# ---------------------------------------------------------------------------
# Imprimir todos los consentimientos en una sola página
# ---------------------------------------------------------------------------
@expediente_bp.route('/<expediente_id>/consentimientos/imprimir')
@login_required
@permission_required('view_encounter')
def consentimientos_imprimir(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient
    cons_map = {c.tipo: c for c in expediente.consentimientos}

    nombre_medico_default = ''
    if internamiento.medico:
        m = internamiento.medico
        nombre_medico_default = (
            f'Dr. {m.nombre_completo}'
            + (f', especialista en {m.especialidad}' if m.especialidad else '')
            + (f', cédula profesional {m.cedula_profesional}' if m.cedula_profesional else '')
        )

    fecha_hoy = datetime.now(TZ_LOCAL)
    return render_template('expediente/consentimientos_imprimir.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           patient=patient,
                           cons_map=cons_map,
                           nombre_medico_default=nombre_medico_default,
                           fecha_hoy=fecha_hoy)


@expediente_bp.route('/<expediente_id>/consentimientos/pdf')
@login_required
@permission_required('view_encounter')
def consentimientos_pdf(expediente_id):
    from app.models.firma import FirmaConsentimiento
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient
    cons_map = {c.tipo: c for c in expediente.consentimientos}

    nombre_medico_default = ''
    if internamiento.medico:
        m = internamiento.medico
        nombre_medico_default = (
            f'Dr. {m.nombre_completo}'
            + (f', especialista en {m.especialidad}' if m.especialidad else '')
            + (f', cédula profesional {m.cedula_profesional}' if m.cedula_profesional else '')
        )

    firma_cons = (FirmaConsentimiento.query
                  .filter_by(expediente_id=expediente_id)
                  .order_by(FirmaConsentimiento.signed_at.desc())
                  .first())

    _audit('PRINT', 'expedientes', expediente.id)
    db.session.commit()
    return _pdf_response('expediente/consentimientos_pdf.html',
                         f'consentimientos_{expediente.numero}.pdf',
                         expediente=expediente,
                         internamiento=internamiento,
                         patient=patient,
                         cons_map=cons_map,
                         nombre_medico_default=nombre_medico_default,
                         firma_cons=firma_cons)


# ---------------------------------------------------------------------------
# Historia clínica
# ---------------------------------------------------------------------------
_HC_FIELDS = [
    'religion', 'ocupacion', 'escolaridad', 'estado_civil',
    'motivo_consulta', 'evolucion_padecimiento',
    'examenes_previos', 'observaciones',
    'ahf_diabetes', 'ahf_hipertension', 'ahf_cancer', 'ahf_renal',
    'ahf_cardiovascular', 'ahf_genetico', 'ahf_otros',
    'anp_actividad_fisica', 'anp_alimentacion', 'anp_hogar', 'anp_animales',
    'anp_inmunizaciones', 'anp_grupo_sanguineo', 'anp_protesis',
    'app_tabaquismo', 'app_alcoholismo', 'app_toxicomanias', 'app_alergias',
    'app_transfusiones', 'app_enf_infancia', 'app_quirurgicos',
    'app_traumaticos', 'app_hospitalizaciones', 'app_enfermedades', 'app_medicamentos',
    'ago_menarca', 'ago_menstruacion', 'ago_ritmo', 'ago_fum',
    'ago_gestas', 'ago_partos', 'ago_cesareas', 'ago_abortos',
    'ago_ultimo_parto', 'ago_complicaciones', 'ago_lactancia',
    'ago_ultima_citologia', 'ago_resultado_citologia',
    'ago_ivsa', 'ago_num_parejas', 'ago_planificacion',
    'familiar_responsable_nombre', 'familiar_responsable_telefono',
    'ias_respiratorio_cardiovascular', 'ias_digestivo', 'ias_endocrino',
    'ias_musculo_esqueletico', 'ias_genito_urinario', 'ias_hematopoyetico',
    'ias_piel', 'ias_neurologico',
    'ef_talla', 'ef_peso', 'ef_ta', 'ef_fr', 'ef_fc', 'ef_temperatura',
    'ef_habitus_exterior', 'ef_piel', 'ef_cabeza_cuello', 'ef_torax',
    'ef_abdomen', 'ef_genitales', 'ef_extremidades', 'ef_sistema_nervioso',
    'diagnosticos', 'plan_estudio', 'plan_manejo', 'pronostico', 'nombre_medico',
]


@expediente_bp.route('/<expediente_id>/historia-clinica', methods=['GET', 'POST'])
@login_required
@permission_required('view_encounter')
def historia_clinica(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient
    hc = expediente.historia_clinica
    puede_editar = current_user.has_permission('edit_expediente_clinico')

    if request.method == 'POST':
        if not puede_editar:
            flash('No tienes permiso para editar la historia clínica.', 'danger')
            return redirect(url_for('expediente.historia_clinica', expediente_id=expediente_id))
        if hc and hc.firmado:
            flash('Este documento ya fue firmado y no puede modificarse.', 'warning')
            return redirect(url_for('expediente.historia_clinica', expediente_id=expediente_id))
        is_new = hc is None
        if is_new:
            hc = HistoriaClinica(expediente_id=expediente_id, created_by=current_user.id)
            db.session.add(hc)

        for field in _HC_FIELDS:
            val = request.form.get(field, '').strip()
            setattr(hc, field, val or None)

        fecha_str = request.form.get('fecha_elaboracion', '').strip()
        if fecha_str:
            try:
                hc.fecha_elaboracion = datetime.strptime(fecha_str, '%Y-%m-%dT%H:%M')
            except ValueError:
                flash('Formato de fecha inválido, no se actualizó la fecha.', 'warning')

        db.session.flush()
        _audit('CREATE' if is_new else 'UPDATE', 'historias_clinicas', hc.id)
        db.session.commit()
        flash('Historia clínica guardada.', 'success')
        return redirect(url_for('expediente.historia_clinica', expediente_id=expediente_id, _firma=1))

    # Pre-llenado médico
    nombre_medico_default = ''
    if internamiento.medico:
        m = internamiento.medico
        nombre_medico_default = (
            f'Dr. {m.nombre_completo}'
            + (f' — {m.especialidad}' if m.especialidad else '')
            + (f' — Céd. {m.cedula_profesional}' if m.cedula_profesional else '')
        )

    fecha_default = datetime.now(TZ_LOCAL).strftime('%Y-%m-%dT%H:%M')

    return render_template('expediente/historia_clinica.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           puede_editar=puede_editar,
                           patient=patient,
                           hc=hc,
                           nombre_medico_default=nombre_medico_default,
                           fecha_default=fecha_default,
                           abrir_firma=bool(request.args.get('_firma')))


# ---------------------------------------------------------------------------
# Nota de ingreso
# ---------------------------------------------------------------------------
@expediente_bp.route('/<expediente_id>/nota-ingreso', methods=['GET', 'POST'])
@login_required
@permission_required('view_encounter')
def nota_ingreso(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient
    nota = expediente.nota_ingreso
    puede_editar = current_user.has_permission('edit_expediente_clinico')

    if request.method == 'POST':
        if not puede_editar:
            flash('No tienes permiso para editar la nota de ingreso.', 'danger')
            return redirect(url_for('expediente.nota_ingreso', expediente_id=expediente_id))
        if nota and nota.firmado:
            flash('Este documento ya fue firmado y no puede modificarse.', 'warning')
            return redirect(url_for('expediente.nota_ingreso', expediente_id=expediente_id))
        is_new = nota is None
        if is_new:
            nota = NotaIngreso(expediente_id=expediente_id, created_by=current_user.id)
            db.session.add(nota)

        fecha_str = request.form.get('fecha_hora', '').strip()
        if fecha_str:
            try:
                nota.fecha_hora = datetime.strptime(fecha_str, '%Y-%m-%dT%H:%M')
            except ValueError:
                flash('Formato de fecha inválido, no se actualizó la fecha.', 'warning')

        nota.contenido     = request.form.get('contenido', '').strip() or None
        nota.nombre_medico = request.form.get('nombre_medico', '').strip() or None
        db.session.flush()
        _audit('CREATE' if is_new else 'UPDATE', 'notas_ingreso', nota.id)
        db.session.commit()
        flash('Nota de ingreso guardada.', 'success')
        return redirect(url_for('expediente.nota_ingreso', expediente_id=expediente_id, _firma=1))

    nombre_medico_default = ''
    if internamiento.medico:
        m = internamiento.medico
        nombre_medico_default = (
            f'Dr. {m.nombre_completo}'
            + (f' — {m.especialidad}' if m.especialidad else '')
            + (f' — Céd. {m.cedula_profesional}' if m.cedula_profesional else '')
        )

    # Pre-llenar fecha desde internamiento (hora local)
    if nota and nota.fecha_hora:
        fecha_default = nota.fecha_hora.strftime('%Y-%m-%dT%H:%M')
    else:
        fi = internamiento.fecha_ingreso
        if fi.tzinfo is None:

            fi = fi.replace(tzinfo=_tz.utc)
        fecha_default = fi.astimezone(TZ_LOCAL).strftime('%Y-%m-%dT%H:%M')

    return render_template('expediente/nota_ingreso.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           patient=patient,
                           nota=nota,
                           nombre_medico_default=nombre_medico_default,
                           fecha_default=fecha_default,
                           puede_editar=puede_editar,
                           abrir_firma=bool(request.args.get('_firma')))


# Helper PDF — ver app/utils/pdf.py (importado arriba como _pdf_response)


@expediente_bp.route('/<expediente_id>/esqueleto/pdf')
@login_required
@permission_required('view_encounter')
def expediente_esqueleto_pdf(expediente_id):
    """PDF del esqueleto completo del expediente (formularios en blanco para llenar a mano)."""
    expediente   = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient       = internamiento.patient
    medico        = internamiento.medico
    doc_medico    = medico.nombre_con_titulo if medico else None
    _audit('PRINT', 'expedientes', expediente.id)
    db.session.commit()
    return _pdf_response(
        'expediente/expediente_esqueleto.html',
        f'expediente_{expediente.numero}.pdf',
        expediente=expediente,
        internamiento=internamiento,
        patient=patient,
        doc_medico=doc_medico,
    )


@expediente_bp.route('/<expediente_id>/nota-ingreso/pdf')
@login_required
@permission_required('view_encounter')
def nota_ingreso_pdf(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    nota = expediente.nota_ingreso
    if not nota or not nota.contenido:
        flash('La nota de ingreso no tiene contenido aún.', 'warning')
        return redirect(url_for('expediente.nota_ingreso', expediente_id=expediente_id))
    internamiento = expediente.internamiento
    _audit('PRINT', 'expedientes', expediente.id)
    db.session.commit()
    return _pdf_response('expediente/nota_ingreso_pdf.html',
                         f'nota_ingreso_{expediente.numero}.pdf',
                         expediente=expediente, internamiento=internamiento,
                         patient=internamiento.patient, nota=nota)


@expediente_bp.route('/<expediente_id>/notas-evolucion/pdf')
@login_required
@permission_required('view_encounter')
def notas_evolucion_pdf(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    _audit('PRINT', 'expedientes', expediente.id)
    db.session.commit()
    return _pdf_response('expediente/notas_evolucion_pdf.html',
                         f'notas_evolucion_{expediente.numero}.pdf',
                         expediente=expediente, internamiento=internamiento,
                         patient=internamiento.patient,
                         notas=expediente.notas_evolucion)


@expediente_bp.route('/<expediente_id>/ordenes-medicas/pdf')
@login_required
@permission_required('view_encounter')
def ordenes_medicas_pdf(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    _audit('PRINT', 'expedientes', expediente.id)
    db.session.commit()
    return _pdf_response('expediente/ordenes_medicas_pdf.html',
                         f'ordenes_medicas_{expediente.numero}.pdf',
                         expediente=expediente, internamiento=internamiento,
                         patient=internamiento.patient,
                         ordenes=expediente.ordenes_medicas)


@expediente_bp.route('/<expediente_id>/nota-preanestesica/pdf')
@login_required
@permission_required('view_encounter')
def nota_preanestesica_pdf(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    nota = expediente.nota_preanestesica
    if not nota:
        flash('Nota pre-anestésica no registrada.', 'warning')
        return redirect(url_for('expediente.nota_preanestesica', expediente_id=expediente_id))
    internamiento = expediente.internamiento
    _audit('PRINT', 'expedientes', expediente.id)
    db.session.commit()
    return _pdf_response('expediente/nota_preanestesica_pdf.html',
                         f'nota_preanestesica_{expediente.numero}.pdf',
                         expediente=expediente, internamiento=internamiento,
                         patient=internamiento.patient, nota=nota)


@expediente_bp.route('/<expediente_id>/nota-prequirurgica/pdf')
@login_required
@permission_required('view_encounter')
def nota_prequirurgica_pdf(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    nota = expediente.nota_prequirurgica
    if not nota:
        flash('Nota pre-quirúrgica no registrada.', 'warning')
        return redirect(url_for('expediente.nota_prequirurgica', expediente_id=expediente_id))
    internamiento = expediente.internamiento
    _audit('PRINT', 'expedientes', expediente.id)
    db.session.commit()
    return _pdf_response('expediente/nota_prequirurgica_pdf.html',
                         f'nota_prequirurgica_{expediente.numero}.pdf',
                         expediente=expediente, internamiento=internamiento,
                         patient=internamiento.patient, nota=nota)


@expediente_bp.route('/<expediente_id>/nota-postquirurgica/pdf')
@login_required
@permission_required('view_encounter')
def nota_postquirurgica_pdf(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    nota = expediente.nota_postquirurgica
    if not nota:
        flash('Nota post-quirúrgica no registrada.', 'warning')
        return redirect(url_for('expediente.nota_postquirurgica', expediente_id=expediente_id))
    internamiento = expediente.internamiento
    _audit('PRINT', 'expedientes', expediente.id)
    db.session.commit()
    return _pdf_response('expediente/nota_postquirurgica_pdf.html',
                         f'nota_postquirurgica_{expediente.numero}.pdf',
                         expediente=expediente, internamiento=internamiento,
                         patient=internamiento.patient, nota=nota)


@expediente_bp.route('/<expediente_id>/nota-egreso/pdf')
@login_required
@permission_required('view_encounter')
def nota_egreso_pdf(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    nota = expediente.nota_egreso
    if not nota:
        flash('Nota de egreso no registrada.', 'warning')
        return redirect(url_for('expediente.nota_egreso', expediente_id=expediente_id))
    internamiento = expediente.internamiento
    _audit('PRINT', 'expedientes', expediente.id)
    db.session.commit()
    return _pdf_response('expediente/nota_egreso_pdf.html',
                         f'nota_egreso_{expediente.numero}.pdf',
                         expediente=expediente, internamiento=internamiento,
                         patient=internamiento.patient, nota=nota)


@expediente_bp.route('/<expediente_id>/historia-clinica/pdf')
@login_required
@permission_required('view_encounter')
def historia_clinica_pdf(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    _audit('PRINT', 'expedientes', expediente.id)
    db.session.commit()
    return _pdf_response('expediente/historia_clinica_pdf.html',
                         f'historia_clinica_{expediente.numero}.pdf',
                         expediente=expediente, internamiento=internamiento,
                         patient=internamiento.patient,
                         hc=expediente.historia_clinica)


# ---------------------------------------------------------------------------
# Helper: nombre médico pre-llenado
# ---------------------------------------------------------------------------
def _nombre_medico_default(internamiento):
    if not internamiento.medico:
        return ''
    m = internamiento.medico
    parts = [f'Dr. {m.nombre_completo}']
    if m.especialidad:
        parts.append(m.especialidad)
    if m.cedula_profesional:
        parts.append(f'Céd. {m.cedula_profesional}')
    return ' — '.join(parts)


# ---------------------------------------------------------------------------
# Notas de evolución
# ---------------------------------------------------------------------------
@expediente_bp.route('/<expediente_id>/notas-evolucion')
@login_required
@permission_required('view_encounter')
def notas_evolucion(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    notas = (NotaEvolucion.query
             .filter_by(expediente_id=expediente_id)
             .order_by(NotaEvolucion.fecha_hora.desc())
             .all())
    return render_template('expediente/notas_evolucion.html',
                           expediente=expediente,
                           internamiento=expediente.internamiento,
                           patient=expediente.internamiento.patient,
                           notas=notas,
                           nombre_medico_default=_nombre_medico_default(expediente.internamiento),
                           fecha_default=datetime.now(TZ_LOCAL).strftime('%Y-%m-%dT%H:%M'),
                           puede_editar=current_user.has_permission('edit_expediente_clinico'),
                           abrir_firma=request.args.get('_firma') or None)


@expediente_bp.route('/<expediente_id>/notas-evolucion/nueva', methods=['POST'])
@login_required
@permission_required('view_encounter')
def nota_evolucion_nueva(expediente_id):
    if not current_user.has_permission('edit_expediente_clinico'):
        flash('No tienes permiso para agregar notas de evolución.', 'danger')
        return redirect(url_for('expediente.notas_evolucion', expediente_id=expediente_id))
    ExpedienteMedico.query.get_or_404(expediente_id)
    fecha_str = request.form.get('fecha_hora', '').strip()
    nota = NotaEvolucion(
        expediente_id=expediente_id,
        contenido=request.form.get('contenido', '').strip() or None,
        nombre_medico=request.form.get('nombre_medico', '').strip() or None,
        created_by=current_user.id,
    )
    if fecha_str:
        try:
            nota.fecha_hora = datetime.strptime(fecha_str, '%Y-%m-%dT%H:%M')
        except ValueError:
            pass
    db.session.add(nota)
    db.session.flush()
    _audit('CREATE', 'notas_evolucion', nota.id)
    db.session.commit()
    flash('Nota de evolución registrada.', 'success')
    return redirect(url_for('expediente.notas_evolucion', expediente_id=expediente_id))


@expediente_bp.route('/<expediente_id>/notas-evolucion/<nota_id>/editar', methods=['GET', 'POST'])
@login_required
@permission_required('view_encounter')
def nota_evolucion_editar(expediente_id, nota_id):
    nota = NotaEvolucion.query.filter_by(
        id=nota_id, expediente_id=expediente_id).first_or_404()

    if request.method == 'POST':
        if not current_user.has_permission('edit_expediente_clinico'):
            flash('No tienes permiso para editar notas de evolución.', 'danger')
            return redirect(url_for('expediente.notas_evolucion', expediente_id=expediente_id))
        fecha_str = request.form.get('fecha_hora', '').strip()
        if fecha_str:
            try:
                nota.fecha_hora = datetime.strptime(fecha_str, '%Y-%m-%dT%H:%M')
            except ValueError:
                pass
        nota.contenido     = request.form.get('contenido', '').strip() or None
        nota.nombre_medico = request.form.get('nombre_medico', '').strip() or None
        _audit('UPDATE', 'notas_evolucion', nota.id)
        db.session.commit()
        flash('Nota actualizada.', 'success')
        return redirect(url_for('expediente.notas_evolucion', expediente_id=expediente_id, _firma=nota.id))

    expediente = nota.expediente
    return render_template('expediente/nota_evolucion_editar.html',
                           expediente=expediente,
                           internamiento=expediente.internamiento,
                           patient=expediente.internamiento.patient,
                           nota=nota,
                           nombre_medico_default=_nombre_medico_default(expediente.internamiento),
                           puede_editar=current_user.has_permission('edit_expediente_clinico'))


@expediente_bp.route('/<expediente_id>/notas-evolucion/<nota_id>/eliminar', methods=['POST'])
@login_required
@permission_required('view_encounter')
def nota_evolucion_eliminar(expediente_id, nota_id):
    if not current_user.has_permission('edit_expediente_clinico'):
        flash('No tienes permiso para eliminar notas de evolución.', 'danger')
        return redirect(url_for('expediente.notas_evolucion', expediente_id=expediente_id))
    nota = NotaEvolucion.query.filter_by(
        id=nota_id, expediente_id=expediente_id).first_or_404()
    if nota.firmado:
        flash('No se puede eliminar una nota firmada.', 'danger')
        return redirect(url_for('expediente.notas_evolucion', expediente_id=expediente_id))
    nota_id_eliminada = nota.id
    contenido_previo = (nota.contenido or '')[:500]
    db.session.delete(nota)
    _audit('DELETE', 'notas_evolucion', nota_id_eliminada,
           old_values={'contenido': contenido_previo})
    db.session.commit()
    flash('Nota eliminada.', 'info')
    return redirect(url_for('expediente.notas_evolucion', expediente_id=expediente_id))


# ---------------------------------------------------------------------------
# Órdenes médicas
# ---------------------------------------------------------------------------
@expediente_bp.route('/<expediente_id>/ordenes-medicas')
@login_required
@permission_required('view_encounter')
def ordenes_medicas(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    ordenes = (OrdenMedica.query
               .filter_by(expediente_id=expediente_id)
               .order_by(OrdenMedica.fecha_hora.desc())
               .all())
    return render_template('expediente/ordenes_medicas.html',
                           expediente=expediente,
                           internamiento=expediente.internamiento,
                           patient=expediente.internamiento.patient,
                           ordenes=ordenes,
                           nombre_medico_default=_nombre_medico_default(expediente.internamiento),
                           fecha_default=datetime.now(TZ_LOCAL).strftime('%Y-%m-%dT%H:%M'),
                           puede_editar=current_user.has_permission('edit_expediente_clinico'))


@expediente_bp.route('/<expediente_id>/ordenes-medicas/nueva', methods=['POST'])
@login_required
@permission_required('view_encounter')
def orden_medica_nueva(expediente_id):
    if not current_user.has_permission('edit_expediente_clinico'):
        flash('No tienes permiso para agregar órdenes médicas.', 'danger')
        return redirect(url_for('expediente.ordenes_medicas', expediente_id=expediente_id))
    ExpedienteMedico.query.get_or_404(expediente_id)
    fecha_str = request.form.get('fecha_hora', '').strip()
    orden = OrdenMedica(
        expediente_id=expediente_id,
        contenido=request.form.get('contenido', '').strip() or None,
        nombre_medico=request.form.get('nombre_medico', '').strip() or None,
        created_by=current_user.id,
    )
    if fecha_str:
        try:
            orden.fecha_hora = datetime.strptime(fecha_str, '%Y-%m-%dT%H:%M')
        except ValueError:
            pass
    db.session.add(orden)
    db.session.flush()
    _audit('CREATE', 'ordenes_medicas', orden.id)
    db.session.commit()
    flash('Orden médica registrada.', 'success')
    return redirect(url_for('expediente.ordenes_medicas', expediente_id=expediente_id))


@expediente_bp.route('/<expediente_id>/ordenes-medicas/<orden_id>/editar', methods=['GET', 'POST'])
@login_required
@permission_required('view_encounter')
def orden_medica_editar(expediente_id, orden_id):
    orden = OrdenMedica.query.filter_by(
        id=orden_id, expediente_id=expediente_id).first_or_404()

    if request.method == 'POST':
        if not current_user.has_permission('edit_expediente_clinico'):
            flash('No tienes permiso para editar órdenes médicas.', 'danger')
            return redirect(url_for('expediente.ordenes_medicas', expediente_id=expediente_id))
        fecha_str = request.form.get('fecha_hora', '').strip()
        if fecha_str:
            try:
                orden.fecha_hora = datetime.strptime(fecha_str, '%Y-%m-%dT%H:%M')
            except ValueError:
                pass
        orden.contenido     = request.form.get('contenido', '').strip() or None
        orden.nombre_medico = request.form.get('nombre_medico', '').strip() or None
        _audit('UPDATE', 'ordenes_medicas', orden.id)
        db.session.commit()
        flash('Orden actualizada.', 'success')
        return redirect(url_for('expediente.ordenes_medicas', expediente_id=expediente_id))

    expediente = orden.expediente
    return render_template('expediente/orden_medica_editar.html',
                           expediente=expediente,
                           internamiento=expediente.internamiento,
                           patient=expediente.internamiento.patient,
                           orden=orden,
                           nombre_medico_default=_nombre_medico_default(expediente.internamiento),
                           puede_editar=current_user.has_permission('edit_expediente_clinico'))


@expediente_bp.route('/<expediente_id>/ordenes-medicas/<orden_id>/eliminar', methods=['POST'])
@login_required
@permission_required('view_encounter')
def orden_medica_eliminar(expediente_id, orden_id):
    if not current_user.has_permission('edit_expediente_clinico'):
        flash('No tienes permiso para eliminar órdenes médicas.', 'danger')
        return redirect(url_for('expediente.ordenes_medicas', expediente_id=expediente_id))
    orden = OrdenMedica.query.filter_by(
        id=orden_id, expediente_id=expediente_id).first_or_404()
    if orden.firmado:
        flash('No se puede eliminar una orden firmada.', 'danger')
        return redirect(url_for('expediente.ordenes_medicas', expediente_id=expediente_id))
    orden_id_eliminada = orden.id
    contenido_previo = (orden.contenido or '')[:500]
    db.session.delete(orden)
    _audit('DELETE', 'ordenes_medicas', orden_id_eliminada,
           old_values={'contenido': contenido_previo})
    db.session.commit()
    flash('Orden eliminada.', 'info')
    return redirect(url_for('expediente.ordenes_medicas', expediente_id=expediente_id))


# ---------------------------------------------------------------------------
# INE — subir y gestionar fotografías
# ---------------------------------------------------------------------------
@expediente_bp.route('/<expediente_id>/ine', methods=['GET', 'POST'])
@login_required
@permission_required('view_encounter')
def ine(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient
    ine_map = _build_ine_map(expediente)
    puede_editar = current_user.has_permission('edit_expediente_admision')
    return render_template('expediente/ine.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           patient=patient,
                           ine_map=ine_map,
                           puede_editar=puede_editar)


@expediente_bp.route('/<expediente_id>/ine/pdf')
@login_required
@permission_required('view_encounter')
def admision_ine_pdf(expediente_id):
    import base64, mimetypes
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient
    ine_map = _build_ine_map(expediente)
    upload_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], 'ine')

    def _ine_embed(ine_rec):
        if not ine_rec:
            return None, None
        ext = ine_rec.filename.rsplit('.', 1)[-1].lower() if '.' in ine_rec.filename else ''
        if ext == 'pdf':
            return None, 'pdf'
        try:
            with open(os.path.join(upload_dir, ine_rec.filename), 'rb') as f:
                data = f.read()
            mime, _ = mimetypes.guess_type(ine_rec.filename)
            mime = mime or 'image/jpeg'
            b64 = base64.b64encode(data).decode('utf-8')
            return f'data:{mime};base64,{b64}', None
        except Exception:
            return None, None

    def _embed_tipo(tipo):
        lados = ine_map.get(tipo, {})
        return {lado: _ine_embed(rec) for lado, rec in lados.items()}

    doc_medico = internamiento.medico.nombre_completo if internamiento.medico else None
    _audit('PRINT', 'expedientes', expediente.id)
    db.session.commit()
    return _pdf_response('expediente/admision_ine_pdf.html',
                         f'ine_{expediente.numero}.pdf',
                         expediente=expediente,
                         internamiento=internamiento,
                         patient=patient,
                         ine_map=ine_map,
                         ine_paciente=_embed_tipo('paciente'),
                         ine_familiar=_embed_tipo('familiar'),
                         doc_medico=doc_medico)


@expediente_bp.route('/<expediente_id>/ine/subir', methods=['POST'])
@login_required
@permission_required('view_encounter')
def ine_subir(expediente_id):
    if not current_user.has_permission('edit_expediente_admision'):
        flash('No tienes permiso para subir documentos de admisión.', 'danger')
        return redirect(url_for('expediente.ine', expediente_id=expediente_id))
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    tipo = request.form.get('tipo', '')
    lado = request.form.get('lado', 'frente')
    if tipo not in ('paciente', 'familiar') or lado not in ('frente', 'reverso'):
        abort(400)

    file = request.files.get('archivo')
    if not file or file.filename == '':
        flash('No se seleccionó ningún archivo.', 'warning')
        return redirect(url_for('expediente.ine', expediente_id=expediente_id))

    if not _allowed_file(file.filename):
        flash('Formato no permitido. Use JPG, PNG, WEBP, HEIC o PDF.', 'danger')
        return redirect(url_for('expediente.ine', expediente_id=expediente_id))

    upload_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], 'ine')
    data, new_ext = _normalizar_imagen(file, file.filename, max_px=900, quality=80)
    stored_name = f'{str(uuid_mod.uuid4())}.{new_ext}'
    with open(os.path.join(upload_dir, stored_name), 'wb') as fh:
        fh.write(data)

    # Reemplazar si ya existe el mismo tipo+lado
    existing = INEUpload.query.filter_by(
        expediente_id=expediente_id, tipo=tipo, lado=lado
    ).first()
    if existing:
        old_path = os.path.join(upload_dir, existing.filename)
        if os.path.exists(old_path):
            os.remove(old_path)
        db.session.delete(existing)

    nuevo_ine = INEUpload(
        expediente_id=expediente_id,
        tipo=tipo,
        lado=lado,
        filename=stored_name,
        original_filename=secure_filename(file.filename),
        created_by=current_user.id,
    )
    db.session.add(nuevo_ine)
    db.session.flush()
    _audit('CREATE', 'ine_uploads', nuevo_ine.id)
    db.session.commit()
    label = 'paciente' if tipo == 'paciente' else 'familiar'
    flash(f'INE del {label} ({lado}) guardado.', 'success')
    return redirect(url_for('expediente.ine', expediente_id=expediente_id))


@expediente_bp.route('/<expediente_id>/ine/<ine_id>/eliminar', methods=['POST'])
@login_required
@permission_required('view_encounter')
def ine_eliminar(expediente_id, ine_id):
    if not current_user.has_permission('edit_expediente_admision'):
        flash('No tienes permiso para eliminar documentos de admisión.', 'danger')
        return redirect(url_for('expediente.ine', expediente_id=expediente_id))
    ine_rec = INEUpload.query.filter_by(
        id=ine_id, expediente_id=expediente_id
    ).first_or_404()

    upload_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], 'ine')
    file_path = os.path.join(upload_dir, ine_rec.filename)
    if os.path.exists(file_path):
        os.remove(file_path)

    ine_id_eliminado = ine_rec.id
    ine_old_values = {'tipo': ine_rec.tipo, 'lado': ine_rec.lado,
                      'filename': ine_rec.filename}
    db.session.delete(ine_rec)
    _audit('DELETE', 'ine_uploads', ine_id_eliminado, old_values=ine_old_values)
    db.session.commit()
    flash('Archivo eliminado.', 'info')
    return redirect(url_for('expediente.ine', expediente_id=expediente_id))


@expediente_bp.route('/<expediente_id>/ine/ver/<ine_id>')
@login_required
@permission_required('view_encounter')
def ine_ver(expediente_id, ine_id):
    ine_rec = INEUpload.query.filter_by(
        id=ine_id, expediente_id=expediente_id
    ).first_or_404()
    upload_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], 'ine')
    return send_from_directory(upload_dir, ine_rec.filename)


# ---------------------------------------------------------------------------
# Nota pre-anestésica
# ---------------------------------------------------------------------------
_PA_FIELDS = [
    'nombre_medico',
    # ANP
    'anp_tabaquismo', 'anp_alcoholismo', 'anp_farmacodependencia', 'anp_transfusiones',
    # APP
    'app_cardiopatia', 'app_cardiopatia_cual',
    'app_diabetes', 'app_diabetes_cual',
    'app_hepatopatia', 'app_hepatopatia_cual',
    'app_has', 'app_has_cual',
    'app_convulsiones', 'app_convulsiones_cual',
    'app_asma', 'app_asma_cual',
    'app_paralisis', 'app_paralisis_cual',
    # Antecedentes
    'alergias', 'medicamentos', 'ayuno_horas',
    'antec_anest_previa',
    'cirugia_previa', 'cirugia_previa_fecha', 'cirugia_previa_comp',
    'marcapasos', 'lentes_contacto',
    'antec_otros',
    # Revisión por aparatos
    'ap_cardiovascular', 'ap_cardiovascular_detalle',
    'ap_pulmonar', 'ap_pulmonar_detalle',
    'ap_digestivo', 'ap_digestivo_detalle',
    'ap_neurologico', 'ap_neurologico_detalle',
    'ap_endocrino', 'ap_endocrino_detalle',
    'ap_renal_hepatico', 'ap_renal_hepatico_detalle',
    'ap_otros',
    # Exploración física
    'conciencia', 'ef_ta', 'ef_fc', 'ef_fr', 'ef_temperatura', 'ef_spo2', 'ef_peso', 'ef_talla',
    'ef_cuello', 'ef_torax_pa', 'ef_abdomen', 'ef_extremidades', 'ef_comentarios',
    # Vía aérea
    'mallampati', 'apertura_bucal', 'distancia_tm', 'movilidad_cervical',
    'protesis_dental', 'via_aerea_comentarios',
    # Plan
    'estudios_preoperatorios', 'tipo_anestesia', 'riesgo_asa',
    'dx_preoperatorio', 'medicacion_preanestesica', 'plan',
]


@expediente_bp.route('/<expediente_id>/nota-preanestesica', methods=['GET', 'POST'])
@login_required
@permission_required('view_encounter')
def nota_preanestesica(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient
    nota = expediente.nota_preanestesica
    puede_editar = current_user.has_permission('edit_expediente_clinico')

    if request.method == 'POST':
        if not puede_editar:
            flash('No tienes permiso para editar la nota pre-anestésica.', 'danger')
            return redirect(url_for('expediente.nota_preanestesica', expediente_id=expediente_id))
        if nota and nota.firmado:
            flash('Este documento ya fue firmado y no puede modificarse.', 'warning')
            return redirect(url_for('expediente.nota_preanestesica', expediente_id=expediente_id))
        is_new = nota is None
        if is_new:
            nota = NotaPreanestesica(expediente_id=expediente_id, created_by=current_user.id)
            db.session.add(nota)

        for field in _PA_FIELDS:
            val = request.form.get(field, '').strip()
            setattr(nota, field, val or None)

        fecha_str = request.form.get('fecha_elaboracion', '').strip()
        if fecha_str:
            try:
                nota.fecha_elaboracion = datetime.strptime(fecha_str, '%Y-%m-%dT%H:%M')
            except ValueError:
                flash('Formato de fecha inválido, no se actualizó la fecha.', 'warning')

        db.session.flush()
        _audit('CREATE' if is_new else 'UPDATE', 'notas_preanestesicas', nota.id)
        db.session.commit()
        flash('Nota pre-anestésica guardada.', 'success')
        return redirect(url_for('expediente.nota_preanestesica', expediente_id=expediente_id, _firma=1))

    fecha_default = datetime.now(TZ_LOCAL).strftime('%Y-%m-%dT%H:%M')
    alergias_default = patient.alergias or ''
    diagnostico_default = internamiento.diagnostico_ingreso or ''

    return render_template('expediente/nota_preanestesica.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           patient=patient,
                           nota=nota,
                           nombre_medico_default=_nombre_medico_default(internamiento),
                           fecha_default=fecha_default,
                           alergias_default=alergias_default,
                           diagnostico_default=diagnostico_default,
                           puede_editar=puede_editar,
                           abrir_firma=bool(request.args.get('_firma')))


# ---------------------------------------------------------------------------
# Nota pre-quirúrgica
# ---------------------------------------------------------------------------
_PQ_FIELDS = [
    'nombre_medico', 'fecha_cirugia', 'diagnostico_preop', 'procedimiento_planeado',
    'tipo_intervencion', 'tipo_acceso', 'riesgo_quirurgico',
    'plan_postoperatorio', 'pronostico', 'observaciones',
]


@expediente_bp.route('/<expediente_id>/nota-prequirurgica', methods=['GET', 'POST'])
@login_required
@permission_required('view_encounter')
def nota_prequirurgica(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient
    nota = expediente.nota_prequirurgica
    puede_editar = current_user.has_permission('edit_expediente_clinico')

    if request.method == 'POST':
        if not puede_editar:
            flash('No tienes permiso para editar la nota pre-quirúrgica.', 'danger')
            return redirect(url_for('expediente.nota_prequirurgica', expediente_id=expediente_id))
        if nota and nota.firmado:
            flash('Este documento ya fue firmado y no puede modificarse.', 'warning')
            return redirect(url_for('expediente.nota_prequirurgica', expediente_id=expediente_id))
        is_new = nota is None
        if is_new:
            nota = NotaPrequirurgica(expediente_id=expediente_id, created_by=current_user.id)
            db.session.add(nota)

        for field in _PQ_FIELDS:
            val = request.form.get(field, '').strip()
            setattr(nota, field, val or None)

        fecha_str = request.form.get('fecha_elaboracion', '').strip()
        if fecha_str:
            try:
                nota.fecha_elaboracion = datetime.strptime(fecha_str, '%Y-%m-%dT%H:%M')
            except ValueError:
                flash('Formato de fecha inválido, no se actualizó la fecha.', 'warning')

        db.session.flush()
        _audit('CREATE' if is_new else 'UPDATE', 'notas_prequirurgicas', nota.id)
        db.session.commit()
        flash('Nota pre-quirúrgica guardada.', 'success')
        return redirect(url_for('expediente.nota_prequirurgica', expediente_id=expediente_id, _firma=1))

    fecha_default = datetime.now(TZ_LOCAL).strftime('%Y-%m-%dT%H:%M')
    diagnostico_default = internamiento.diagnostico_ingreso or ''

    return render_template('expediente/nota_prequirurgica.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           patient=patient,
                           nota=nota,
                           nombre_medico_default=_nombre_medico_default(internamiento),
                           fecha_default=fecha_default,
                           diagnostico_default=diagnostico_default,
                           puede_editar=puede_editar,
                           abrir_firma=bool(request.args.get('_firma')))


# ---------------------------------------------------------------------------
# Checklist quirúrgico (WHO Surgical Safety Checklist)
# ---------------------------------------------------------------------------
_CQ_FIELDS = [
    'hora_inicio', 'aplica_marcaje',
    'f1_paciente_identidad', 'f1_paciente_sitio', 'f1_paciente_consentimiento',
    'f1_marcaje_sitio', 'f1_valoracion_preanest', 'f1_premedicacion',
    'f1_via_aerea_dificil', 'f1_identifica_alergias', 'f1_riesgo_hemorragia',
    'f1_equipo_electromedico', 'f1_recurso_humano', 'f1_instrumental_esteril',
    'f1_acceso_iv', 'f1_cateter_calibre', 'f1_riesgo_tromboembolico',
    'f1_firma_enfermeria',
    'f2_equipo_identificado', 'f2_paciente_confirmado',
    'f2_pasos_criticos', 'f2_pasos_criticos_detalle',
    'f2_duracion_prevista', 'f2_perdida_sangre_prevista',
    'f2_problema_anestesia', 'f2_problema_anestesia_detalle',
    'f2_antibiotico', 'f2_antibiotico_nombre',
    'f2_instrumental_inicio', 'f2_instrumental_final',
    'f2_textil_inicio', 'f2_textil_final',
    'f2_punzocortantes_inicio', 'f2_punzocortantes_final',
    'f2_imagenes_diagnosticas',
    'f3_procedimiento_confirmado', 'f3_recuento_completo',
    'f3_muestra_patologia', 'f3_muestra_detalle',
    'f3_mal_funcionamiento', 'f3_mal_funcionamiento_detalle',
    'f3_plan_recuperacion',
    'firma_cirujano', 'firma_anestesiologo', 'firma_instrumentista', 'firma_circulante',
]


@expediente_bp.route('/<expediente_id>/checklist-quirurgico', methods=['GET', 'POST'])
@login_required
@permission_required('view_encounter')
def checklist_quirurgico(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient
    cl = expediente.checklist_quirurgico
    puede_editar = current_user.has_permission('edit_expediente_clinico')

    if request.method == 'POST':
        if not puede_editar:
            flash('No tienes permiso para editar el checklist quirúrgico.', 'danger')
            return redirect(url_for('expediente.checklist_quirurgico', expediente_id=expediente_id))
        if cl and cl.firmado:
            flash('Este documento ya fue firmado y no puede modificarse.', 'warning')
            return redirect(url_for('expediente.checklist_quirurgico', expediente_id=expediente_id))
        is_new = cl is None
        if is_new:
            cl = ChecklistQuirurgico(expediente_id=expediente_id, created_by=current_user.id)
            db.session.add(cl)

        for field in _CQ_FIELDS:
            val = request.form.get(field, '').strip()
            setattr(cl, field, val or None)

        for fname in ('f1_fecha_hora', 'f2_fecha_hora', 'f3_fecha_hora'):
            val = request.form.get(fname, '').strip()
            if val:
                try:
                    setattr(cl, fname, datetime.strptime(val, '%Y-%m-%dT%H:%M'))
                except ValueError:
                    flash('Formato de fecha inválido, no se actualizó la fecha.', 'warning')

        db.session.flush()
        _audit('CREATE' if is_new else 'UPDATE', 'checklists_quirurgicos', cl.id)
        db.session.commit()
        flash('Checklist quirúrgico guardado.', 'success')
        return redirect(url_for('expediente.checklist_quirurgico', expediente_id=expediente_id))

    fecha_default = datetime.now(TZ_LOCAL).strftime('%Y-%m-%dT%H:%M')
    return render_template('expediente/checklist_quirurgico.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           patient=patient,
                           cl=cl,
                           fecha_default=fecha_default,
                           nombre_medico_default=_nombre_medico_default(internamiento),
                           puede_editar=puede_editar)


# ---------------------------------------------------------------------------
# Checklist quirúrgico — PDF WeasyPrint
# ---------------------------------------------------------------------------
@expediente_bp.route('/<expediente_id>/checklist-quirurgico/pdf')
@login_required
@permission_required('view_encounter')
def checklist_quirurgico_pdf(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    cl = expediente.checklist_quirurgico
    if not cl:
        flash('El checklist quirúrgico aún no ha sido registrado.', 'warning')
        return redirect(url_for('expediente.checklist_quirurgico', expediente_id=expediente_id))
    internamiento = expediente.internamiento
    patient = internamiento.patient
    _audit('PRINT', 'expedientes', expediente.id)
    db.session.commit()
    return _pdf_response(
        'expediente/checklist_quirurgico_pdf.html',
        f'checklist_{expediente.numero}.pdf',
        expediente=expediente,
        internamiento=internamiento,
        patient=patient,
        cl=cl,
    )


# ---------------------------------------------------------------------------
# Hoja de anestesiología — PDF WeasyPrint
# ---------------------------------------------------------------------------
@expediente_bp.route('/<expediente_id>/hoja-anestesiologia/pdf')
@login_required
@permission_required('view_encounter')
def hoja_anestesiologia_pdf(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient
    _audit('PRINT', 'expedientes', expediente.id)
    db.session.commit()
    return _pdf_response(
        'expediente/hoja_anestesiologia_pdf.html',
        f'anestesiologia_{expediente.numero}.pdf',
        expediente=expediente,
        internamiento=internamiento,
        patient=patient,
    )


# ---------------------------------------------------------------------------
# Hoja de anestesiología (solo impresión en blanco)
# ---------------------------------------------------------------------------
@expediente_bp.route('/<expediente_id>/hoja-anestesiologia')
@login_required
@permission_required('view_encounter')
def hoja_anestesiologia(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient
    return render_template('expediente/hoja_anestesiologia.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           patient=patient)


# ---------------------------------------------------------------------------
# Registros de enfermería (solo impresión en blanco)
# ---------------------------------------------------------------------------

@expediente_bp.route('/<expediente_id>/consumo-material')
@login_required
@permission_required('view_encounter')
def consumo_material(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient
    return render_template('expediente/consumo_material.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           patient=patient)


@expediente_bp.route('/<expediente_id>/enfermeria/quirofano', methods=['GET', 'POST'])
@login_required
@permission_required('view_encounter')
def reg_enf_quirofano(expediente_id):
    import json as _json
    expediente    = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient       = internamiento.patient
    reg           = expediente.reg_enf_quirofano
    puede_editar  = current_user.has_permission('edit_expediente_enfermeria')

    if request.method == 'POST':
        if not puede_editar:
            flash('No tienes permiso para editar registros de enfermería.', 'danger')
            return redirect(url_for('expediente.reg_enf_quirofano', expediente_id=expediente_id))

        is_new = reg is None
        if is_new:
            reg = RegEnfQuirofano(expediente_id=expediente_id, created_by=current_user.id)
            db.session.add(reg)

        f = request.form
        # Encabezado
        reg.fecha                = f.get('fecha', '').strip() or None
        reg.nombre_cirujano      = f.get('nombre_cirujano', '').strip() or None
        reg.nombre_anestesiologo = f.get('nombre_anestesiologo', '').strip() or None

        # Preparación pre-quirúrgica
        for campo in ['prep_protocolo','prep_psicologica','prep_fisica','prep_cateter',
                      'prep_alergias','prep_consentimiento','prep_identificacion']:
            setattr(reg, campo, f.get(campo, '') or None)
        reg.prep_ayuno_horas = f.get('prep_ayuno_horas', '').strip() or None

        # Antecedentes
        for campo in ['ant_hipertension','ant_diabetes','ant_cardiopatias','ant_transfusiones',
                      'ant_quirurgicos','ant_infectocontagiosas','ant_hematologicas','ant_anticoagulantes']:
            setattr(reg, campo, f.get(campo, '') or None)
        reg.ant_otros = f.get('ant_otros', '').strip() or None

        # Signos vitales pre-op
        for campo in ['pre_ta','pre_fc','pre_fr','pre_temp','pre_eva','pre_spo2']:
            setattr(reg, campo, f.get(campo, '').strip() or None)

        # Medicación pre-anestésica (3 filas)
        premed = []
        for i in range(3):
            premed.append({
                'hora': f.get(f'premed_{i}_hora', '').strip(),
                'med':  f.get(f'premed_{i}_med', '').strip(),
                'dosis':f.get(f'premed_{i}_dosis', '').strip(),
                'via':  f.get(f'premed_{i}_via', '').strip(),
                'dil':  f.get(f'premed_{i}_dil', '').strip(),
                'vel':  f.get(f'premed_{i}_vel', '').strip(),
            })
        reg.premed_json = _json.dumps(premed)

        # Glasgow
        for campo in ['glasgow_ocular','glasgow_verbal','glasgow_motor']:
            val = f.get(campo, '').strip()
            setattr(reg, campo, int(val) if val.isdigit() else None)

        # Signos vitales trans/post (12 columnas)
        sv = {'horas': [], 'fc': [], 'fr': [], 'ta': [], 'temp': [], 'spo2': [], 'eva': []}
        for i in range(12):
            for key in sv:
                sv[key].append(f.get(f'sv_{key}_{i}', '').strip())
        reg.sv_json = _json.dumps(sv)

        # Medicamentos trans-op (5 filas)
        medtrans = []
        for i in range(5):
            medtrans.append({
                'hora': f.get(f'medtrans_{i}_hora', '').strip(),
                'med':  f.get(f'medtrans_{i}_med', '').strip(),
                'dosis':f.get(f'medtrans_{i}_dosis', '').strip(),
                'via':  f.get(f'medtrans_{i}_via', '').strip(),
                'dil':  f.get(f'medtrans_{i}_dil', '').strip(),
                'vel':  f.get(f'medtrans_{i}_vel', '').strip(),
            })
        reg.medtrans_json = _json.dumps(medtrans)

        # Control de líquidos
        for campo in ['liq_soluciones','liq_hemoderivados','liq_infusion_iv','liq_medicamentos_ml',
                      'liq_otros_ing','liq_total_ingresos','liq_orina','liq_evacuacion',
                      'liq_sangrado','liq_emesis','liq_sonda','liq_otros_eg',
                      'liq_total_egresos','liq_balance']:
            setattr(reg, campo, f.get(campo, '').strip() or None)

        # Recuento textiles
        for campo in ['rec_gasa_g_i','rec_gasa_g_f','rec_gasa_g_t',
                      'rec_gasa_m_i','rec_gasa_m_f','rec_gasa_m_t',
                      'rec_compresas_i','rec_compresas_f','rec_compresas_t',
                      'rec_instrumental_i','rec_instrumental_f','rec_instrumental_t',
                      'rec_otros_i','rec_otros_f','rec_otros_t']:
            setattr(reg, campo, f.get(campo, '').strip() or None)

        # Biopsias
        reg.biopsia_etiquetado   = f.get('biopsia_etiquetado', '') or None
        reg.biopsia_verificacion = f.get('biopsia_verificacion', '') or None
        reg.biopsia_destino      = f.get('biopsia_destino', '').strip() or None

        # Clasificación
        reg.cirugia_clasificacion = f.get('cirugia_clasificacion', '').strip() or None

        # Reporte
        reg.reporte = f.get('reporte', '').strip() or None

        # Firma
        reg.nombre_enfermera = f.get('nombre_enfermera', '').strip() or None
        reg.cedula_enfermera = f.get('cedula_enfermera', '').strip() or None
        reg.nombre_jefatura  = f.get('nombre_jefatura', '').strip() or None

        _audit('CREATE' if is_new else 'UPDATE', 'reg_enf_quirofano', reg.id)
        db.session.commit()
        flash('Registro de enfermería guardado.', 'success')
        return redirect(url_for('expediente.reg_enf_quirofano', expediente_id=expediente_id))

    # Deserializar JSON para el template
    import json as _json
    _empty_meds = [{'hora':'','med':'','dosis':'','via':'','dil':'','vel':''} for _ in range(3)]
    _empty_sv   = {k: ['']*12 for k in ['horas','fc','fr','ta','temp','spo2','eva']}
    _empty_mt   = [{'hora':'','med':'','dosis':'','via':'','dil':'','vel':''} for _ in range(5)]

    premed   = _json.loads(reg.premed_json)   if reg and reg.premed_json   else _empty_meds
    sv       = _json.loads(reg.sv_json)       if reg and reg.sv_json       else _empty_sv
    medtrans = _json.loads(reg.medtrans_json) if reg and reg.medtrans_json else _empty_mt

    fecha_default = datetime.now(TZ_LOCAL).strftime('%d/%m/%Y')

    return render_template('expediente/reg_enf_quirofano.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           patient=patient,
                           reg=reg,
                           premed=premed,
                           sv=sv,
                           medtrans=medtrans,
                           fecha_default=fecha_default,
                           puede_editar=puede_editar)


@expediente_bp.route('/<expediente_id>/enfermeria/hospitalizacion', methods=['GET', 'POST'])
@login_required
@permission_required('view_encounter')
def reg_enf_hospitalizacion(expediente_id):
    import json as _json
    expediente    = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient       = internamiento.patient
    reg           = expediente.reg_enf_hospitalizacion
    puede_editar  = current_user.has_permission('edit_expediente_enfermeria')

    if request.method == 'POST':
        if not puede_editar:
            flash('No tienes permiso para editar registros de enfermería.', 'danger')
            return redirect(url_for('expediente.reg_enf_hospitalizacion', expediente_id=expediente_id))

        is_new = reg is None
        if is_new:
            reg = RegEnfHospitalizacion(
                id=str(uuid_mod.uuid4()),
                expediente_id=expediente_id,
                created_by=current_user.id,
            )

        reg.fecha      = request.form.get('fecha', '').strip() or None
        reg.habitacion = request.form.get('habitacion', '').strip() or None
        reg.servicio   = request.form.get('servicio', '').strip() or None
        reg.dieta      = request.form.get('dieta', '').strip() or None

        # Signos vitales — JSON enviado desde JS
        sv_raw = request.form.get('sv_json', '{}')
        try:
            _json.loads(sv_raw)
            reg.sv_json = sv_raw
        except Exception:
            reg.sv_json = '{}'

        # Control de líquidos — JSON enviado desde JS
        liq_raw = request.form.get('liq_json', '{}')
        try:
            _json.loads(liq_raw)
            reg.liq_json = liq_raw
        except Exception:
            reg.liq_json = '{}'

        # Medicamentos
        med_raw = request.form.get('med_json', '[]')
        try:
            _json.loads(med_raw)
            reg.med_json = med_raw
        except Exception:
            reg.med_json = '[]'

        # Sondas
        sondas_raw = request.form.get('sondas_json', '[]')
        try:
            _json.loads(sondas_raw)
            reg.sondas_json = sondas_raw
        except Exception:
            reg.sondas_json = '[]'

        reg.laboratorio    = request.form.get('laboratorio', '').strip() or None
        reg.gabinete       = request.form.get('gabinete', '').strip() or None
        reg.procedimientos = request.form.get('procedimientos', '').strip() or None

        reg.reporte_mat    = request.form.get('reporte_mat', '').strip() or None
        reg.reporte_ves    = request.form.get('reporte_ves', '').strip() or None
        reg.reporte_noc    = request.form.get('reporte_noc', '').strip() or None

        reg.nombre_enf_mat = request.form.get('nombre_enf_mat', '').strip() or None
        reg.cedula_enf_mat = request.form.get('cedula_enf_mat', '').strip() or None
        reg.nombre_enf_ves = request.form.get('nombre_enf_ves', '').strip() or None
        reg.cedula_enf_ves = request.form.get('cedula_enf_ves', '').strip() or None
        reg.nombre_enf_noc = request.form.get('nombre_enf_noc', '').strip() or None
        reg.cedula_enf_noc = request.form.get('cedula_enf_noc', '').strip() or None
        reg.updated_at = datetime.now(_tz.utc)

        if is_new:
            db.session.add(reg)
        _audit('CREATE' if is_new else 'UPDATE', 'reg_enf_hospitalizacion', reg.id)
        db.session.commit()
        flash('Registro de enfermería — Hospitalización guardado.', 'success')
        return redirect(url_for('expediente.reg_enf_hospitalizacion', expediente_id=expediente_id))

    TZ_LOCAL = ZoneInfo('America/Mexico_City')
    fecha_default = datetime.now(TZ_LOCAL).strftime('%d/%m/%Y')
    return render_template('expediente/reg_enf_hospitalizacion.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           patient=patient,
                           reg=reg,
                           puede_editar=puede_editar,
                           fecha_default=fecha_default)


@expediente_bp.route('/<expediente_id>/enfermeria/recuperacion', methods=['GET', 'POST'])
@login_required
@permission_required('view_encounter')
def reg_enf_recuperacion(expediente_id):
    import json as _json
    expediente    = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient       = internamiento.patient
    reg           = expediente.reg_enf_recuperacion
    puede_editar  = current_user.has_permission('edit_expediente_enfermeria')

    if request.method == 'POST':
        if not puede_editar:
            flash('No tienes permiso para editar registros de enfermería.', 'danger')
            return redirect(url_for('expediente.reg_enf_recuperacion', expediente_id=expediente_id))

        is_new = reg is None
        if is_new:
            reg = RegEnfRecuperacion(
                id=str(uuid_mod.uuid4()),
                expediente_id=expediente_id,
                created_by=current_user.id,
            )

        reg.fecha               = request.form.get('fecha', '').strip() or None
        reg.hora_ingreso        = request.form.get('hora_ingreso', '').strip() or None
        reg.hora_egreso         = request.form.get('hora_egreso', '').strip() or None
        reg.nombre_cirujano     = request.form.get('nombre_cirujano', '').strip() or None
        reg.nombre_anestesiologo = request.form.get('nombre_anestesiologo', '').strip() or None
        reg.tipo_anestesia      = request.form.get('tipo_anestesia', '').strip() or None
        reg.destino             = request.form.get('destino', '').strip() or None
        reg.destino_otro        = request.form.get('destino_otro', '').strip() or None

        # Signos vitales
        sv_raw = request.form.get('sv_json', '{}')
        try:
            _json.loads(sv_raw)
            reg.sv_json = sv_raw
        except Exception:
            reg.sv_json = '{}'

        sv_horas_raw = request.form.get('sv_horas_json', '[]')
        try:
            _json.loads(sv_horas_raw)
            reg.sv_horas_json = sv_horas_raw
        except Exception:
            reg.sv_horas_json = '[]'

        # Dolor
        dolor_raw = request.form.get('dolor_json', '[]')
        try:
            _json.loads(dolor_raw)
            reg.dolor_json = dolor_raw
        except Exception:
            reg.dolor_json = '[]'

        # Medicamentos
        med_raw = request.form.get('med_json', '[]')
        try:
            _json.loads(med_raw)
            reg.med_json = med_raw
        except Exception:
            reg.med_json = '[]'

        def _int_field(k):
            v = request.form.get(k, '').strip()
            return int(v) if v in ('0', '1', '2') else None

        reg.aldrete_actividad   = _int_field('aldrete_actividad')
        reg.aldrete_respiracion = _int_field('aldrete_respiracion')
        reg.aldrete_circulacion = _int_field('aldrete_circulacion')
        reg.aldrete_conciencia  = _int_field('aldrete_conciencia')
        reg.aldrete_oxigenacion = _int_field('aldrete_oxigenacion')

        reg.reporte_mat = request.form.get('reporte_mat', '').strip() or None
        reg.reporte_ves = request.form.get('reporte_ves', '').strip() or None
        reg.reporte_noc = request.form.get('reporte_noc', '').strip() or None

        reg.nombre_enf_mat  = request.form.get('nombre_enf_mat', '').strip() or None
        reg.cedula_enf_mat  = request.form.get('cedula_enf_mat', '').strip() or None
        reg.supervisor_mat  = request.form.get('supervisor_mat', '').strip() or None
        reg.nombre_enf_ves  = request.form.get('nombre_enf_ves', '').strip() or None
        reg.cedula_enf_ves  = request.form.get('cedula_enf_ves', '').strip() or None
        reg.supervisor_ves  = request.form.get('supervisor_ves', '').strip() or None
        reg.nombre_enf_noc  = request.form.get('nombre_enf_noc', '').strip() or None
        reg.cedula_enf_noc  = request.form.get('cedula_enf_noc', '').strip() or None
        reg.supervisor_noc  = request.form.get('supervisor_noc', '').strip() or None
        reg.updated_at = datetime.now(_tz.utc)

        if is_new:
            db.session.add(reg)
        _audit('CREATE' if is_new else 'UPDATE', 'reg_enf_recuperacion', reg.id)
        db.session.commit()
        flash('Registro de enfermería — Recuperación guardado.', 'success')
        return redirect(url_for('expediente.reg_enf_recuperacion', expediente_id=expediente_id))

    TZ_LOCAL = ZoneInfo('America/Mexico_City')
    fecha_default = datetime.now(TZ_LOCAL).strftime('%d/%m/%Y')
    return render_template('expediente/reg_enf_recuperacion.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           patient=patient,
                           reg=reg,
                           puede_editar=puede_editar,
                           fecha_default=fecha_default)


# ---------------------------------------------------------------------------
# Nota post-quirúrgica
# ---------------------------------------------------------------------------
_NPQ_FIELDS = [
    'nombre_medico', 'nombre_anestesiologo', 'nombre_instrumentista',
    'nombre_ayudante', 'nombre_circulante',
    'diagnostico_preop', 'diagnostico_postop', 'operacion_realizada',
    'tecnica_quirurgica', 'hallazgos',
    'duracion', 'sangrado_estimado', 'diuresis',
    'fluidos_administrados', 'transfusiones',
    'reporte_gasas', 'incidentes_accidentes', 'servicios_aux_transop',
    'complicaciones', 'muestra_biopsica',
    'estado_postquirurgico', 'plan_postquirurgico', 'pronostico',
]


@expediente_bp.route('/<expediente_id>/nota-postquirurgica', methods=['GET', 'POST'])
@login_required
@permission_required('view_encounter')
def nota_postquirurgica(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient
    nota = expediente.nota_postquirurgica
    puede_editar = current_user.has_permission('edit_expediente_clinico')

    if request.method == 'POST':
        if not puede_editar:
            flash('No tienes permiso para editar la nota post-quirúrgica.', 'danger')
            return redirect(url_for('expediente.nota_postquirurgica', expediente_id=expediente_id))
        if nota and nota.firmado:
            flash('Este documento ya fue firmado y no puede modificarse.', 'warning')
            return redirect(url_for('expediente.nota_postquirurgica', expediente_id=expediente_id))
        is_new = nota is None
        if is_new:
            nota = NotaPostquirurgica(expediente_id=expediente_id, created_by=current_user.id)
            db.session.add(nota)

        for field in _NPQ_FIELDS:
            val = request.form.get(field, '').strip()
            setattr(nota, field, val or None)

        fecha_str = request.form.get('fecha_elaboracion', '').strip()
        if fecha_str:
            try:
                nota.fecha_elaboracion = datetime.strptime(fecha_str, '%Y-%m-%dT%H:%M')
            except ValueError:
                flash('Formato de fecha inválido, no se actualizó la fecha.', 'warning')

        db.session.flush()
        _audit('CREATE' if is_new else 'UPDATE', 'notas_postquirurgicas', nota.id)
        db.session.commit()
        flash('Nota post-quirúrgica guardada.', 'success')
        return redirect(url_for('expediente.nota_postquirurgica', expediente_id=expediente_id, _firma=1))

    fecha_default = datetime.now(TZ_LOCAL).strftime('%Y-%m-%dT%H:%M')
    diagnostico_default = internamiento.diagnostico_ingreso or ''

    return render_template('expediente/nota_postquirurgica.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           patient=patient,
                           nota=nota,
                           nombre_medico_default=_nombre_medico_default(internamiento),
                           fecha_default=fecha_default,
                           diagnostico_default=diagnostico_default,
                           puede_editar=puede_editar,
                           abrir_firma=bool(request.args.get('_firma')))


# ---------------------------------------------------------------------------
# Nota de egreso
# ---------------------------------------------------------------------------
_NE_FIELDS = [
    'motivo_egreso', 'diagnostico_definitivo', 'resumen_clinico',
    'condicion_egreso', 'pronostico', 'problemas_pendientes',
    'plan_terapeutico', 'indicaciones_control', 'nombre_medico',
]


@expediente_bp.route('/<expediente_id>/nota-egreso', methods=['GET', 'POST'])
@login_required
@permission_required('view_encounter')
def nota_egreso(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient
    nota = expediente.nota_egreso
    puede_editar = current_user.has_permission('edit_expediente_clinico')

    if request.method == 'POST':
        if not puede_editar:
            flash('No tienes permiso para editar la nota de egreso.', 'danger')
            return redirect(url_for('expediente.nota_egreso', expediente_id=expediente_id))
        if nota and nota.firmado:
            flash('Este documento ya fue firmado y no puede modificarse.', 'warning')
            return redirect(url_for('expediente.nota_egreso', expediente_id=expediente_id))
        is_new = nota is None
        if is_new:
            nota = NotaEgreso(expediente_id=expediente_id, created_by=current_user.id)
            db.session.add(nota)

        for field in _NE_FIELDS:
            val = request.form.get(field, '').strip()
            setattr(nota, field, val or None)

        fecha_str = request.form.get('fecha_hora', '').strip()
        if fecha_str:
            try:
                nota.fecha_hora = datetime.strptime(fecha_str, '%Y-%m-%dT%H:%M')
            except ValueError:
                flash('Formato de fecha inválido, no se actualizó la fecha.', 'warning')

        db.session.flush()
        _audit('CREATE' if is_new else 'UPDATE', 'notas_egreso', nota.id)
        db.session.commit()
        flash('Nota de egreso guardada.', 'success')
        return redirect(url_for('expediente.nota_egreso', expediente_id=expediente_id, _firma=1))

    # Pre-llenar fecha de egreso desde el internamiento (si ya egresó)
    if nota and nota.fecha_hora:
        fecha_default = nota.fecha_hora.strftime('%Y-%m-%dT%H:%M')
    elif internamiento.fecha_egreso:
        fe = internamiento.fecha_egreso
        if fe.tzinfo is None:

            fe = fe.replace(tzinfo=_tz.utc)
        fecha_default = fe.astimezone(TZ_LOCAL).strftime('%Y-%m-%dT%H:%M')
    else:
        fecha_default = datetime.now(TZ_LOCAL).strftime('%Y-%m-%dT%H:%M')

    return render_template('expediente/nota_egreso.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           patient=patient,
                           nota=nota,
                           motivos=NotaEgreso.MOTIVOS,
                           nombre_medico_default=_nombre_medico_default(internamiento),
                           fecha_default=fecha_default,
                           diagnostico_default=internamiento.diagnostico_ingreso or '',
                           puede_editar=puede_editar,
                           abrir_firma=bool(request.args.get('_firma')))


# ---------------------------------------------------------------------------
# Otros documentos (estudios preoperatorios, labs, imágenes, etc.)
# ---------------------------------------------------------------------------
@expediente_bp.route('/<expediente_id>/otros-documentos', methods=['GET', 'POST'])
@login_required
@permission_required('view_encounter')
def otros_documentos(expediente_id):
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient

    puede_editar = current_user.has_permission('edit_expediente_clinico') or \
                   current_user.has_permission('edit_expediente_admision')

    if request.method == 'POST':
        if not puede_editar:
            flash('No tienes permiso para subir documentos.', 'danger')
            return redirect(url_for('expediente.otros_documentos', expediente_id=expediente_id))
        nombre = request.form.get('nombre', '').strip()
        archivo = request.files.get('archivo')

        if not nombre:
            flash('El nombre del documento es requerido.', 'danger')
            return redirect(url_for('expediente.otros_documentos', expediente_id=expediente_id))

        if not archivo or not archivo.filename:
            flash('Seleccione un archivo.', 'danger')
            return redirect(url_for('expediente.otros_documentos', expediente_id=expediente_id))

        if not _allowed_file(archivo.filename):
            flash('Tipo de archivo no permitido. Use JPG, PNG, WEBP o PDF.', 'danger')
            return redirect(url_for('expediente.otros_documentos', expediente_id=expediente_id))

        upload_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], 'otros_docs', expediente_id)
        os.makedirs(upload_dir, exist_ok=True)

        ext = archivo.filename.rsplit('.', 1)[-1].lower()
        stored_name = f'{uuid_mod.uuid4()}.{ext}'
        archivo.save(os.path.join(upload_dir, stored_name))

        doc = OtroDocumento(
            expediente_id=expediente_id,
            nombre=nombre,
            filename=stored_name,
            original_filename=secure_filename(archivo.filename),
            created_by=current_user.id,
        )
        db.session.add(doc)
        db.session.flush()
        _audit('CREATE', 'otros_documentos', doc.id)
        db.session.commit()
        flash('Documento cargado correctamente.', 'success')
        return redirect(url_for('expediente.otros_documentos', expediente_id=expediente_id))

    docs = (OtroDocumento.query
            .filter_by(expediente_id=expediente_id)
            .order_by(OtroDocumento.created_at.desc())
            .all())

    return render_template('expediente/otros_documentos.html',
                           expediente=expediente,
                           internamiento=internamiento,
                           patient=patient,
                           docs=docs,
                           puede_editar=puede_editar)


@expediente_bp.route('/<expediente_id>/otros-documentos/<doc_id>/ver')
@login_required
@permission_required('view_encounter')
def otro_doc_ver(expediente_id, doc_id):
    doc = OtroDocumento.query.get_or_404(doc_id)
    if doc.expediente_id != expediente_id:
        abort(404)
    upload_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], 'otros_docs', expediente_id)
    return send_from_directory(upload_dir, doc.filename,
                               download_name=doc.original_filename or doc.filename)


@expediente_bp.route('/<expediente_id>/otros-documentos/<doc_id>/eliminar', methods=['POST'])
@login_required
@permission_required('view_encounter')
def otro_doc_eliminar(expediente_id, doc_id):
    if not (current_user.has_permission('edit_expediente_clinico') or
            current_user.has_permission('edit_expediente_admision')):
        flash('No tienes permiso para eliminar documentos.', 'danger')
        return redirect(url_for('expediente.otros_documentos', expediente_id=expediente_id))
    doc = OtroDocumento.query.get_or_404(doc_id)
    if doc.expediente_id != expediente_id:
        abort(404)
    upload_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], 'otros_docs', expediente_id)
    filepath = os.path.join(upload_dir, doc.filename)
    if os.path.exists(filepath):
        os.remove(filepath)
    doc_id_eliminado = doc.id
    doc_old_values = {'nombre': doc.nombre, 'filename': doc.filename}
    db.session.delete(doc)
    _audit('DELETE', 'otros_documentos', doc_id_eliminado, old_values=doc_old_values)
    db.session.commit()
    flash('Documento eliminado.', 'success')
    return redirect(url_for('expediente.otros_documentos', expediente_id=expediente_id))


# ── PDFs Fase 6 — Registros Enfermería (modo "en blanco" para llenar a mano) ──
# Decisión: el sistema reemplaza el formato en papel solo a nivel de impresión.
# Las tablas complejas (quirófano 50×27, hospitalización 53×25, recuperación)
# NO se digitalizan ahora; el PDF trae header con datos del paciente + tabla
# vacía para llenar a mano. Si la enfermera ya guardó el formulario digital,
# este PDF lo ignora (siempre en blanco) por decisión documentada en el plan.

def _reg_enf_pdf(expediente_id, template_name, filename_prefix, web_route):
    """Helper común para los 3 PDFs Fase 6 (quirófano/hospitalización/recuperación)."""
    expediente = ExpedienteMedico.query.get_or_404(expediente_id)
    internamiento = expediente.internamiento
    patient = internamiento.patient
    try:
        _audit('PRINT', 'expedientes', expediente.id)
        db.session.commit()
        return _pdf_response(
            f'expediente/{template_name}',
            f'{filename_prefix}_{expediente.numero}.pdf',
            expediente=expediente,
            internamiento=internamiento,
            patient=patient,
        )
    except Exception as e:
        current_app.logger.exception(f'PDF {filename_prefix} falló')
        flash(f'No se pudo generar el PDF: {type(e).__name__}', 'danger')
        return redirect(url_for(f'expediente.{web_route}', expediente_id=expediente_id))


@expediente_bp.route('/<expediente_id>/enfermeria/quirofano/pdf')
@login_required
@permission_required('view_encounter')
def reg_enf_quirofano_pdf(expediente_id):
    return _reg_enf_pdf(expediente_id, 'reg_enf_quirofano_pdf.html',
                        'reg_enf_quirofano', 'reg_enf_quirofano')


@expediente_bp.route('/<expediente_id>/enfermeria/hospitalizacion/pdf')
@login_required
@permission_required('view_encounter')
def reg_enf_hospitalizacion_pdf(expediente_id):
    return _reg_enf_pdf(expediente_id, 'reg_enf_hospitalizacion_pdf.html',
                        'reg_enf_hospitalizacion', 'reg_enf_hospitalizacion')


@expediente_bp.route('/<expediente_id>/enfermeria/recuperacion/pdf')
@login_required
@permission_required('view_encounter')
def reg_enf_recuperacion_pdf(expediente_id):
    return _reg_enf_pdf(expediente_id, 'reg_enf_recuperacion_pdf.html',
                        'reg_enf_recuperacion', 'reg_enf_recuperacion')
