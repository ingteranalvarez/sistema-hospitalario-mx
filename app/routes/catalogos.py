"""
Catálogos CIE-9 y CIE-10 — búsqueda para autocomplete.
GET /catalogos/buscar?tipo=cie9&q=colecist   → JSON [{codigo, descripcion}, ...]
"""
from flask import Blueprint, request, jsonify, abort
from flask_login import login_required

from app import db
from app.models.catalogo import CatalogoCIE9, CatalogoCIE10

catalogos_bp = Blueprint('catalogos', __name__, url_prefix='/catalogos')


@catalogos_bp.route('/buscar')
@login_required
def buscar():
    tipo = request.args.get('tipo', '').lower()
    q    = request.args.get('q', '').strip()

    if tipo not in ('cie9', 'cie10') or len(q) < 2:
        return jsonify([])

    Modelo = CatalogoCIE9 if tipo == 'cie9' else CatalogoCIE10
    like   = f'%{q}%'

    resultados = (Modelo.query
                  .filter(Modelo.activo == True)
                  .filter(db.or_(
                      Modelo.descripcion.ilike(like),
                      Modelo.codigo.ilike(like),
                  ))
                  .order_by(
                      db.case((Modelo.descripcion.ilike(f'{q}%'), 0), else_=1),
                      Modelo.descripcion,
                  )
                  .limit(10)
                  .all())

    return jsonify([r.to_dict() for r in resultados])
