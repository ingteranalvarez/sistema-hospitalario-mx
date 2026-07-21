import uuid
from datetime import datetime, timezone, date
from app import db


class Patient(db.Model):
    __tablename__ = 'patients'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))

    # Identificación
    curp = db.Column(db.String(18), unique=True, nullable=True)
    nombre = db.Column(db.String(100), nullable=False)
    apellido_paterno = db.Column(db.String(100), nullable=False)
    apellido_materno = db.Column(db.String(100), nullable=True)

    # Datos personales
    fecha_nacimiento = db.Column(db.Date, nullable=True)
    sexo = db.Column(db.String(1), nullable=True)          # M / F
    tipo_sangre = db.Column(db.String(5), nullable=True)   # O+, A-, AB+, etc.
    ocupacion = db.Column(db.String(100), nullable=True)
    lugar_nacimiento = db.Column(db.String(150), nullable=True)
    estado_civil = db.Column(db.String(20), nullable=True)
    identificacion_oficial_numero = db.Column(db.String(50), nullable=True)

    # Facturación / aseguradora
    aseguradora = db.Column(db.String(50), nullable=True)
    no_requiere_factura = db.Column(db.Boolean, default=False, nullable=False)

    # Contacto
    telefono = db.Column(db.String(15), nullable=True)
    email = db.Column(db.String(120), nullable=True)
    telefono_emergencia = db.Column(db.String(15), nullable=True)
    contacto_emergencia_nombre = db.Column(db.String(150), nullable=True)
    contacto_emergencia_parentesco = db.Column(db.String(80), nullable=True)
    contacto_emergencia_direccion = db.Column(db.Text, nullable=True)
    identificacion_familiar_numero = db.Column(db.String(50), nullable=True)

    # Dirección
    direccion = db.Column(db.Text, nullable=True)
    colonia = db.Column(db.String(100), nullable=True)
    municipio = db.Column(db.String(100), nullable=True)
    estado = db.Column(db.String(50), default='Jalisco')
    codigo_postal = db.Column(db.String(5), nullable=True)

    # Documentos de identidad (rutas de archivo)
    id_paciente_frente  = db.Column(db.String(200), nullable=True)
    id_paciente_reverso = db.Column(db.String(200), nullable=True)
    id_familiar_frente  = db.Column(db.String(200), nullable=True)
    id_familiar_reverso = db.Column(db.String(200), nullable=True)

    # Información clínica
    alergias = db.Column(db.Text, nullable=True)
    antecedentes_medicos = db.Column(db.Text, nullable=True)
    notas = db.Column(db.Text, nullable=True)

    # Control
    activo = db.Column(db.Boolean, default=True, nullable=False)
    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    creator = db.relationship('User', foreign_keys=[created_by])

    @property
    def registro_completo(self):
        return bool(self.curp and self.fecha_nacimiento)

    @property
    def nombre_completo(self):
        parts = [self.nombre, self.apellido_paterno, self.apellido_materno]
        return ' '.join(p for p in parts if p)

    @property
    def edad(self):
        if not self.fecha_nacimiento:
            return None
        hoy = date.today()
        if self.fecha_nacimiento >= hoy:
            return None
        return hoy.year - self.fecha_nacimiento.year - (
            (hoy.month, hoy.day) < (self.fecha_nacimiento.month, self.fecha_nacimiento.day)
        )

    def __repr__(self):
        return f'<Patient {self.nombre_completo}>'
