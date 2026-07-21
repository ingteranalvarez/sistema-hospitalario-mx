"""
Servicio del módulo Gestión Documental de Médicos.

Concentra:
- Cálculo del semáforo verde/ámbar/rojo por tipo y global por médico.
- Persistencia de archivos en `MEDICOS_UPLOAD_DIR/<medico_id>/<tipo>_<ts>.<ext>`.
- Reemplazo (soft-delete del previo + alta del nuevo) y marca de vencido.

El expediente documental separa:
- indispensables: cédula profesional, título profesional, identificación oficial
  mexicana y CURP;
- según aplique: cédula/título de especialidad y CONACEM cuando el médico tiene
  especialidad registrada;
- opcionales deseados: foto profesional y constancia fiscal.

`paquete_consolidado` es un PDF unificado escaneado en lotes históricos que
aún no se ha desglosado. Cuando existe ese tipo
activo, los tipos individuales faltantes cuentan como "ámbar (en consolidado)"
— el documento físico existe, solo falta separarlo en el sistema.
"""
from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename
from flask import current_app

from app import db, TZ_LOCAL
from app.models.medico import Medico
from app.models.medico_documento import MedicoDocumento, TIPOS_DOCUMENTO


def _hoy_local() -> date:
    """`date.today()` usa la TZ del SO. En Mac local es CDMX; en server prod es
    UTC (Docker/systemd). Para que el semáforo y los avisos por vencer reflejen
    "hoy" en horario CDMX siempre, normalizamos explícitamente vía TZ_LOCAL."""
    return datetime.now(TZ_LOCAL).date()


TIPOS_INDISPENSABLES = [
    'cedula_profesional',
    'titulo_profesional',
    'ine',
    'curp_pdf',
]

TIPOS_SEGUN_APLIQUE_ESPECIALIDAD = [
    'cedula_especialidad',
    'titulo_especialidad',
    'conacem',
]

TIPOS_OPCIONALES_DESEADOS = [
    'foto_profesional',
    'rfc_constancia',
]

# Compatibilidad con imports/scripts existentes: ahora representa los documentos
# que pueden afectar el semáforo global del expediente.
TIPOS_REQUERIDOS_GMM = (
    TIPOS_INDISPENSABLES + TIPOS_SEGUN_APLIQUE_ESPECIALIDAD
)

DOCUMENTO_GRUPOS = [
    {
        'key': 'indispensables',
        'titulo': 'Indispensables para recibir expediente',
        'descripcion': 'Sin estos documentos el expediente no debe considerarse completo.',
        'tipos': TIPOS_INDISPENSABLES,
        'afecta_global': True,
    },
    {
        'key': 'segun_aplique',
        'titulo': 'Según aplique por especialidad',
        'descripcion': 'Requeridos cuando el médico tiene especialidad registrada.',
        'tipos': TIPOS_SEGUN_APLIQUE_ESPECIALIDAD,
        'afecta_global': True,
    },
    {
        'key': 'opcionales',
        'titulo': 'Opcionales deseados',
        'descripcion': 'Útiles para aseguradoras, directorio y administración; no bloquean el expediente.',
        'tipos': TIPOS_OPCIONALES_DESEADOS,
        'afecta_global': False,
    },
]

# Etiquetas legibles por tipo — centralizado para que UI, scripts y export GMM
# consuman la misma fuente. Para agregar un nuevo tipo basta con tocar este
# diccionario + TIPOS_DOCUMENTO (en el modelo).
TIPO_LABEL = {
    'cedula_profesional':   'Cédula profesional',
    'cedula_especialidad':  'Cédula de especialidad',
    'titulo_profesional':   'Título profesional',
    'titulo_especialidad':  'Título de especialidad',
    'ine':                  'INE / ID oficial mexicana',
    'pasaporte':            'Pasaporte',
    'licencia':             'Licencia',
    'curp_pdf':             'CURP (PDF)',
    'rfc_constancia':       'Constancia de situación fiscal',
    'conacem':              'CONACEM (certificación de especialidad)',
    'foto_profesional':     'Foto profesional',
    'curriculum':           'Currículum',
    'paquete_consolidado':  'Paquete consolidado',
    'otro':                 'Otro',
}

