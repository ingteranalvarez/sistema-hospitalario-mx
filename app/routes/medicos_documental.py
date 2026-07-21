"""
Blueprint Gestión Documental de Médicos — cédulas, INE, CONACEM, RFC, CURP,
foto profesional para expedientes de aseguradoras GMM.

Las rutas viven bajo `/medicos/<medico_id>/documentos/...`. La entidad `Medico`
sigue manejándose en `medicos_bp` (CRUD); este blueprint es solo el expediente
documental.

Permisos:
- view_medicos_documental   → ver lista/descargar (admin, director_medico, medico, recepcion)
- manage_medicos_documental → subir/reemplazar/marcar vencido (admin, director_medico)
"""
from __future__ import annotations

import io
import os
from datetime import date, datetime

from flask import (Blueprint, render_template, request, redirect, url_for,
                   flash, send_file, abort, current_app, after_this_request)
from flask_login import login_required, current_user

from app import db
from app.models.medico import Medico
from app.models.medico_documento import MedicoDocumento, TIPOS_DOCUMENTO
from app.models.audit import AuditLog
from app.utils.decorators import permission_required
from app.services import medicos_documental as svc


medicos_documental_bp = Blueprint('medicos_documental', __name__,
                                  url_prefix='/medicos')


def _audit(action: str, doc_id, payload: dict | None = None):
    db.session.add(AuditLog(
        user_id=current_user.id,
        action=action,
        table_name='medico_documentos',
        record_id=str(doc_id) if doc_id else None,
        new_values=payload,
        ip_address=request.remote_addr,
    ))


def _parse_fecha_vencimiento(raw: str | None) -> date | None:
    """Acepta DD/MM/YYYY o YYYY-MM-DD. Devuelve None si vacío."""
    if not raw:
        return None
    raw = raw.strip()
    for fmt in ('%d/%m/%Y', '%Y-%m-%d'):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ValueError(f'Fecha inválida: {raw!r}. Usar DD/MM/AAAA.')


def _content_length_ok() -> bool:
    """Cap específico del módulo (20 MB) — más permisivo que el global de 10 MB
    para acomodar escaneos cédula+título en un solo PDF."""
    cl = request.content_length or 0
    return cl <= current_app.config['MEDICOS_DOC_MAX_BYTES']


def _puede_ver_expediente(medico_id: str) -> bool:
    """Reglas de acceso al expediente documental:
    - Con `view_medicos_documental_all` ve cualquier médico (admin, director_medico, recepcion).
    - Sin el `_all` pero con `view_medicos_documental`, solo ve su propio expediente
      (el médico vinculado a su cuenta de usuario via `medico_perfil`).
    """
    if current_user.has_permission('view_medicos_documental_all'):
        return True
    perfil = getattr(current_user, 'medico_perfil', None)
    return bool(perfil and perfil.id == medico_id)


# ── Lista por m\xe9dico ────────────────────────────────────────────────────────

@medicos_documental_bp.route('/<medico_id>/documentos/')
@login_required
@permission_required('view_medicos_documental')
def index(medico_id):
    if not _puede_ver_expediente(medico_id):
        abort(403)
    medico = Medico.query.get_or_404(medico_id)
    estado = svc.compute_estado_documental(medico)
    historico = (MedicoDocumento.query
                 .filter_by(medico_id=medico.id, activo=False)
                 .order_by(MedicoDocumento.fecha_carga.desc())
                 .limit(50)
                 .all())
    return render_template(
        'medicos_documental/index.html',
        medico=medico,
        estado=estado,
        historico=historico,
        tipos_requeridos=svc.TIPOS_REQUERIDOS_GMM,
        documento_grupos=svc.DOCUMENTO_GRUPOS,
        tipos_todos=TIPOS_DOCUMENTO,
        TIPO_LABEL=svc.TIPO_LABEL,
        puede_editar=current_user.has_permission('manage_medicos_documental'),
    )


# ── Upload ────────────────────────────────────────────────────────────────────

@medicos_documental_bp.route('/<medico_id>/documentos/upload', methods=['POST'])
@login_required
@permission_required('manage_medicos_documental')
def upload(medico_id):
    medico = Medico.query.get_or_404(medico_id)

    if not _content_length_ok():
        flash(f'Archivo demasiado grande (máx '
              f'{current_app.config["MEDICOS_DOC_MAX_BYTES"] // (1024*1024)} MB).', 'error')
        return redirect(url_for('medicos_documental.index', medico_id=medico.id))

    tipo = (request.form.get('tipo') or '').strip()
    if tipo not in TIPOS_DOCUMENTO:
        flash('Tipo de documento inválido.', 'error')
        return redirect(url_for('medicos_documental.index', medico_id=medico.id))

    notas = (request.form.get('notas') or '').strip() or None
    file_storage = request.files.get('archivo')

    try:
        venc = _parse_fecha_vencimiento(request.form.get('fecha_vencimiento'))
    except ValueError as e:
        flash(str(e), 'error')
        return redirect(url_for('medicos_documental.index', medico_id=medico.id))

    try:
        doc = svc.save_documento(
            medico=medico, tipo=tipo, file_storage=file_storage,
            uploaded_by=current_user.id, fecha_vencimiento=venc, notas=notas,
        )
    except ValueError as e:
        flash(str(e), 'error')
        return redirect(url_for('medicos_documental.index', medico_id=medico.id))

    db.session.flush()  # asegura doc.id antes del audit
    _audit('CREATE', doc.id, {
        'medico_id': medico.id,
        'tipo': tipo,
        'archivo_path': doc.archivo_path,
        'nombre_original': doc.nombre_original,
        'fecha_vencimiento': venc.isoformat() if venc else None,
    })
    db.session.commit()
    flash(f'Documento "{tipo}" cargado para Dr. {medico.nombre_completo}.', 'success')
    return redirect(url_for('medicos_documental.index', medico_id=medico.id))


