import uuid
from datetime import datetime, timezone
from app import db


class Medico(db.Model):
    __tablename__ = 'medicos'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))

    nombre = db.Column(db.String(100), nullable=False)
    apellido_paterno = db.Column(db.String(100), nullable=False)
    apellido_materno = db.Column(db.String(100), nullable=True)

    cedula_profesional = db.Column(db.String(50), nullable=True)
    cedula_especialidad = db.Column(db.String(50), nullable=True)
    especialidad = db.Column(db.String(100), nullable=True)
    sub_especialidad = db.Column(db.String(100), nullable=True)
    universidad_pregrado     = db.Column(db.String(200), nullable=True)
    universidad_especialidad = db.Column(db.String(200), nullable=True)

    telefono = db.Column(db.String(15), nullable=True)
    email = db.Column(db.String(120), nullable=True)
    whatsapp = db.Column(db.String(20), nullable=True)

    rfc  = db.Column(db.String(13), nullable=True, index=True)
    curp = db.Column(db.String(18), nullable=True, index=True)
    aseguradoras_terceros = db.Column(db.Text, nullable=True)  # JSON/CSV — aseguradoras con las que ya trabaja por su cuenta

    activo             = db.Column(db.Boolean, default=True,  nullable=False)
    activo_aseguradora = db.Column(db.Boolean, default=False, nullable=False)
    foto_profesional   = db.Column(db.String(200), nullable=True)  # filename en uploads/medicos/
    user_id    = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True, unique=True)
    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    user    = db.relationship('User', foreign_keys=[user_id],
                              backref=db.backref('medico_perfil', uselist=False))
    creator = db.relationship('User', foreign_keys=[created_by])

    contactos = db.relationship(
        'MedicoContacto',
        backref='medico',
        cascade='all, delete-orphan',
        order_by='MedicoContacto.principal.desc(), MedicoContacto.orden, MedicoContacto.id',
        lazy='joined',
    )

    @property
    def nombre_completo(self):
        parts = [self.nombre, self.apellido_paterno, self.apellido_materno]
        return ' '.join(p for p in parts if p)

    @property
    def nombre_con_titulo(self):
        return f'Dr. {self.nombre_completo}'

    @property
    def contacto_principal(self):
        """Devuelve el contacto marcado como principal, o el primero por orden si ninguno está marcado.
        Útil para el bot WhatsApp y código que solo quiere "el" teléfono del médico."""
        for c in self.contactos:
            if c.principal:
                return c
        return self.contactos[0] if self.contactos else None

    @property
    def whatsapp_principal(self):
        """Devuelve el valor del contacto principal si es WhatsApp/móvil, o el primero de tipo whatsapp/movil."""
        principal = self.contacto_principal
        if principal and principal.tipo in ('whatsapp', 'movil'):
            return principal.valor
        for c in self.contactos:
            if c.tipo in ('whatsapp', 'movil'):
                return c.valor
        # Fallback al campo legacy mientras coexisten
        return self.whatsapp or self.telefono

    def __repr__(self):
        return f'<Medico {self.nombre_completo}>'


class MedicoContacto(db.Model):
    """Contacto de un médico: teléfonos, asistentes, WhatsApp, etc.

    Reemplaza los campos planos `medicos.telefono` y `medicos.whatsapp`. Permite
    N contactos por médico, cada uno con tipo + nombre opcional (para "asistente
    Marla") + valor + notas + marca de principal.
    """
    __tablename__ = 'medico_contactos'

    TIPOS = ['movil', 'whatsapp', 'casa', 'consultorio', 'asistente', 'correo', 'otro']

    id         = db.Column(db.Integer, primary_key=True)
    medico_id  = db.Column(db.String(36), db.ForeignKey('medicos.id'), nullable=False, index=True)
    tipo       = db.Column(db.String(20), nullable=False, default='movil')
    nombre     = db.Column(db.String(100), nullable=True)  # ej. "Marla" cuando tipo='asistente'
    valor      = db.Column(db.String(120), nullable=False)  # el teléfono o correo
    notas      = db.Column(db.String(200), nullable=True)
    principal  = db.Column(db.Boolean, default=False, nullable=False)
    orden      = db.Column(db.Integer, default=0, nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    @property
    def etiqueta_display(self):
        """Texto bonito para mostrar en UI: 'Asistente Marla' / 'Móvil' / 'Consultorio'..."""
        nombres = {
            'movil': 'Móvil', 'whatsapp': 'WhatsApp', 'casa': 'Casa',
            'consultorio': 'Consultorio', 'asistente': 'Asistente',
            'correo': 'Correo', 'otro': 'Otro',
        }
        base = nombres.get(self.tipo, self.tipo.capitalize())
        if self.tipo == 'asistente' and self.nombre:
            return f'Asistente {self.nombre}'
        return base

    def __repr__(self):
        return f'<MedicoContacto {self.tipo}:{self.valor}>'
