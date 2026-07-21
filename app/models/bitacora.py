import uuid
from datetime import datetime, timezone
from app import db


class Bitacora(db.Model):
    __tablename__ = 'bitacoras'

    id          = db.Column(db.Integer, primary_key=True)
    clave       = db.Column(db.String(20), unique=True, nullable=False)
    nombre      = db.Column(db.String(150), nullable=False)
    tipo        = db.Column(db.String(20), nullable=False)   # checklist | log | caducidades
    area        = db.Column(db.String(50), nullable=False)   # enfermeria | farmacia | ...
    doble_firma = db.Column(db.Boolean, default=False, nullable=False)
    frecuencia  = db.Column(db.String(10), nullable=False, default='diaria')  # diaria | semanal | mensual
    is_active   = db.Column(db.Boolean, default=True, nullable=False)

    items     = db.relationship('BitacoraItem',    backref='bitacora', order_by='BitacoraItem.orden',    lazy='dynamic')
    columnas  = db.relationship('BitacoraColumna', backref='bitacora', order_by='BitacoraColumna.orden', lazy='dynamic')
    registros = db.relationship('BitacoraRegistro', backref='bitacora', lazy='dynamic')

    def __repr__(self):
        return f'<Bitacora {self.clave}>'


class BitacoraItem(db.Model):
    """Ítem fijo de una bitácora tipo checklist o caducidades."""
    __tablename__ = 'bitacora_items'

    id             = db.Column(db.Integer, primary_key=True)
    bitacora_id    = db.Column(db.Integer, db.ForeignKey('bitacoras.id', ondelete='CASCADE'), nullable=False)
    orden          = db.Column(db.Integer, nullable=False)
    grupo          = db.Column(db.String(100), nullable=True)    # 'GAVETA 1', 'PRIMER CAJÓN VÍA AREA'
    nombre         = db.Column(db.String(200), nullable=False)
    cantidad_stock = db.Column(db.String(20), nullable=True)     # '1', '1/1', '3', '80'
    presentacion   = db.Column(db.String(100), nullable=True)    # solo caducidades
    es_separador   = db.Column(db.Boolean, default=False)        # True = fila de encabezado de grupo

    def __repr__(self):
        return f'<BitacoraItem {self.nombre}>'


class BitacoraColumna(db.Model):
    """Columna/campo del formulario para bitácoras tipo log."""
    __tablename__ = 'bitacora_columnas'

    id          = db.Column(db.Integer, primary_key=True)
    bitacora_id = db.Column(db.Integer, db.ForeignKey('bitacoras.id', ondelete='CASCADE'), nullable=False)
    orden       = db.Column(db.Integer, nullable=False)
    nombre      = db.Column(db.String(50), nullable=False)    # clave del campo
    label       = db.Column(db.String(100), nullable=False)   # etiqueta para mostrar
    tipo_campo  = db.Column(db.String(20), nullable=False)    # text | date | time | select | foto | number
    opciones    = db.Column(db.String(500), nullable=True)    # JSON array para tipo select

    def __repr__(self):
        return f'<BitacoraColumna {self.nombre}>'


class BitacoraRegistro(db.Model):
    """Una instancia de llenado de una bitácora."""
    __tablename__ = 'bitacora_registros'

    id          = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    bitacora_id = db.Column(db.Integer, db.ForeignKey('bitacoras.id', ondelete='CASCADE'), nullable=False)
    fecha       = db.Column(db.Date, nullable=False)

    # Firma del creador (quien llena)
    user_id    = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=False)
    firma_hash = db.Column(db.String(256), nullable=True)
    firmado_at = db.Column(db.DateTime, nullable=True)

    # Segunda firma (supervisor/jefatura) — solo si doble_firma=True
    supervisor_id         = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    supervisor_firma_hash = db.Column(db.String(256), nullable=True)
    supervisor_firmado_at = db.Column(db.DateTime, nullable=True)

    observaciones     = db.Column(db.Text, nullable=True)
    duracion_segundos = db.Column(db.Integer, nullable=True)
    created_at        = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    user       = db.relationship('User', foreign_keys=[user_id])
    supervisor = db.relationship('User', foreign_keys=[supervisor_id])
    entradas   = db.relationship('BitacoraEntrada', backref='registro', cascade='all, delete-orphan')

    @property
    def firmado(self):
        return self.firmado_at is not None

    @property
    def completo(self):
        """True si todas las firmas requeridas están presentes."""
        if not self.firmado_at:
            return False
        if self.bitacora.doble_firma and not self.supervisor_firmado_at:
            return False
        return True

    def __repr__(self):
        return f'<BitacoraRegistro {self.bitacora_id} {self.fecha}>'


