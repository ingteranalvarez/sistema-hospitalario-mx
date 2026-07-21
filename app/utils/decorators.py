from functools import wraps
from flask import abort
from flask_login import current_user


def role_required(*role_names):
    """Restringe el acceso a usuarios con alguno de los roles especificados."""
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user.is_authenticated:
                abort(401)
            if not current_user.has_role(*role_names):
                abort(403)
            return f(*args, **kwargs)
        return decorated_function
    return decorator


def permission_required(permission_name):
    """Restringe el acceso a usuarios con el permiso específico."""
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user.is_authenticated:
                abort(401)
            if not current_user.has_permission(permission_name):
                abort(403)
            return f(*args, **kwargs)
        return decorated_function
    return decorator


def fill_or_manage_mant(f):
    """Permite acceso con fill_mantenimiento O manage_mantenimiento.
    Usado en rutas de registro/llenado de bitácoras de control operativo."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated:
            abort(401)
        if not (current_user.has_permission('fill_mantenimiento') or
                current_user.has_permission('manage_mantenimiento')):
            abort(403)
        return f(*args, **kwargs)
    return decorated_function