DIAS_PROXIMO_A_VENCER = 60

ALLOWED_EXTS = {'pdf', 'jpg', 'jpeg', 'png', 'webp', 'heic', 'heif'}

ESTADO_VERDE  = 'verde'           # documento activo y vigente
ESTADO_AMBAR  = 'ambar'           # documento activo, próximo a vencer
ESTADO_AMBAR_CONSOLIDADO = 'ambar_consolidado'  # cubierto por paquete_consolidado, falta desglose
ESTADO_VENCIDO = 'vencido'        # documento activo pero ya pasó fecha_vencimiento
ESTADO_ROJO   = 'rojo'            # falta documento
ESTADO_NO_APLICA = 'no_aplica'    # documento condicional que no aplica al médico
ESTADO_OPCIONAL_PENDIENTE = 'opcional_pendiente'  # opcional deseado no cargado

ESPECIALIDADES_NO_ESPECIALISTA = {
    'medicina general',
    'medico general',
    'médico general',
    'general',
}


# ── Sem\xe1foro ────────────────────────────────────────────────────────────────

def _agrupar_por_tipo(docs) -> dict[str, MedicoDocumento]:
    """Dada una lista de docs (ya filtrada activo=True y ordenada por
    fecha_carga desc), devuelve el último por tipo."""
    out: dict[str, MedicoDocumento] = {}
    for d in docs:
        out.setdefault(d.tipo, d)
    return out


def _docs_activos_por_tipo(medico: Medico) -> dict[str, MedicoDocumento]:
    """Último documento activo por tipo (más reciente gana). Hace 1 query por
    médico — para listas grandes prefiere `compute_estado_documental(m,
    docs_precargados=...)`."""
    docs = (MedicoDocumento.query
            .filter_by(medico_id=medico.id, activo=True)
            .order_by(MedicoDocumento.fecha_carga.desc())
            .all())
    return _agrupar_por_tipo(docs)


def _estado_documento(doc: MedicoDocumento) -> str:
    """verde / ámbar (próximo a vencer) / vencido."""
    if not doc.fecha_vencimiento:
        return ESTADO_VERDE
    hoy = _hoy_local()
    if doc.fecha_vencimiento < hoy:
        return ESTADO_VENCIDO
    if (doc.fecha_vencimiento - hoy).days <= DIAS_PROXIMO_A_VENCER:
        return ESTADO_AMBAR
    return ESTADO_VERDE


def medico_requiere_documentos_especialidad(medico: Medico) -> bool:
    """Un médico requiere bloque de especialidad si su ficha ya declara una
    especialidad real o cédula de especialidad. No intentamos inferirlo del
    nombre; `Medicina General` no cuenta como especialidad para CONACEM."""
    especialidad = (medico.especialidad or '').strip()
    tiene_especialidad = bool(
        especialidad and especialidad.lower() not in ESPECIALIDADES_NO_ESPECIALISTA
    )
    return bool(tiene_especialidad or (medico.cedula_especialidad or '').strip())


def tipos_requeridos_para_medico(medico: Medico, requiere_especialidad: bool | None = None) -> list[str]:
    tipos = list(TIPOS_INDISPENSABLES)
    if requiere_especialidad is None:
        requiere_especialidad = medico_requiere_documentos_especialidad(medico)
    if requiere_especialidad:
        tipos.extend(TIPOS_SEGUN_APLIQUE_ESPECIALIDAD)
    return tipos


def tipos_visibles_documental() -> list[str]:
    return (
        TIPOS_INDISPENSABLES +
        TIPOS_SEGUN_APLIQUE_ESPECIALIDAD +
        TIPOS_OPCIONALES_DESEADOS
    )