class BitacoraEntrada(db.Model):
    """Valor registrado por ítem (checklist/caducidades) o por columna (log)."""
    __tablename__ = 'bitacora_entradas'

    id          = db.Column(db.Integer, primary_key=True)
    registro_id = db.Column(db.String(36), db.ForeignKey('bitacora_registros.id', ondelete='CASCADE'), nullable=False)
    item_id     = db.Column(db.Integer, db.ForeignKey('bitacora_items.id'),    nullable=True)   # checklist / caducidades
    columna_id  = db.Column(db.Integer, db.ForeignKey('bitacora_columnas.id'), nullable=True)   # log
    valor       = db.Column(db.Text, nullable=True)   # Para caducidades: JSON {"cant":…,"fecha_cad":…,"lote":…}
    semaforo    = db.Column(db.String(10), nullable=True)   # verde | amarillo | fiusha

    item    = db.relationship('BitacoraItem')
    columna = db.relationship('BitacoraColumna')

    def __repr__(self):
        return f'<BitacoraEntrada reg={self.registro_id}>'


class RegistroHabitacion(db.Model):
    """Registro de bitácora de ropa/habitaciones por cuarto y turno."""
    __tablename__ = 'bitacora_hab_registros'

    id                 = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    bitacora_id        = db.Column(db.Integer, db.ForeignKey('bitacoras.id', ondelete='CASCADE'), nullable=False)
    fecha              = db.Column(db.Date, nullable=False)
    habitacion         = db.Column(db.String(20), nullable=False)   # 'HAB_101', etc.
    turno              = db.Column(db.String(5), nullable=False)    # 'T/M' | 'T/V' | 'T/N'

    user_id            = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=False)
    firma_hash         = db.Column(db.String(256), nullable=True)
    firmado_at         = db.Column(db.DateTime, nullable=True)

    nombre_responsable = db.Column(db.String(150), nullable=True)
    supervisa          = db.Column(db.String(200), nullable=True)
    otros_observacion  = db.Column(db.Text, nullable=True)
    duracion_segundos  = db.Column(db.Integer, nullable=True)
    created_at         = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    supervisor_id         = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    supervisor_firmado_at = db.Column(db.DateTime, nullable=True)

    user       = db.relationship('User', foreign_keys=[user_id])
    supervisor = db.relationship('User', foreign_keys=[supervisor_id])
    bitacora = db.relationship('Bitacora')
    entradas = db.relationship('EntradaHabitacion', backref='registro', cascade='all, delete-orphan')

    __table_args__ = (
        db.UniqueConstraint('bitacora_id', 'fecha', 'habitacion', 'turno', name='uq_hab_registro'),
    )

    def __repr__(self):
        return f'<RegistroHabitacion {self.habitacion} {self.turno} {self.fecha}>'


class EntradaHabitacion(db.Model):
    """Valor de un ítem en el registro de habitación (ok | falta | na)."""
    __tablename__ = 'bitacora_hab_entradas'

    id          = db.Column(db.Integer, primary_key=True)
    registro_id = db.Column(db.String(36), db.ForeignKey('bitacora_hab_registros.id', ondelete='CASCADE'), nullable=False)
    item_id     = db.Column(db.Integer, db.ForeignKey('bitacora_items.id'), nullable=False)
    valor       = db.Column(db.String(10), nullable=True)   # 'ok' | 'falta' | 'na'

    item = db.relationship('BitacoraItem')

    def __repr__(self):
        return f'<EntradaHabitacion reg={self.registro_id} item={self.item_id}>'


class BitacoraAsignacion(db.Model):
    """Qué usuario es responsable de qué bitácora."""
    __tablename__ = 'bitacora_asignaciones'

    id          = db.Column(db.Integer, primary_key=True)
    bitacora_id = db.Column(db.Integer, db.ForeignKey('bitacoras.id', ondelete='CASCADE'), nullable=False)
    user_id     = db.Column(db.String(36), db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    created_by  = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at  = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))
    dias        = db.Column(db.String(30), nullable=True)  # JSON: ["0","2","4"] (0=lun…6=dom) | null=todos

    __table_args__ = (db.UniqueConstraint('bitacora_id', 'user_id', name='uq_bitacora_asignacion'),)

    bitacora = db.relationship('Bitacora', backref='asignaciones')
    user     = db.relationship('User', foreign_keys=[user_id])

    def __repr__(self):
        return f'<BitacoraAsignacion bit={self.bitacora_id} user={self.user_id}>'
