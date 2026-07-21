import uuid
from decimal import Decimal
from datetime import datetime, timezone
from app import db


class Producto(db.Model):
    __tablename__ = 'productos'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    codigo = db.Column(db.String(30), unique=True, nullable=True, index=True)
    nombre = db.Column(db.String(300), nullable=False)
    familia = db.Column(db.String(50), nullable=False, default='OTRO')
    unidad = db.Column(db.String(30), nullable=True)
    precio_venta = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal('0.00'))
    controla_stock = db.Column(db.Boolean, nullable=False, default=False)
    activo = db.Column(db.Boolean, nullable=False, default=True)
    notas = db.Column(db.Text, nullable=True)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    creator = db.relationship('User', foreign_keys=[created_by])
    movimientos = db.relationship('StockMovimiento', backref='producto',
                                  order_by='StockMovimiento.created_at.desc()')

    FAMILIAS = [
        ('MATERIAL', 'Material / Insumo'),
        ('FARMACIA', 'Medicamento'),
        ('HOSPITAL', 'Servicio Hospitalario'),
        ('BULTO', 'Bulto / Paquete'),
        ('LABORATORIO', 'Laboratorial'),
        ('EQUIPO', 'Equipo'),
        ('OTRO', 'Otro'),
    ]

    @property
    def stock_actual(self):
        return sum(m.cantidad for m in self.movimientos)

    def __repr__(self):
        return f'<Producto {self.codigo} {self.nombre[:40]}>'


class StockMovimiento(db.Model):
    __tablename__ = 'stock_movimientos'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    producto_id = db.Column(db.String(36), db.ForeignKey('productos.id'), nullable=False)
    tipo = db.Column(db.String(10), nullable=False)  # entrada | salida | ajuste
    cantidad = db.Column(db.Integer, nullable=False)  # positivo o negativo
    referencia = db.Column(db.String(200), nullable=True)
    notas = db.Column(db.Text, nullable=True)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    creator = db.relationship('User', foreign_keys=[created_by])

    TIPOS = {
        'entrada': 'Entrada',
        'salida': 'Salida',
        'ajuste': 'Ajuste',
    }

    @property
    def tipo_display(self):
        return self.TIPOS.get(self.tipo, self.tipo)

    def __repr__(self):
        return f'<StockMovimiento {self.tipo} {self.cantidad}>'