def compute_estado_documental(medico: Medico, docs_precargados=None) -> dict:
    """
    Devuelve estado por tipo visible + global del médico.

    `docs_precargados`: lista opcional de MedicoDocumento ya filtrados
    (`activo=True`) y ordenados por `fecha_carga.desc()`. Si se pasa, evita la
    query — útil para evitar N+1 en dashboard / lista de médicos.

    Estructura:
        {
          'global': 'verde' | 'ambar' | 'rojo',
          'tipos': {
            'cedula_profesional': {'estado': 'verde', 'doc_id': '...', 'vencimiento': '15/03/2027'},
            ...
          },
          'consolidado': MedicoDocumento | None,
          'extras': [MedicoDocumento, ...]   # tipos cargados fuera de las categorías principales
        }
    """
    by_tipo = (_agrupar_por_tipo(docs_precargados)
               if docs_precargados is not None
               else _docs_activos_por_tipo(medico))
    consolidado = by_tipo.get('paquete_consolidado')

    tipos_out: dict[str, dict] = {}
    contadores = {'verde': 0, 'ambar': 0, 'rojo': 0, 'vencido': 0}

    requiere_especialidad = (
        medico_requiere_documentos_especialidad(medico) or
        any(tipo in by_tipo for tipo in TIPOS_SEGUN_APLIQUE_ESPECIALIDAD)
    )
    tipos_requeridos = set(tipos_requeridos_para_medico(medico, requiere_especialidad))

    for tipo in tipos_visibles_documental():
        afecta_global = tipo in tipos_requeridos
        if tipo in TIPOS_SEGUN_APLIQUE_ESPECIALIDAD and not requiere_especialidad:
            tipos_out[tipo] = {
                'estado': ESTADO_NO_APLICA,
                'requerido': False,
                'afecta_global': False,
                'nota': 'No aplica: el médico no tiene especialidad registrada.',
            }
            continue

        doc = by_tipo.get(tipo)
        if doc:
            est = _estado_documento(doc)
            tipos_out[tipo] = {
                'estado': est,
                'doc_id': doc.id,
                'fecha_carga': doc.fecha_carga,
                'vencimiento': doc.fecha_vencimiento,
                'nombre_original': doc.nombre_original,
                'requerido': afecta_global,
                'afecta_global': afecta_global,
            }
            # vencido cuenta como rojo en el global; ambar próximo-a-vencer separado
            if afecta_global:
                if est == ESTADO_VERDE:
                    contadores['verde'] += 1
                elif est == ESTADO_AMBAR:
                    contadores['ambar'] += 1
                else:  # vencido
                    contadores['vencido'] += 1
        elif consolidado and afecta_global:
            tipos_out[tipo] = {
                'estado': ESTADO_AMBAR_CONSOLIDADO,
                'doc_id': consolidado.id,
                'fecha_carga': consolidado.fecha_carga,
                'vencimiento': None,
                'nombre_original': consolidado.nombre_original,
                'requerido': True,
                'afecta_global': True,
                'nota': 'Cubierto por paquete consolidado — pendiente desglose',
            }
            contadores['ambar'] += 1
        elif afecta_global:
            tipos_out[tipo] = {
                'estado': ESTADO_ROJO,
                'requerido': True,
                'afecta_global': True,
            }
            contadores['rojo'] += 1
        else:
            tipos_out[tipo] = {
                'estado': ESTADO_OPCIONAL_PENDIENTE,
                'requerido': False,
                'afecta_global': False,
            }

    # Global
    if contadores['rojo'] == 0 and contadores['vencido'] == 0 and contadores['ambar'] == 0:
        glob = ESTADO_VERDE
    elif contadores['rojo'] == 0 and contadores['vencido'] == 0:
        glob = ESTADO_AMBAR
    else:
        glob = ESTADO_ROJO

    # Tipos extras cargados (por ejemplo pasaporte, licencia, currículum): se
    # listan, no afectan global.
    visibles = set(tipos_visibles_documental())
    extras = [d for tipo, d in by_tipo.items()
              if tipo not in visibles and tipo != 'paquete_consolidado']

    return {
        'global': glob,
        'tipos': tipos_out,
        'consolidado': consolidado,
        'extras': extras,
        'contadores': contadores,
        'requiere_especialidad': requiere_especialidad,
        'tipos_requeridos': list(tipos_requeridos),
    }


