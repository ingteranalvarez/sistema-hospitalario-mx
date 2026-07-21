import uuid
from datetime import datetime, timezone
from flask_login import UserMixin
from app import db

# Tabla de unión: roles ↔ permissions
role_permissions = db.Table(
    'role_permissions',
    db.Column('role_id', db.Integer, db.ForeignKey('roles.id'), primary_key=True),
    db.Column('permission_id', db.Integer, db.ForeignKey('permissions.id'), primary_key=True),
)


class Role(db.Model):
    __tablename__ = 'roles'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)
    description = db.Column(db.String(200))

    permissions = db.relationship('Permission', secondary=role_permissions, backref='roles')
    users = db.relationship('User', backref='role', lazy='dynamic')

    def has_permission(self, permission_name):
        return any(p.name == permission_name for p in self.permissions)

    def __repr__(self):
        return f'<Role {self.name}>'


class Permission(db.Model):
    __tablename__ = 'permissions'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    module = db.Column(db.String(50), nullable=False)  # patients, inventory, billing, users, forms, encounters
    description = db.Column(db.String(200))

    def __repr__(self):
        return f'<Permission {self.name}>'


class UserPermission(db.Model):
    """Override de permiso a nivel de usuario individual (anula el permiso del rol)."""
    __tablename__ = 'user_permissions'

    id            = db.Column(db.Integer, primary_key=True)
    user_id       = db.Column(db.String(36), db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    permission_id = db.Column(db.Integer,    db.ForeignKey('permissions.id', ondelete='CASCADE'), nullable=False)
    granted       = db.Column(db.Boolean, nullable=False)  # True=concedido, False=denegado

    __table_args__ = (db.UniqueConstraint('user_id', 'permission_id', name='uq_user_permission'),)

    user       = db.relationship('User', backref='permission_overrides')
    permission = db.relationship('Permission')

    def __repr__(self):
        state = 'granted' if self.granted else 'denied'
        return f'<UserPermission user={self.user_id} perm={self.permission_id} {state}>'


class User(UserMixin, db.Model):
    __tablename__ = 'users'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=True)
    password_hash = db.Column(db.String(256), nullable=False)
    nombre_completo = db.Column(db.String(150), nullable=False)
    role_id = db.Column(db.Integer, db.ForeignKey('roles.id'), nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    pin_firma = db.Column(db.String(256), nullable=True)   # bcrypt hash del PIN de firma
    telefono            = db.Column(db.String(20), nullable=True)
    cedula_profesional  = db.Column(db.String(50), nullable=True)
    cedula_especialidad = db.Column(db.String(50), nullable=True)
    universidad         = db.Column(db.String(200), nullable=True)
    especialidad        = db.Column(db.String(100), nullable=True)
    firma_imagen = db.Column(db.Text, nullable=True)        # base64 PNG de la firma manuscrita
    foto_filename = db.Column(db.String(100), nullable=True) # foto del empleado (solo admin)
    session_token = db.Column(db.String(36), nullable=True)  # token de sesión activa (una sola por usuario)
    failed_login_attempts = db.Column(db.Integer, default=0)
    locked_until = db.Column(db.DateTime, nullable=True)
    last_login = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    def is_locked(self):
        if self.locked_until and self.locked_until > datetime.now(timezone.utc).replace(tzinfo=None):
            return True
        return False

    def has_permission(self, permission_name):
        for ov in self.permission_overrides:
            if ov.permission.name == permission_name:
                return ov.granted
        return self.role.has_permission(permission_name) if self.role else False

    def has_role(self, *role_names):
        return self.role and self.role.name in role_names

    def __repr__(self):
        return f'<User {self.username}>'
