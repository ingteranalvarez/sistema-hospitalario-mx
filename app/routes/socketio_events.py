"""
Handlers de conexión/salas SocketIO.
Importado en create_app() solo para registrar los decoradores.
"""
from flask_login import current_user
from flask_socketio import join_room

from app import socketio

# Rol → salas que recibe
_ROLE_ROOMS = {
    'admin':                 ['farmacia', 'enfermeria', 'staff', 'recepcion'],
    'director_medico':       ['staff', 'recepcion'],
    'responsable_sanitario': ['staff'],
    'medico':                ['staff'],
    'recepcion':             ['recepcion', 'staff'],
    'farmacia':              ['farmacia'],
    'enfermeria':            ['enfermeria'],
    'administrativo':        ['staff'],
    'jefe_mantenimiento':    [],
    'tecnico_mantenimiento': [],
}


@socketio.on('connect')
def on_connect():
    if not current_user.is_authenticated:
        return False
    role_name = current_user.role.name if current_user.role else None
    for room in _ROLE_ROOMS.get(role_name, []):
        join_room(room)