def medicos_con_documentos_por_vencer(dias: int = DIAS_PROXIMO_A_VENCER) -> list[tuple[Medico, MedicoDocumento]]:
    """Documentos que vencen en los próximos `dias` días (no vencidos todavía)."""
    hoy = _hoy_local()
    limite = hoy + timedelta(days=dias)
    docs = (MedicoDocumento.query
            .filter(
                MedicoDocumento.activo.is_(True),
                MedicoDocumento.fecha_vencimiento.isnot(None),
                MedicoDocumento.fecha_vencimiento >= hoy,
                MedicoDocumento.fecha_vencimiento <= limite,
            )
            .order_by(MedicoDocumento.fecha_vencimiento.asc())
            .all())
    return [(d.medico, d) for d in docs if d.medico]


# ── Persistencia de archivos ─────────────────────────────────────────────────

def _ext_ok(filename: str) -> Optional[str]:
    if '.' not in filename:
        return None
    ext = filename.rsplit('.', 1)[1].lower()
    return ext if ext in ALLOWED_EXTS else None


def _sync_foto_to_legacy(medico: Medico, abs_path: str) -> None:
    """Cuando se sube `foto_profesional` vía documental, replicar la imagen
    (comprimida) en `static/uploads/medicos/<medico_id>.jpg` y actualizar
    `medico.foto_profesional` para que el form de /editar y la web pública la
    vean. Si el archivo no es imagen (p.ej. PDF) no se sincroniza."""
    from app.utils.images import comprimir_imagen
    try:
        with open(abs_path, 'rb') as fh:
            data, _ = comprimir_imagen(fh, max_px=600, quality=82)
    except Exception as exc:
        current_app.logger.warning(
            f'sync_foto_to_legacy: error comprimiendo foto de medico {medico.id}: {exc}')
        return
    if not data:
        current_app.logger.info(
            f'sync_foto_to_legacy: archivo no es imagen para medico {medico.id} '
            f'(p.ej. PDF) — se omite sincronización legacy')
        return
    legacy_dir = os.path.join(current_app.root_path, 'static', 'uploads', 'medicos')
    os.makedirs(legacy_dir, exist_ok=True)
    legacy_name = f'{medico.id}.jpg'
    # Atomic write: escribir a .tmp primero, después rename. Evita estado
    # parcial visible si hay un segundo upload simultáneo del mismo médico.
    tmp_path = os.path.join(legacy_dir, f'{medico.id}.jpg.tmp.{uuid.uuid4().hex[:8]}')
    final_path = os.path.join(legacy_dir, legacy_name)
    try:
        with open(tmp_path, 'wb') as fh:
            fh.write(data)
        os.replace(tmp_path, final_path)
    except Exception as exc:
        current_app.logger.warning(
            f'sync_foto_to_legacy: error escribiendo foto legacy de medico {medico.id}: {exc}')
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        return
    medico.foto_profesional = legacy_name


