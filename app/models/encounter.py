import uuid
from datetime import datetime, timezone
from app import db


class Encounter(db.Model):
    __tablename__ = 'encounters'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    patient_id = db.Column(db.String(36), db.ForeignKey('patients.id'), nullable=False)
    medico_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)

    # Datos de la consulta
    fecha = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    tipo = db.Column(db.String(20), nullable=False, default='consulta')
    motivo_consulta = db.Column(db.Text, nullable=True)

    # Signos vitales
    ta_sistolica = db.Column(db.Integer, nullable=True)
    ta_diastolica = db.Column(db.Integer, nullable=True)
    temperatura = db.Column(db.Float, nullable=True)
    frecuencia_cardiaca = db.Column(db.Integer, nullable=True)
    frecuencia_respiratoria = db.Column(db.Integer, nullable=True)
    saturacion_o2 = db.Column(db.Integer, nullable=True)
    peso = db.Column(db.Float, nullable=True)
    talla = db.Column(db.Float, nullable=True)

    # Notas clínicas
    exploracion_fisica = db.Column(db.Text, nullable=True)
    diagnostico = db.Column(db.Text, nullable=True)
    plan_tratamiento = db.Column(db.Text, nullable=True)
    notas = db.Column(db.Text, nullable=True)

    # Control
    estado = db.Column(db.String(10), nullable=False, default='abierto')  # abierto / cerrado
    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    patient = db.relationship('Patient', backref='encounters', foreign_keys=[patient_id])
    medico = db.relationship('User', foreign_keys=[medico_id])
    creator = db.relationship('User', foreign_keys=[created_by])

    @property
    def imc(self):
        if self.peso and self.talla and self.talla > 0:
            return round(self.peso / (self.talla / 100) ** 2, 1)
        return None

    @property
    def tension_arterial(self):
        if self.ta_sistolica and self.ta_diastolica:
            return f'{self.ta_sistolica}/{self.ta_diastolica}'
        return None

    def __repr__(self):
        return f'<Encounter {self.id} patient={self.patient_id}>'
