import uuid
from datetime import datetime, timezone
from app import db


class Internamiento(db.Model):
    __tablename__ = 'internamientos'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    patient_id = db.Column(db.String(36), db.ForeignKey('patients.id'), nullable=False)
    medico_id = db.Column(db.String(36), db.ForeignKey('medicos.id'), nullable=True)

    tipo = db.Column(db.String(30), nullable=False)  # urgencia | cirugia_programada | consulta_externa | hospitalizacion
    fecha_ingreso = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    fecha_egreso = db.Column(db.DateTime, nullable=True)

    # Datos clínicos de ingreso
    motivo_ingreso = db.Column(db.Text, nullable=True)
    diagnostico_ingreso = db.Column(db.Text, nullable=True)
    notas_clinicas = db.Column(db.Text, nullable=True)

    # Datos clínicos de egreso (se llenan al cerrar)
    diagnostico_egreso = db.Column(db.Text, nullable=True)
    procedimiento_realizado = db.Column(db.Text, nullable=True)
    notas_egreso = db.Column(db.Text, nullable=True)

    estado = db.Column(db.String(10), nullable=False, default='abierto')  # abierto | cerrado
    numero_habitacion = db.Column(db.String(20), nullable=True)  # '101','305','REC-1', etc.

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    patient = db.relationship('Patient', backref='internamientos', foreign_keys=[patient_id])
    medico = db.relationship('Medico', foreign_keys=[medico_id])
    creator = db.relationship('User', foreign_keys=[created_by])
    cuenta = db.relationship('Cuenta', back_populates='internamiento', uselist=False)

    TIPOS = {
        'urgencia': 'Urgencia',
        'cirugia_programada': 'Cirugía programada',
        'consulta_externa': 'Consulta externa',
        'hospitalizacion': 'Hospitalización',
    }

    @property
    def tipo_display(self):
        return self.TIPOS.get(self.tipo, self.tipo)

    def __repr__(self):
        return f'<Internamiento {self.id} {self.tipo}>'


class Cuenta(db.Model):
    __tablename__ = 'cuentas'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    internamiento_id = db.Column(db.String(36), db.ForeignKey('internamientos.id'),
                                  nullable=False, unique=True)
    estado = db.Column(db.String(10), nullable=False, default='abierta')  # abierta | cerrada | pagada
    notas = db.Column(db.Text, nullable=True)

    fecha_pago      = db.Column(db.DateTime, nullable=True)
    metodo_pago     = db.Column(db.String(50), nullable=True)  # efectivo|tarjeta|transferencia|cheque
    referencia_pago = db.Column(db.String(200), nullable=True)
    cobrado_por_id  = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)

    # Descuento porcentual sobre el subtotal pagable (cargos NO cortesía).
    # Mantiene los renglones reales intactos para no distorsionar estadísticas.
    descuento_pct    = db.Column(db.Numeric(5, 2), nullable=False, default=0)
    descuento_motivo = db.Column(db.String(200), nullable=True)

    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    internamiento = db.relationship('Internamiento', back_populates='cuenta')
    cobrado_por   = db.relationship('User', foreign_keys=[cobrado_por_id])
    cargos = db.relationship('Cargo', backref='cuenta', order_by='Cargo.created_at')

    # ── Totales ────────────────────────────────────────────────────────────────
    # subtotal_bruto = suma de TODOS los cargos (cortesía + pagables) — para reportes de utilización
    # subtotal_pagable = suma de cargos NO cortesía — base del descuento
    # total_cortesia = suma de cargos cortesía (informativo, no se cobra)
    # descuento_monto = subtotal_pagable × descuento_pct / 100
    # total = subtotal_pagable − descuento_monto  → es el monto que se cobra al paciente

    @property
    def subtotal_bruto(self):
        return sum(c.subtotal for c in self.cargos)

    @property
    def subtotal_pagable(self):
        return sum(c.subtotal for c in self.cargos if not c.cortesia)

    @property
    def total_cortesia(self):
        return sum(c.subtotal for c in self.cargos if c.cortesia)

    @property
    def descuento_monto(self):
        from decimal import Decimal
        pct = Decimal(self.descuento_pct or 0)
        return (self.subtotal_pagable * pct / Decimal(100)).quantize(Decimal('0.01'))

    @property
    def total(self):
        return self.subtotal_pagable - self.descuento_monto

    def __repr__(self):
        return f'<Cuenta {self.id} {self.estado}>'


class Cargo(db.Model):
    __tablename__ = 'cargos'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    cuenta_id = db.Column(db.String(36), db.ForeignKey('cuentas.id'), nullable=False)
    producto_id = db.Column(db.String(36), db.ForeignKey('productos.id'), nullable=False)
    descripcion = db.Column(db.String(300), nullable=False)
    cantidad = db.Column(db.Integer, nullable=False, default=1)
    precio_unitario = db.Column(db.Numeric(10, 2), nullable=False)
    notas = db.Column(db.Text, nullable=True)

    # Cortesía: el cargo queda en la cuenta para no distorsionar utilización,
    # pero no suma al total a cobrar. Aparece desglosado en el PDF.
    cortesia        = db.Column(db.Boolean, nullable=False, default=False)
    cortesia_motivo = db.Column(db.String(200), nullable=True)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    producto = db.relationship('Producto')
    creator = db.relationship('User')

    @property
    def subtotal(self):
        return self.cantidad * self.precio_unitario

    def __repr__(self):
        return f'<Cargo {self.descripcion[:30]} x{self.cantidad}>'