def save_documento(medico: Medico, tipo: str, file_storage: FileStorage,
                   uploaded_by: str,
                   fecha_vencimiento: Optional[date] = None,
                   notas: Optional[str] = None) -> MedicoDocumento:
    """
    Guarda el archivo a disco y crea el registro MedicoDocumento. No hace
    commit — el caller hace `db.session.commit()` después del AuditLog.
    """
    if tipo not in TIPOS_DOCUMENTO:
        raise ValueError(f'Tipo inválido: {tipo}')

    if not file_storage or not file_storage.filename:
        raise ValueError('Archivo vacío')

    ext = _ext_ok(file_storage.filename)
    if not ext:
        raise ValueError(f'Extensión no permitida. Aceptadas: {", ".join(sorted(ALLOWED_EXTS))}')

    base_dir = current_app.config['MEDICOS_UPLOAD_DIR']
    medico_dir = os.path.join(base_dir, medico.id)
    os.makedirs(medico_dir, exist_ok=True)

    ts = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
    rand = uuid.uuid4().hex[:8]
    filename = f'{tipo}_{ts}_{rand}.{ext}'
    abs_path = os.path.join(medico_dir, filename)
    file_storage.save(abs_path)

    rel_path = os.path.join(medico.id, filename)  # relativo a MEDICOS_UPLOAD_DIR

    doc = MedicoDocumento(
        medico_id=medico.id,
        tipo=tipo,
        archivo_path=rel_path,
        nombre_original=secure_filename(file_storage.filename) or filename,
        fecha_vencimiento=fecha_vencimiento,
        notas=notas,
        uploaded_by=uploaded_by,
        activo=True,
    )
    db.session.add(doc)

    # La foto profesional vive en dos lugares: tabla `medicos.foto_profesional`
    # (usada por /editar y la web pública) + tabla `medico_documentos` (paquete
    # GMM). Sincronizar siempre que se suba/reemplace una foto vía documental.
    if tipo == 'foto_profesional':
        _sync_foto_to_legacy(medico, abs_path)

    return doc


def replace_documento(old_doc: MedicoDocumento, file_storage: FileStorage,
                      uploaded_by: str,
                      fecha_vencimiento: Optional[date] = None,
                      notas: Optional[str] = None) -> MedicoDocumento:
    """Soft-delete del documento anterior + alta del nuevo en el mismo tipo."""
    old_doc.activo = False
    return save_documento(
        medico=old_doc.medico,
        tipo=old_doc.tipo,
        file_storage=file_storage,
        uploaded_by=uploaded_by,
        fecha_vencimiento=fecha_vencimiento,
        notas=notas,
    )


def mark_vencido(doc: MedicoDocumento, notas_extra: Optional[str] = None) -> None:
    """Marca un documento como inactivo (vencido/baja manual)."""
    doc.activo = False
    if notas_extra:
        doc.notas = (doc.notas or '') + f'\n[Marcado vencido] {notas_extra}'


def abs_path_for(doc: MedicoDocumento) -> str:
    """Resuelve la ruta absoluta del archivo del documento. Verifica que el
    resultado caiga dentro de MEDICOS_UPLOAD_DIR (defensa en profundidad
    contra archivo_path manipulado con `..`)."""
    base = os.path.realpath(current_app.config['MEDICOS_UPLOAD_DIR'])
    full = os.path.realpath(os.path.join(base, doc.archivo_path))
    if not (full == base or full.startswith(base + os.sep)):
        raise ValueError(f'archivo_path fuera de MEDICOS_UPLOAD_DIR: {doc.archivo_path!r}')
    return full


# ── Export Paquete GMM ───────────────────────────────────────────────────────

# Etiquetas legibles por tipo, para nombrar PDFs dentro del ZIP en convención GMM.
NOMBRE_PDF_POR_TIPO = {
    'cedula_profesional':   'CedulaProfesional',
    'cedula_especialidad':  'CedulaEspecialidad',
    'titulo_profesional':   'TituloProfesional',
    'titulo_especialidad':  'TituloEspecialidad',
    'ine':                  'INE',
    'pasaporte':            'Pasaporte',
    'licencia':             'Licencia',
    'curp_pdf':             'CURP',
    'rfc_constancia':       'ConstanciaFiscal',
    'conacem':              'CONACEM',
    'foto_profesional':     'Foto',
    'curriculum':           'Curriculum',
    'paquete_consolidado':  'PaqueteConsolidado',
    'otro':                 'Otro',
}


