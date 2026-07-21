from flask import Blueprint, render_template, request
from flask_login import login_required
from sqlalchemy import or_

from app.models.audit import AuditLog
from app.models.user import User
from app.utils.decorators import permission_required

auditoria_bp = Blueprint('auditoria', __name__, url_prefix='/auditoria')

ACTIONS = ['LOGIN', 'LOGOUT', 'CREATE', 'UPDATE', 'DELETE', 'PRINT']
TABLES = ['users', 'patients', 'internamientos', 'cuentas', 'cargos', 'productos', 'stock_movimientos']

PER_PAGE = 50


@auditoria_bp.route('/')
@login_required
@permission_required('view_audit')
def list_logs():
    page = request.args.get('page', 1, type=int)
    action = request.args.get('action', '').strip()
    table = request.args.get('table', '').strip()
    user_id = request.args.get('user_id', '').strip()
    fecha_desde = request.args.get('fecha_desde', '').strip()
    fecha_hasta = request.args.get('fecha_hasta', '').strip()
    q = request.args.get('q', '').strip()

    query = AuditLog.query

    if action:
        query = query.filter(AuditLog.action == action)
    if table:
        query = query.filter(AuditLog.table_name == table)
    if user_id:
        query = query.filter(AuditLog.user_id == user_id)
    if fecha_desde:
        query = query.filter(AuditLog.timestamp >= fecha_desde)
    if fecha_hasta:
        query = query.filter(AuditLog.timestamp <= fecha_hasta + ' 23:59:59')
    if q:
        query = query.filter(
            or_(
                AuditLog.record_id.ilike(f'%{q}%'),
                AuditLog.ip_address.ilike(f'%{q}%'),
            )
        )

    query = query.order_by(AuditLog.timestamp.desc())
    pagination = query.paginate(page=page, per_page=PER_PAGE, error_out=False)

    usuarios = User.query.order_by(User.nombre_completo).all()

    return render_template(
        'auditoria/list.html',
        logs=pagination.items,
        pagination=pagination,
        actions=ACTIONS,
        tables=TABLES,
        usuarios=usuarios,
        f_action=action,
        f_table=table,
        f_user_id=user_id,
        f_fecha_desde=fecha_desde,
        f_fecha_hasta=fecha_hasta,
        f_q=q,
    )
