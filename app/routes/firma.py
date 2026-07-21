"""
Rutas del módulo de firma electrónica.
- Firma médico: setup PIN, firmar nota, crear corrección
- Firma paciente: página tablet, página pública QR
"""
import hashlib
import json
import os
import io
import base64
import uuid
from datetime import datetime, timedelta

import bcrypt
import qrcode
from flask import (Blueprint, render_template, request, jsonify,
                   redirect, url_for, flash, current_app, abort)
from flask_login import login_required, current_user
from app.utils.decorators import permission_required

from app import db, TZ_LOCAL
from app.models.firma import FirmaElectronica, CorreccionNota, FirmaConsentimiento
from app.models.expediente import (
    ExpedienteMedico, HistoriaClinica, NotaIngreso, NotaEvolucion,
    OrdenMedica, NotaPreanestesica, NotaPrequirurgica,
    NotaPostquirurgica, NotaEgreso,
)

firma_bp = Blueprint('firma', __name__, url_prefix='/firma')

# ---------------------------------------------------------------------------
# Mapa: slug → (Modelo, campos para hash)
# ---------------------------------------------------------------------------
NOTA_MAP = {
    'historia_clinica':   HistoriaClinica,
    'nota_ingreso':       NotaIngreso,
    'nota_evolucion':     NotaEvolucion,
    'orden_medica':       OrdenMedica,
    'nota_preanestesica': NotaPreanestesica,
    'nota_prequirurgica': NotaPrequirurgica,
    'nota_postquirurgica': NotaPostquirurgica,
    'nota_egreso':        NotaEgreso,
}

CAMPOS_HASH = {
    'historia_clinica':    lambda n: f"{n.motivo_consulta}|{n.diagnosticos}|{n.nombre_medico}",
    'nota_ingreso':        lambda n: f"{n.contenido}|{n.nombre_medico}",
    'nota_evolucion':      lambda n: f"{n.contenido}|{n.nombre_medico}",
    'orden_medica':        lambda n: f"{n.contenido}|{n.nombre_medico}",
    'nota_preanestesica':  lambda n: f"{n.plan}|{n.tipo_anestesia}|{n.nombre_medico}",
    'nota_prequirurgica':  lambda n: f"{n.procedimiento_planeado}|{n.diagnostico_preop}|{n.nombre_medico}",
    'nota_postquirurgica': lambda n: f"{n.operacion_realizada}|{n.tecnica_quirurgica}|{n.nombre_medico}",
    'nota_egreso':         lambda n: f"{n.resumen_clinico}|{n.diagnostico_definitivo}|{n.nombre_medico}",
}

TIPOS_CONSENTIMIENTO = [
    'hospitalizacion',
    'no_consentimiento',
    'anestesia',
    'procedimiento',
]


def _sha256(texto: str) -> str:
    return hashlib.sha256(texto.encode('utf-8')).hexdigest()


def _now():
    return datetime.now(TZ_LOCAL).replace(tzinfo=None)


# ---------------------------------------------------------------------------
# ── FIRMA MÉDICO ─────────────────────────────────────────────────────────
# ---------------------------------------------------------------------------

