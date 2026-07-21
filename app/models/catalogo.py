"""Catálogos CIE-9 (procedimientos) y CIE-10 (diagnósticos)."""
import uuid
from app import db


class CatalogoCIE9(db.Model):
    __tablename__ = 'catalogo_cie9'
    id          = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    codigo      = db.Column(db.String(10), nullable=False, index=True)
    descripcion = db.Column(db.String(300), nullable=False)
    activo      = db.Column(db.Boolean, default=True, nullable=False)

    def to_dict(self):
        return {'codigo': self.codigo, 'descripcion': self.descripcion}


class CatalogoCIE10(db.Model):
    __tablename__ = 'catalogo_cie10'
    id          = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    codigo      = db.Column(db.String(10), nullable=False, index=True)
    descripcion = db.Column(db.String(300), nullable=False)
    activo      = db.Column(db.Boolean, default=True, nullable=False)

    def to_dict(self):
        return {'codigo': self.codigo, 'descripcion': self.descripcion}
