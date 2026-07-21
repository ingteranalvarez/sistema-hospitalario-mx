from __future__ import annotations

import secrets
import string

import bcrypt
import click
from flask import current_app

from app import db, initialize_database
from app.modules import MODULES, PROFILES, parse_enabled_modules


def _random_password(length=14):
    alphabet = string.ascii_letters + string.digits + '!@#$%'
    return (
        secrets.choice(string.ascii_uppercase)
        + secrets.choice(string.digits)
        + secrets.choice('!@#$%')
        + ''.join(secrets.choice(alphabet) for _ in range(length - 3))
    )


def _ensure_admin(username, password, email, nombre):
    from app.models.user import Role, User

    role = Role.query.filter_by(name='admin').first()
    if not role:
        raise click.ClickException('No existe el rol admin. Ejecuta primero: flask hms init')

    user = User.query.filter_by(username=username).first()
    if user:
        click.echo(f'Admin existente: {username}')
        return user, None

    user = User(
        username=username,
        email=email,
        nombre_completo=nombre,
        role_id=role.id,
        is_active=True,
        password_hash=bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode(),
    )
    db.session.add(user)
    db.session.commit()
    return user, password


def register_cli_commands(app):
    @app.cli.group('hms')
    def hms_group():
        """Comandos de instalación y mantenimiento de Sistema Hospitalario MX."""

    @hms_group.command('list-modules')
    def list_modules():
        enabled = set(current_app.config.get('HMS_ENABLED_MODULES', ()))
        for spec in MODULES:
            marker = 'ON ' if spec.key in enabled else 'OFF'
            private = ' private' if spec.private else ''
            click.echo(f'{marker} {spec.key:24} {spec.label}{private}')

    @hms_group.command('init')
    @click.option('--profile', type=click.Choice(sorted(PROFILES.keys())), default=None,
                  help='Perfil de módulos a inicializar.')
    @click.option('--seed-demo', is_flag=True, help='Crear datos sintéticos de demostración.')
    def init(profile, seed_demo):
        if profile:
            current_app.config['HMS_PROFILE'] = profile
            current_app.config['HMS_ENABLED_MODULES'] = parse_enabled_modules(None, profile)
        demo_password = initialize_database(current_app, seed_demo=seed_demo)
        click.echo('Base de datos inicializada.')
        click.echo('Módulos activos: ' + ', '.join(current_app.config['HMS_ENABLED_MODULES']))
        if demo_password:
            click.echo(f'Admin demo: admin-demo / {demo_password}')

    @hms_group.command('create-admin')
    @click.option('--username', default='admin', show_default=True)
    @click.option('--email', default='admin@example.local', show_default=True)
    @click.option('--name', default='Administrador del sistema', show_default=True)
    @click.option('--password', default=None, help='Si se omite, se genera una contraseña segura.')
    def create_admin(username, email, name, password):
        password = password or _random_password()
        user, created_password = _ensure_admin(username, password, email, name)
        click.echo(f'Usuario admin listo: {user.username}')
        if created_password:
            click.echo(f'Contraseña inicial: {created_password}')

    @hms_group.command('seed-demo')
    @click.option('--admin-password', default=None,
                  help='Password demo opcional para el usuario admin-demo.')
    def seed_demo(admin_password):
        from app.demo import seed_demo_data

        password = seed_demo_data(admin_password=admin_password)
        click.echo('Datos demo listos.')
        if password:
            click.echo(f'Admin demo: admin-demo / {password}')

    @hms_group.command('doctor')
    def doctor():
        db_uri = current_app.config.get('SQLALCHEMY_DATABASE_URI')
        upload_dir = current_app.config.get('UPLOAD_FOLDER')
        click.echo(f'Organización: {current_app.config.get("HMS_ORG_NAME")}')
        click.echo(f'País: {current_app.config.get("HMS_COUNTRY")}')
        click.echo(f'Perfil: {current_app.config.get("HMS_PROFILE")}')
        click.echo(f'Database: {db_uri}')
        click.echo(f'Uploads: {upload_dir}')
        click.echo('Módulos activos: ' + ', '.join(current_app.config['HMS_ENABLED_MODULES']))