@firma_bp.route('/setup-pin', methods=['GET', 'POST'])
@login_required
def setup_pin():
    # NOTA: el PIN de firma es compartido por dos flujos — firma clínica
    # (médicos) y firma de bitácoras (enfermería, vía fill_bitacoras). Por eso
    # configurar el PIN NO se restringe a edit_expediente_clinico: el gate de
    # autorización va en firmar_nota / nueva_correccion (el acto clínico), no
    # en configurar el PIN (que no firma nada por sí mismo).
    if not current_user.has_role('admin') and current_user.pin_firma:
        flash('El PIN de firma ya está configurado. Contacta al administrador para cambiarlo.', 'warning')
        return redirect(url_for('main.dashboard'))
    if request.method == 'POST':
        pin = request.form.get('pin', '').strip()
        confirm = request.form.get('confirm', '').strip()
        if len(pin) != 4 or not pin.isdigit():
            flash('El PIN debe ser numérico y tener exactamente 4 dígitos.', 'danger')
            return redirect(url_for('firma.setup_pin'))
        if pin != confirm:
            flash('Los PINs no coinciden.', 'danger')
            return redirect(url_for('firma.setup_pin'))
        hashed = bcrypt.hashpw(pin.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
        current_user.pin_firma = hashed
        db.session.commit()
        flash('PIN de firma configurado correctamente.', 'success')
        return redirect(url_for('main.dashboard'))
    return render_template('firma/setup_pin.html')


@firma_bp.route('/firmar-nota', methods=['POST'])
@login_required
@permission_required('edit_expediente_clinico')
def firmar_nota():
    """AJAX: valida PIN y firma la nota."""
    data = request.get_json()
    nota_tipo = data.get('nota_tipo')
    nota_id   = data.get('nota_id')
    pin       = data.get('pin', '')

    if nota_tipo not in NOTA_MAP:
        return jsonify(ok=False, error='Tipo de nota inválido.'), 400

    # Verificar PIN
    if not current_user.pin_firma:
        return jsonify(ok=False, error='No tienes PIN de firma configurado. Ve a tu perfil.'), 403
    if not bcrypt.checkpw(pin.encode('utf-8'), current_user.pin_firma.encode('utf-8')):
        return jsonify(ok=False, error='PIN incorrecto.'), 403

    Modelo = NOTA_MAP[nota_tipo]
    nota = db.session.get(Modelo, nota_id)
    if not nota:
        return jsonify(ok=False, error='Nota no encontrada.'), 404
    if nota.firmado:
        return jsonify(ok=False, error='Esta nota ya está firmada.'), 409

    # Generar hash del contenido
    texto = CAMPOS_HASH[nota_tipo](nota)
    h = _sha256(texto)

    nota.firmado        = True
    nota.firmado_at     = _now()
    nota.firmado_por_id = current_user.id
    nota.firma_hash     = h

    db.session.add(FirmaElectronica(
        user_id    = current_user.id,
        nota_tipo  = nota_tipo,
        nota_id    = nota_id,
        firma_hash = h,
        ip_address = request.remote_addr,
        signed_at  = _now(),
    ))
    db.session.commit()
    return jsonify(ok=True,
                   firmado_por=current_user.nombre_completo,
                   firmado_at=nota.firmado_at.strftime('%d/%m/%Y %H:%M'))


@firma_bp.route('/correccion/<nota_tipo>/<nota_id>', methods=['GET', 'POST'])
@login_required
@permission_required('edit_expediente_clinico')
def nueva_correccion(nota_tipo, nota_id):
    if nota_tipo not in NOTA_MAP:
        abort(404)
    Modelo = NOTA_MAP[nota_tipo]
    nota = db.session.get(Modelo, nota_id)
    if not nota or not nota.firmado:
        abort(404)

    # Obtener el expediente para saber a dónde regresar
    expediente = db.session.get(ExpedienteMedico, nota.expediente_id)

    if request.method == 'POST':
        motivo   = request.form.get('motivo', '').strip()
        contenido = request.form.get('contenido', '').strip()
        pin      = request.form.get('pin', '').strip()

        if not motivo or not contenido:
            flash('El motivo y el contenido son obligatorios.', 'danger')
            return render_template('firma/nueva_correccion.html',
                                   nota=nota, nota_tipo=nota_tipo, expediente=expediente)

        if not current_user.pin_firma:
            flash('No tienes PIN de firma configurado.', 'danger')
            return redirect(url_for('firma.setup_pin'))

        if not bcrypt.checkpw(pin.encode('utf-8'), current_user.pin_firma.encode('utf-8')):
            flash('PIN incorrecto.', 'danger')
            return render_template('firma/nueva_correccion.html',
                                   nota=nota, nota_tipo=nota_tipo, expediente=expediente)

        h = _sha256(f"{motivo}|{contenido}|{current_user.id}")
        ahora = _now()
        corr = CorreccionNota(
            nota_tipo      = nota_tipo,
            nota_id        = nota_id,
            motivo         = motivo,
            contenido      = contenido,
            firmado        = True,
            firmado_at     = ahora,
            firmado_por_id = current_user.id,
            firma_hash     = h,
            created_by     = current_user.id,
            created_at     = ahora,
        )
        db.session.add(corr)
        db.session.commit()
        flash('Corrección agregada y firmada correctamente.', 'success')
        return redirect(url_for('expediente.hub', expediente_id=expediente.id))

    return render_template('firma/nueva_correccion.html',
                           nota=nota, nota_tipo=nota_tipo, expediente=expediente)


# ---------------------------------------------------------------------------
# ── FIRMA PACIENTE ───────────────────────────────────────────────────────
# ---------------------------------------------------------------------------

@firma_bp.route('/consentimientos/<expediente_id>', methods=['GET', 'POST'])
@login_required
def firma_paciente(expediente_id):
    expediente = db.session.get(ExpedienteMedico, expediente_id)
    if not expediente:
        abort(404)
    internamiento = expediente.internamiento
    paciente      = internamiento.patient

    # ¿Ya tiene firma activa?
    firma_existente = (FirmaConsentimiento.query
                       .filter_by(expediente_id=expediente_id)
                       .order_by(FirmaConsentimiento.signed_at.desc())
                       .first())

    if request.method == 'POST':
        nombre_firmante  = request.form.get('nombre_firmante', '').strip()
        parentesco       = request.form.get('parentesco', 'Paciente').strip()
        firma_imagen     = request.form.get('firma_imagen', '').strip()
        familiar_nombre  = request.form.get('familiar_nombre', '').strip()
        familiar_firma   = request.form.get('familiar_firma', '').strip()
        testigo1_nombre  = request.form.get('testigo1_nombre', '').strip()
        testigo1_firma   = request.form.get('testigo1_firma', '').strip()
        testigo2_nombre  = request.form.get('testigo2_nombre', '').strip()
        testigo2_firma   = request.form.get('testigo2_firma', '').strip()

        if not nombre_firmante:
            flash('El nombre del paciente o firmante es requerido.', 'danger')
            return redirect(url_for('firma.firma_paciente', expediente_id=expediente_id))

        now   = _now()
        token = str(uuid.uuid4())
        fc = FirmaConsentimiento(
            expediente_id    = expediente_id,
            internamiento_id = internamiento.id,
            nombre_firmante  = nombre_firmante,
            parentesco       = parentesco,
            firma_imagen     = firma_imagen or None,
            familiar_nombre  = familiar_nombre or None,
            familiar_firma   = familiar_firma or None,
            testigo1_nombre  = testigo1_nombre or None,
            testigo1_firma   = testigo1_firma or None,
            testigo2_nombre  = testigo2_nombre or None,
            testigo2_firma   = testigo2_firma or None,
            documentos_json  = json.dumps(TIPOS_CONSENTIMIENTO),
            token_acceso     = token,
            ip_address       = request.remote_addr,
            signed_at        = now,
            expires_at       = now + timedelta(hours=72),
        )
        db.session.add(fc)
        db.session.commit()
        flash('Consentimientos firmados correctamente.', 'success')
        return redirect(url_for('expediente.consentimientos_hub', expediente_id=expediente_id))

    # Generar QR apuntando a la página pública
    qr_url   = url_for('firma.consentimientos_publicos_preview',
                       expediente_id=expediente_id, _external=True)
    qr_img   = qrcode.make(qr_url)
    buf      = io.BytesIO()
    qr_img.save(buf, format='PNG')
    qr_b64   = base64.b64encode(buf.getvalue()).decode('utf-8')

    return render_template('firma/firma_paciente.html',
                           expediente=expediente,
                           paciente=paciente,
                           internamiento=internamiento,
                           firma_existente=firma_existente,
                           qr_b64=qr_b64,
                           tipos=TIPOS_CONSENTIMIENTO)


@firma_bp.route('/c/<token>')
def consentimientos_publicos(token):
    """Página pública accesible via QR — sin login."""
    fc = FirmaConsentimiento.query.filter_by(token_acceso=token).first_or_404()
    if fc.expires_at and _now() > fc.expires_at:
        abort(410)  # Gone — enlace expirado (72h TTL)
    expediente    = db.session.get(ExpedienteMedico, fc.expediente_id)
    internamiento = expediente.internamiento
    paciente      = internamiento.patient
    docs          = json.loads(fc.documentos_json)
    return render_template('firma/consentimientos_publicos.html',
                           fc=fc, expediente=expediente,
                           paciente=paciente, internamiento=internamiento,
                           docs=docs)


@firma_bp.route('/preview/<expediente_id>')
@login_required
@permission_required('view_encounter')
def consentimientos_publicos_preview(expediente_id):
    """Preview de consentimientos (para el QR antes de firmar)."""
    expediente = db.session.get(ExpedienteMedico, expediente_id)
    if not expediente:
        abort(404)
    internamiento = expediente.internamiento
    paciente      = internamiento.patient
    return render_template('firma/consentimientos_publicos.html',
                           fc=None, expediente=expediente,
                           paciente=paciente, internamiento=internamiento,
                           docs=TIPOS_CONSENTIMIENTO)


@firma_bp.route('/consentimientos/<expediente_id>/upload-escaneado', methods=['POST'])
@login_required
def upload_escaneado(expediente_id):
    firma = (FirmaConsentimiento.query
             .filter_by(expediente_id=expediente_id)
             .order_by(FirmaConsentimiento.signed_at.desc())
             .first_or_404())

    archivo = request.files.get('escaneado')
    if not archivo or not archivo.filename:
        flash('Selecciona un archivo.', 'danger')
        return redirect(url_for('expediente.consentimientos_hub', expediente_id=expediente_id))

    ext = archivo.filename.rsplit('.', 1)[-1].lower() if '.' in archivo.filename else ''
    # M-11: whitelist server-side — no guardar tipos de archivo arbitrarios.
    if ext not in current_app.config['ALLOWED_UPLOAD_EXTENSIONS']:
        flash('Tipo de archivo no permitido. Sube una imagen (JPG/PNG/HEIC) o PDF.', 'danger')
        return redirect(url_for('expediente.consentimientos_hub', expediente_id=expediente_id))
    carpeta = os.path.join(current_app.config['UPLOAD_FOLDER'], 'firmas')
    os.makedirs(carpeta, exist_ok=True)
    if ext in ('jpg', 'jpeg', 'png', 'webp', 'heic', 'heif'):
        from app.utils.images import comprimir_imagen
        data, new_ext = comprimir_imagen(archivo, max_px=1600, quality=82)
        if data:
            nombre = f"firma_esc_{uuid.uuid4()}.{new_ext}"
            with open(os.path.join(carpeta, nombre), 'wb') as fh:
                fh.write(data)
        else:
            nombre = f"firma_esc_{uuid.uuid4()}.{ext}"
            archivo.seek(0)
            archivo.save(os.path.join(carpeta, nombre))
    else:  # pdf — única opción restante tras el whitelist
        nombre = f"firma_esc_{uuid.uuid4()}.{ext}"
        archivo.save(os.path.join(carpeta, nombre))

    firma.escaneado_filename          = nombre
    firma.escaneado_original_filename = archivo.filename
    db.session.commit()
    flash('Escaneado subido correctamente.', 'success')
    return redirect(url_for('expediente.consentimientos_hub', expediente_id=expediente_id))
