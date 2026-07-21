import uuid
from datetime import datetime, timezone
from app import db


class SolicitudMedicamento(db.Model):
    __tablename__ = 'solicitudes_medicamento'

    ESTADOS = ['pendiente', 'aprobada', 'entregada', 'rechazada']
    URGENCIAS = ['normal', 'urgente']

    id               = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    internamiento_id = db.Column(db.String(36), db.ForeignKey('internamientos.id'), nullable=False)
    producto_id      = db.Column(db.String(36), db.ForeignKey('productos.id'), nullable=True)
    medicamento      = db.Column(db.String(300), nullable=False)
    cantidad         = db.Column(db.String(50), nullable=False)
    urgencia         = db.Column(db.String(10), nullable=False, default='normal')
    notas            = db.Column(db.Text, nullable=True)
    estado           = db.Column(db.String(15), nullable=False, default='pendiente')
    respuesta        = db.Column(db.Text, nullable=True)                 # nota de farmacia
    created_by       = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=False)
    created_at       = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    atendida_por_id  = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    atendida_at      = db.Column(db.DateTime, nullable=True)

    internamiento = db.relationship('Internamiento', backref=db.backref('solicitudes_medicamento', lazy='dynamic'))
    solicitante   = db.relationship('User', foreign_keys=[created_by])
    atendida_por  = db.relationship('User', foreign_keys=[atendida_por_id])