def _slug_nombre_medico(medico: Medico) -> str:
    """Versión filesystem-safe del nombre del médico: 'COTENNA_FLORES_GUIDO'."""
    import re, unicodedata
    raw = ' '.join(p for p in [medico.apellido_paterno, medico.apellido_materno, medico.nombre] if p)
    norm = unicodedata.normalize('NFKD', raw).encode('ASCII', 'ignore').decode()
    norm = re.sub(r'[^A-Za-z0-9 ]+', '', norm).upper().strip()
    return re.sub(r'\s+', '_', norm)


def _org_slug() -> str:
    import re
    import unicodedata

    raw = current_app.config.get('HMS_ORG_NAME') or 'Sistema Hospitalario MX'
    norm = unicodedata.normalize('NFKD', raw).encode('ASCII', 'ignore').decode()
    norm = re.sub(r'[^A-Za-z0-9 ]+', '', norm).strip()
    return re.sub(r'\s+', '_', norm) or 'Sistema_Hospitalario_MX'


def build_paquete_gmm_zip_file(medicos: list[Medico]) -> str:
    """
    Construye un ZIP en un archivo temporal en disco (NO en memoria) con:
      - 00_Listado_Medicos_<organizacion>.xlsx  (formato GNP, 7 columnas)
      - <NN>_<APELLIDO_NOMBRE>/<NN>_<APELLIDO_NOMBRE>_<TipoDoc>.<ext> (un archivo por documento activo)

    Devuelve el path absoluto del archivo temporal. El caller es responsable
    de borrarlo después de servirlo (típicamente vía `@after_this_request`).

    Solo incluye docs activos. Si un médico tiene `paquete_consolidado`,
    se incluye también (es el PDF unificado escaneado).
    """
    import io
    import tempfile
    import zipfile
    from datetime import date as _date
    import openpyxl
    from openpyxl.styles import Font, Alignment

    # 1. Excel
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Médicos'

    hoy = _date.today().strftime('%d/%m/%Y')
    org_name = current_app.config.get('HMS_ORG_NAME') or 'Sistema Hospitalario MX'
    org_legal = current_app.config.get('HMS_ORG_LEGAL_NAME') or org_name
    ws['A1'] = f'LISTADO DE MÉDICOS — {org_name} ({org_legal})'
    ws['A1'].font = Font(bold=True, size=12)
    ws['A2'] = f'Plantilla médica activa al {hoy} ({len(medicos)} médicos).'
    ws['A2'].font = Font(italic=True, size=9)

    headers = ['#', 'Nombre completo', 'Especialidad',
               'Cédula profesional', 'Cédula de especialidad',
               'Teléfono', 'Email']
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=4, column=col, value=h)
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal='center')

    for i, m in enumerate(medicos, 1):
        # Teléfono: campo legacy primero; si vacío, primer contacto móvil/whatsapp.
        # Email: campo legacy primero; si vacío, primer contacto tipo='correo'.
        # Esto cubre la transición a `MedicoContacto`: cuando un médico nuevo
        # se registra solo en el sistema nuevo, sus datos siguen apareciendo aquí.
        tel = (m.telefono or '').strip()
        if not tel:
            try:
                tel = next((c.valor for c in m.contactos
                            if c.tipo in ('movil', 'whatsapp')), '')
            except Exception:
                tel = ''
        email = (m.email or '').strip()
        if not email:
            try:
                email = next((c.valor for c in m.contactos
                              if c.tipo == 'correo'), '')
            except Exception:
                email = ''

        ws.cell(row=4 + i, column=1, value=i)
        ws.cell(row=4 + i, column=2, value=m.nombre_completo)
        ws.cell(row=4 + i, column=3, value=m.especialidad or '')
        ws.cell(row=4 + i, column=4, value=m.cedula_profesional or '')
        ws.cell(row=4 + i, column=5, value=m.cedula_especialidad or '')
        ws.cell(row=4 + i, column=6, value=tel)
        ws.cell(row=4 + i, column=7, value=email)

    # Anchos de columna razonables
    widths = {1: 5, 2: 35, 3: 25, 4: 16, 5: 18, 6: 16, 7: 30}
    for col, w in widths.items():
        ws.column_dimensions[chr(64 + col)].width = w

    xlsx_buf = io.BytesIO()
    wb.save(xlsx_buf)
    xlsx_bytes = xlsx_buf.getvalue()

    # 2. ZIP en archivo temporal en disco (evita cargar 500+ MB en RAM)
    base_dir = current_app.config['MEDICOS_UPLOAD_DIR']
    tmp = tempfile.NamedTemporaryFile(prefix='paquete_gmm_', suffix='.zip', delete=False)
    tmp_path = tmp.name
    tmp.close()
    try:
        with zipfile.ZipFile(tmp_path, 'w', zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
            zf.writestr(f'00_Listado_Medicos_{_org_slug()}.xlsx', xlsx_bytes)

            # Pre-cargar docs activos de todos los médicos en una sola query
            # para no hacer N queries dentro del loop.
            docs_bulk = bulk_docs_por_medico([m.id for m in medicos])

            for i, m in enumerate(medicos, 1):
                slug = _slug_nombre_medico(m)
                folder = f'{i:02d}_{slug}'
                docs = sorted(docs_bulk.get(m.id, []), key=lambda d: d.tipo)
                if not docs:
                    zf.writestr(f'{folder}/_SIN_DOCUMENTOS.txt',
                                'Este médico no tiene documentos cargados en el sistema.')
                    continue
                for d in docs:
                    abs_p = os.path.join(base_dir, d.archivo_path)
                    if not os.path.isfile(abs_p):
                        continue
                    ext = d.archivo_path.rsplit('.', 1)[-1] if '.' in d.archivo_path else 'pdf'
                    tipo_label = NOMBRE_PDF_POR_TIPO.get(d.tipo, d.tipo)
                    arcname = f'{folder}/{i:02d}_{slug}_{tipo_label}.{ext}'
                    zf.write(abs_p, arcname=arcname)
    except Exception:
        # Si algo falla durante la construcción, no dejes el temp file colgado
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise

    return tmp_path


def bulk_docs_por_medico(medico_ids: list[str]) -> dict[str, list[MedicoDocumento]]:
    """Trae en UNA query todos los documentos activos de la lista de médicos,
    agrupados por medico_id y ordenados por fecha_carga desc. Usado para
    evitar N+1 cuando se calcula estado de múltiples médicos a la vez."""
    if not medico_ids:
        return {}
    docs = (MedicoDocumento.query
            .filter(MedicoDocumento.activo.is_(True),
                    MedicoDocumento.medico_id.in_(medico_ids))
            .order_by(MedicoDocumento.fecha_carga.desc())
            .all())
    out: dict[str, list[MedicoDocumento]] = {mid: [] for mid in medico_ids}
    for d in docs:
        out.setdefault(d.medico_id, []).append(d)
    return out


def medicos_gmm_incompletos() -> list[tuple[Medico, dict]]:
    """Médicos activos con activo_aseguradora=True cuyo estado documental
    no es 'verde'. Devuelve [(medico, estado_dict), ...]. Bulk-load para
    evitar N+1 en dashboard."""
    medicos = (Medico.query
               .filter_by(activo=True, activo_aseguradora=True)
               .order_by(Medico.apellido_paterno, Medico.nombre).all())
    docs_bulk = bulk_docs_por_medico([m.id for m in medicos])
    out = []
    for m in medicos:
        est = compute_estado_documental(m, docs_precargados=docs_bulk.get(m.id, []))
        if est['global'] != ESTADO_VERDE:
            out.append((m, est))
    return out