# ── Reemplazo ────────────────────────────────────────────────────────────────

@medicos_documental_bp.route('/<medico_id>/documentos/<doc_id>/replace', methods=['POST'])
@login_required
@permission_required('manage_medicos_documental')
def replace(medico_id, doc_id):
    doc = MedicoDocumento.query.filter_by(id=doc_id, medico_id=medico_id, activo=True).first_or_404()

    if not _content_length_ok():
        flash('Archivo demasiado grande.', 'error')
        return redirect(url_for('medicos_documental.index', medico_id=medico_id))

    file_storage = request.files.get('archivo')
    notas = (request.form.get('notas') or '').strip() or None

    try:
        venc = _parse_fecha_vencimiento(request.form.get('fecha_vencimiento'))
    except ValueError as e:
        flash(str(e), 'error')
        return redirect(url_for('medicos_documental.index', medico_id=medico_id))

    try:
        new_doc = svc.replace_documento(
            old_doc=doc, file_storage=file_storage,
            uploaded_by=current_user.id, fecha_vencimiento=venc, notas=notas,
        )
    except ValueError as e:
        flash(str(e), 'error')
        return redirect(url_for('medicos_documental.index', medico_id=medico_id))

    db.session.flush()
    _audit('REPLACE', new_doc.id, {
        'medico_id': medico_id,
        'tipo': doc.tipo,
        'replaces_doc_id': doc.id,
        'archivo_path': new_doc.archivo_path,
        'fecha_vencimiento': venc.isoformat() if venc else None,
    })
    db.session.commit()
    flash(f'Documento "{doc.tipo}" reemplazado.', 'success')
    return redirect(url_for('medicos_documental.index', medico_id=medico_id))


# ── Marcar vencido / dar de baja ──────────────────────────────────────────────

@medicos_documental_bp.route('/<medico_id>/documentos/<doc_id>/mark-vencido', methods=['POST'])
@login_required
@permission_required('manage_medicos_documental')
def mark_vencido(medico_id, doc_id):
    doc = MedicoDocumento.query.filter_by(id=doc_id, medico_id=medico_id, activo=True).first_or_404()
    motivo = (request.form.get('motivo') or '').strip() or None

    svc.mark_vencido(doc, motivo)
    _audit('DELETE', doc.id, {
        'medico_id': medico_id,
        'tipo': doc.tipo,
        'motivo': motivo,
    })
    db.session.commit()
    flash(f'Documento "{doc.tipo}" marcado como vencido.', 'warning')
    return redirect(url_for('medicos_documental.index', medico_id=medico_id))


# ── Export Paquete GMM ───────────────────────────────────────────────────────

@medicos_documental_bp.route('/documentos/export-gmm')
@login_required
@permission_required('manage_medicos_documental')
def export_gmm():
    """ZIP con el listado GNP (Excel) + carpeta por médico con sus PDFs."""
    medicos = (Medico.query
               .filter_by(activo=True, activo_aseguradora=True)
               .order_by(Medico.apellido_paterno, Medico.nombre).all())
    if not medicos:
        flash('No hay médicos marcados como activos para aseguradoras (GMM).', 'warning')
        return redirect(url_for('medicos.list_medicos'))

    tmp_path = svc.build_paquete_gmm_zip_file(medicos)
    _audit('EXPORT', None, {'medicos_count': len(medicos),
                            'medico_ids': [m.id for m in medicos]})
    db.session.commit()

    @after_this_request
    def _cleanup(response):
        try:
            os.unlink(tmp_path)
        except OSError as exc:
            current_app.logger.warning(f'No se pudo borrar tmp ZIP {tmp_path}: {exc}')
        return response

    org_slug = current_app.config.get('HMS_ORG_NAME', 'Sistema Hospitalario MX')
    org_slug = ''.join(ch if ch.isalnum() else '_' for ch in org_slug).strip('_') or 'Sistema_Hospitalario_MX'
    nombre = f'Paquete_GMM_{org_slug}_{datetime.now().strftime("%Y%m%d")}.zip'
    return send_file(tmp_path, mimetype='application/zip',
                     as_attachment=True, download_name=nombre)


# ── Descarga ──────────────────────────────────────────────────────────────────

@medicos_documental_bp.route('/<medico_id>/documentos/<doc_id>/download')
@login_required
@permission_required('view_medicos_documental')
def download(medico_id, doc_id):
    if not _puede_ver_expediente(medico_id):
        abort(403)
    doc = MedicoDocumento.query.filter_by(id=doc_id, medico_id=medico_id).first_or_404()
    abs_path = svc.abs_path_for(doc)
    if not os.path.isfile(abs_path):
        abort(404)
    _audit('PRINT', doc.id, {'medico_id': medico_id, 'tipo': doc.tipo})
    db.session.commit()
    return send_file(abs_path, as_attachment=True,
                     download_name=doc.nombre_original or os.path.basename(abs_path))
