"""
Expediente documental de médicos — tabla `medico_documentos`.

Un registro por archivo (PDF/imagen) cargado para un médico. La tabla `medicos`
sigue siendo el registro maestro; aquí viven las cédulas, INE, CONACEM, RFC en
PDF, CURP en PDF, foto profesional, etc. que las aseguradoras GMM piden.

Storage físico: `uploads/medicos/<medico_id>/<tipo>_<timestamp>.<ext>` — la
columna `archivo_path` guarda el path relativo al directorio configurado en
`MEDICOS_UPLOAD_DIR`.

Soft-delete por `activo=False` cuando un documento se reemplaza o caduca.
"""

import uuid
from datetime import datetime, timezone

from app import db


# Tipos canónicos. Lista cerrada para que el semáforo de completitud
# pueda compararse de forma consistente. 'otro' es escape hatch.
TIPOS_DOCUMENTO = [
    'cedula_profesional',
    'cedula_especialidad',
    'titulo_profesional',
    'titulo_especialidad',
    'ine',
    'pasaporte',
    'licencia',
    'curp_pdf',
    'rfc_constancia',
    'conacem',
    'foto_profesional',
    'curriculum',
    'paquete_consolidado',  # PDF unificado pendiente de desglose (lotes escaneados)
    'otro',
]


class MedicoDocumento(db.Model):
    __tablename__ = 'medico_documentos'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))

    medico_id = db.Column(db.String(36), db.ForeignKey('medicos.id'), nullable=False, index=True)
    tipo = db.Column(db.String(40), nullable=False, index=True)

    archivo_path = db.Column(db.String(500), nullable=False)
    nombre_original = db.Column(db.String(255), nullable=True)

    fecha_carga = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    fecha_vencimiento = db.Column(db.Date, nullable=True)

    notas = db.Column(db.Text, nullable=True)

    uploaded_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)

    activo = db.Column(db.Boolean, nullable=False, default=True)

    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    medico = db.relationship('Medico', backref=db.backref('documentos', lazy='dynamic'))
    uploader = db.relationship('User', foreign_keys=[uploaded_by])

    @property
    def vencido(self) -> bool:
        if not self.fecha_vencimiento:
            return False
        from app import TZ_LOCAL
        return self.fecha_vencimiento < datetime.now(TZ_LOCAL).date()

    def __repr__(self):
        return f'<MedicoDocumento medico={self.medico_id} tipo={self.tipo}>'
