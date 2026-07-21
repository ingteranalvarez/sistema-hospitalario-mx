import os
from datetime import timezone, datetime
from zoneinfo import ZoneInfo
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_login import LoginManager
from flask_wtf import CSRFProtect
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_jwt_extended import JWTManager
from flask_socketio import SocketIO

TZ_LOCAL = ZoneInfo(os.environ.get('HMS_TIMEZONE', 'America/Mexico_City'))

db = SQLAlchemy()
migrate = Migrate()
login_manager = LoginManager()
csrf = CSRFProtect()
jwt = JWTManager()
socketio = SocketIO()
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["300 per minute"],
    storage_uri="memory://",
)


def create_app(config_name=None):
    app = Flask(__name__)

    # Configuración
    from app.config import config
    env = config_name or os.environ.get('FLASK_ENV', 'default')
    app.config.from_object(config[env])

    # ProxyFix — trust X-Real-IP from Nginx so rate limiting works per real IP
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    # Logging a archivo en producción.
    if not app.debug:
        import logging
        from logging.handlers import RotatingFileHandler
        log_dir = app.config.get('LOG_DIR')
        try:
            os.makedirs(log_dir, exist_ok=True)
            file_handler = RotatingFileHandler(
                os.path.join(log_dir, 'app.log'),
                maxBytes=10 * 1024 * 1024,  # 10 MB
                backupCount=5,
            )
            file_handler.setLevel(logging.WARNING)
            file_handler.setFormatter(logging.Formatter(
                '%(asctime)s %(levelname)s %(name)s: %(message)s'
            ))
            app.logger.addHandler(file_handler)
            logging.getLogger('hms.security').addHandler(file_handler)
            logging.getLogger('hms.security').setLevel(logging.WARNING)
        except OSError as exc:
            # No tumbar el arranque si el log dir no es escribible (p.ej. dev local
            # con el default ahora en production, M-06). En el servidor el dir existe.
            app.logger.warning('Logging a archivo deshabilitado (%s): %s', log_dir, exc)

    # M-09/B-09: respuesta clara cuando el upload supera MAX_CONTENT_LENGTH.
    @app.errorhandler(413)
    def _request_entity_too_large(e):
        max_mb = app.config.get('MAX_CONTENT_LENGTH', 0) // (1024 * 1024)
        return (f'El archivo supera el tamaño máximo permitido ({max_mb} MB). '
                'Comprime el archivo o súbelo en partes.'), 413

    # Extensiones
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    jwt.init_app(app)
    limiter.init_app(app)
    socketio.init_app(
        app,
        async_mode='gevent',
        manage_session=False,
        cors_allowed_origins=app.config.get('HMS_CORS_ORIGINS') or [],
    )

    # SQLite: activar WAL mode para mejor concurrencia con múltiples workers
    if 'sqlite' in app.config.get('SQLALCHEMY_DATABASE_URI', ''):
        from sqlalchemy import event
        from sqlalchemy.engine import Engine
        import sqlite3

        @event.listens_for(Engine, 'connect')
        def set_sqlite_pragma(dbapi_conn, _):
            if isinstance(dbapi_conn, sqlite3.Connection):
                cursor = dbapi_conn.cursor()
                cursor.execute('PRAGMA journal_mode=WAL')
                cursor.execute('PRAGMA synchronous=NORMAL')
                cursor.execute('PRAGMA cache_size=-64000')   # 64 MB de caché
                cursor.execute('PRAGMA busy_timeout=5000')   # esperar 5s si BD bloqueada
                cursor.close()

    # Filtro Jinja2: correcciones de una nota
    @app.template_filter('correcciones_de')
    def correcciones_de(nota, nota_tipo):
        from app.models.firma import CorreccionNota
        return (CorreccionNota.query
                .filter_by(nota_tipo=nota_tipo, nota_id=nota.id)
                .order_by(CorreccionNota.created_at.asc())
                .all())

    # Filtro Jinja2: parse JSON string → dict/list
    import json as _json

    @app.template_filter('fromjson')
    def fromjson_filter(s):
        if not s:
            return {}
        try:
            return _json.loads(s)
        except Exception:
            return {}

    # Filtro Jinja2: convierte datetime UTC → hora local (Mexico_City)
    @app.template_filter('local_dt')
    def local_dt(dt, fmt='%d/%m/%Y %H:%M'):
        if dt is None:
            return '—'
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(TZ_LOCAL).strftime(fmt)

    # Filtro Jinja2: parsea un string JSON crudo de la BD a objeto Python.
    # Se usa con `| tojson` para re-emitir datos en bloques <script> de forma
    # segura (tojson escapa </script>, evitando XSS almacenado).
    @app.template_filter('from_json')
    def from_json(value, default='null'):
        import json
        if not value:
            value = default
        try:
            return json.loads(value)
        except (ValueError, TypeError):
            return json.loads(default)

    # Exponer helpers a Jinja2
    app.jinja_env.globals['getattr'] = lambda obj, attr, default=None: getattr(obj, attr, default)
    from datetime import timedelta
    app.jinja_env.globals['timedelta'] = timedelta

    def _fmt_seg(seg):
        """Formatea segundos como '2 min 30 s' o '—' si None."""
        if seg is None:
            return '—'
        seg = int(round(seg))
        if seg >= 60:
            m, s = divmod(seg, 60)
            return f'{m} min {s:02d} s'
        return f'{seg} s'
    app.jinja_env.globals['_fmt_seg'] = _fmt_seg

    # Firma vigente de un usuario en un instante dado (versionado de firmas):
    # un documento muestra la firma con la que se firmó, no la actual.
    def _firma_en(firmante, at):
        from app.utils.firmas import firma_vigente_en
        return firma_vigente_en(getattr(firmante, 'id', None), at)
    app.jinja_env.globals['firma_en'] = _firma_en

    def _firma_src(firma_imagen):
        """Normaliza firma_imagen a un src de imagen válido para HTML/PDF."""
        if not firma_imagen:
            return None
        firma = str(firma_imagen).strip()
        if not firma:
            return None
        if firma.startswith('data:'):
            return firma
        return f'data:image/png;base64,{firma}'
    app.jinja_env.globals['firma_src'] = _firma_src

    @app.context_processor
    def _hms_context():
        from app.modules import module_enabled
        org_name = app.config.get('HMS_ORG_NAME', 'Sistema Hospitalario MX')
        org_legal = app.config.get('HMS_ORG_LEGAL_NAME', org_name)
        org_address = app.config.get('HMS_ORG_ADDRESS', '')
        org_phone = app.config.get('HMS_ORG_PHONE', '')
        org_website = app.config.get('HMS_ORG_WEBSITE', '')
        logo_url = app.config.get('HMS_LOGO_URL') or '/static/img/Full_Logo.svg'
        icon_url = app.config.get('HMS_ICON_URL') or '/static/img/Short_logo.svg'
        logo_pdf_url = logo_url
        if not (
            logo_pdf_url.startswith('http://')
            or logo_pdf_url.startswith('https://')
            or logo_pdf_url.startswith('file://')
            or logo_pdf_url.startswith('data:')
        ):
            logo_pdf_url = 'file://' + os.path.join(app.root_path, 'static', 'img', 'Full_Logo.svg')
        footer_lines = [f'{org_name}  —  {org_legal}']
        if org_address:
            footer_lines.append(org_address)
        contact = '   ·   '.join(part for part in [org_phone, org_website] if part)
        if contact:
            footer_lines.append(contact)
        return {
            'hms_org_name': org_name,
            'hms_org_legal_name': org_legal,
            'hms_org_address': org_address,
            'hms_org_phone': org_phone,
            'hms_org_website': org_website,
            'hms_logo_url': logo_url,
            'hms_icon_url': icon_url,
            'hms_logo_pdf_url': logo_pdf_url,
            'hms_org_pdf_footer': r'\A '.join(footer_lines),
            'hms_country': app.config.get('HMS_COUNTRY', 'MX'),
            'hms_module_enabled': lambda key: module_enabled(app.config, key),
        }

    # Headers de seguridad HTTP
    @app.after_request
    def set_security_headers(response):
        # Evitar que el navegador adivine el Content-Type
        response.headers['X-Content-Type-Options'] = 'nosniff'
        # Impedir que la app se cargue dentro de un iframe (clickjacking)
        response.headers['X-Frame-Options'] = 'SAMEORIGIN'
        # Forzar HTTPS en navegadores (solo activo en producción con HTTPS)
        if not app.debug:
            response.headers['Strict-Transport-Security'] = (
                'max-age=31536000; includeSubDomains'
            )
        # No enviar el referrer a sitios externos
        response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        # CSP — restringir fuentes de scripts/estilos al propio origen y CDNs usados
        if response.content_type and 'text/html' in response.content_type:
            response.headers['Content-Security-Policy'] = (
                "default-src 'self'; "
                "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://www.googletagmanager.com https://www.google-analytics.com; "
                "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                "font-src 'self' https://cdn.jsdelivr.net; "
                "img-src 'self' data: https:; "
                "connect-src 'self' https://www.google-analytics.com; "
                "frame-ancestors 'self';"
            )
        # Desactivar caché para páginas autenticadas (evita datos en caché del navegador)
        if response.content_type and 'text/html' in response.content_type:
            response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, private'
            response.headers['Pragma'] = 'no-cache'
        return response

    # Sesión única por usuario + deslogueo por inactividad
    INACTIVITY_TIMEOUT = 15 * 60  # 15 minutos sin actividad

    @app.before_request
    def verificar_sesion():
        from flask_login import current_user, logout_user
        from flask import session, request, redirect, url_for, flash

        # Solo aplica a usuarios autenticados, excluir rutas de auth
        if not current_user.is_authenticated:
            return
        if request.blueprint == 'auth' or request.endpoint in ('static',):
            return

        # 1. Verificar token de sesión (sesión única — detecta login desde otro dispositivo)
        token_sesion = session.get('session_token')
        if token_sesion != current_user.session_token:
            logout_user()
            session.clear()
            flash('Tu sesión fue iniciada en otro dispositivo.', 'warning')
            return redirect(url_for('auth.login'))

        # 2. Verificar inactividad
        now = datetime.now(timezone.utc).timestamp()
        last_activity = session.get('last_activity', now)
        if now - last_activity > INACTIVITY_TIMEOUT:
            current_user.session_token = None
            db.session.commit()
            logout_user()
            session.clear()
            flash('Tu sesión expiró por inactividad. Inicia sesión de nuevo.', 'warning')
            return redirect(url_for('auth.login'))

        # Actualizar marca de actividad
        session['last_activity'] = now

    # Configuración de login
    login_manager.login_view = 'auth.login'
    login_manager.login_message = 'Inicia sesión para acceder al sistema.'
    login_manager.login_message_category = 'warning'

    # User loader
    from app.models.user import User

    @login_manager.user_loader
    def load_user(user_id):
        user = db.session.get(User, user_id)
        return user if user and user.is_active else None

    from app.modules import ensure_runtime_dirs, register_enabled_blueprints
    register_enabled_blueprints(app, csrf)

    from app.routes import socketio_events  # noqa: F401 — registra handlers SocketIO

    ensure_runtime_dirs(app)

    from app.cli import register_cli_commands
    register_cli_commands(app)

    if app.config.get('HMS_AUTO_INIT', True):
        initialize_database(app)

    return app


def initialize_database(app, seed_demo=False):
    """Create schema and seed enabled modules.

    Public installs should prefer `flask hms init`; HMS_AUTO_INIT remains enabled
    by default to preserve the current private deployment behavior while this repo
    transitions into the public upstream.
    """
    from app.modules import import_model_modules, module_enabled

    demo_password = None
    with app.app_context():
        import_model_modules(app.config)
        db.create_all()
        if module_enabled(app.config, 'bitacoras') or module_enabled(app.config, 'mantenimiento'):
            _migrate_bitacoras_schema()
        if (
            module_enabled(app.config, 'agenda-cirugias')
            or module_enabled(app.config, 'agenda-consultas')
            or module_enabled(app.config, 'whatsapp')
        ):
            _migrate_agenda_schema()
        if module_enabled(app.config, 'professional-documents'):
            _migrate_medicos_documental_schema()
        if module_enabled(app.config, 'medicos'):
            _migrate_medico_contactos_schema()
        if module_enabled(app.config, 'private-reception'):
            _migrate_private_reception_schema()
        if module_enabled(app.config, 'internamientos'):
            _migrate_cuenta_descuento_schema()
        if module_enabled(app.config, 'firma'):
            _migrate_firma_versiones()
        _seed_roles()
        if app.config.get('HMS_SEED_PRIVATE_USERS'):
            _seed_usuarios_sistema()
        if module_enabled(app.config, 'bitacoras'):
            _seed_bitacoras()
            _migrate_roperia_funda_almohada()
        if module_enabled(app.config, 'mantenimiento'):
            _seed_areas_mantenimiento()
        if module_enabled(app.config, 'catalogos'):
            _seed_catalogos_cie()
        if module_enabled(app.config, 'agenda-consultas'):
            _seed_consultorios()
        if module_enabled(app.config, 'controlled-medicines'):
            _seed_medicamentos_controlados()
        if seed_demo:
            from app.demo import seed_demo_data
            demo_password = seed_demo_data()
    return demo_password


def _seed_roles():
    """Inserta roles, permisos y sus vínculos si no existen."""
    from app.models.user import Role, Permission

    roles_data = [
        ('admin', 'Acceso total al sistema'),
        ('director_medico', 'Acceso a datos clínicos y reportes'),
        ('medico', 'Gestión de sus pacientes y notas'),
        ('enfermeria', 'Pacientes, signos vitales, materiales'),
        ('recepcion', 'Registro de pacientes, formatos'),
        ('farmacia', 'Inventario de medicamentos'),
        ('administrativo', 'Administración de personal y operaciones'),
        # Mantenimiento
        ('responsable_sanitario', 'Director Médico / Responsable Sanitario — aprueba bitácoras sanitarias'),
        ('jefe_mantenimiento',    'Jefe de Mantenimiento — gestiona y aprueba planes y registros'),
        ('tecnico_mantenimiento', 'Técnico de Mantenimiento — registra trabajo y bitácoras'),
        ('jefe_enfermeria',       'Jefe de Enfermería — supervisa bitácoras de enfermería'),
    ]

    for name, desc in roles_data:
        if not Role.query.filter_by(name=name).first():
            db.session.add(Role(name=name, description=desc))

    permissions_data = [
        # Pacientes
        ('create_patient', 'patients', 'Crear paciente'),
        ('view_patient', 'patients', 'Ver paciente'),
        ('edit_patient', 'patients', 'Editar paciente'),
        ('delete_patient', 'patients', 'Eliminar paciente (soft delete)'),
        ('print_forms', 'forms', 'Imprimir formatos'),
        ('view_audit', 'users', 'Ver auditoría'),
        # Inventario
        ('view_catalog', 'inventory', 'Ver catálogo de productos'),
        ('edit_catalog', 'inventory', 'Editar catálogo'),
        ('view_stock', 'inventory', 'Ver stock'),
        ('manage_stock', 'inventory', 'Gestionar entradas de stock'),
        ('register_usage', 'encounters', 'Registrar uso de materiales'),
        # Encuentros
        ('create_encounter', 'encounters', 'Crear encuentro/consulta'),
        ('view_encounter', 'encounters', 'Ver encuentros/consultas'),
        ('edit_encounter', 'encounters', 'Editar encuentro/consulta'),
        # Facturación
        ('generate_bill', 'billing', 'Generar cuenta'),
        ('modify_bill', 'billing', 'Modificar cuenta'),
        ('view_reports', 'billing', 'Ver reportes'),
        # Usuarios
        ('manage_users', 'users', 'Gestionar usuarios'),
        ('manage_medicos', 'users', 'Registrar y editar médicos'),
        # Bitácoras
        ('fill_bitacoras',      'bitacoras',   'Llenar bitácoras asignadas'),
        ('manage_bitacoras',    'bitacoras',   'Gestionar bitácoras y asignaciones'),
        ('solicitar_medicamento', 'solicitudes', 'Solicitar medicamentos/insumos para un paciente'),
        ('view_solicitudes',    'solicitudes', 'Ver módulo de solicitudes a farmacia'),
        # Expediente — edición por sección
        ('edit_expediente_clinico',    'encounters', 'Llenar/editar secciones clínicas y quirúrgicas del expediente'),
        ('edit_expediente_admision',   'encounters', 'Llenar/editar secciones de admisión del expediente'),
        ('edit_expediente_enfermeria', 'encounters', 'Llenar/editar registros de enfermería del expediente'),
        # Mantenimiento
        ('manage_mantenimiento',   'mantenimiento', 'Gestionar planes, registros y bitácoras de mantenimiento'),
        ('fill_mantenimiento',     'mantenimiento', 'Registrar trabajo y bitácoras de mantenimiento'),
        ('aprobar_jefe_mant',      'mantenimiento', 'Aprobar registros como Jefe de Mantenimiento'),
        ('aprobar_sanitario',      'mantenimiento', 'Aprobar bitácoras como Responsable Sanitario'),
        # Agenda
        ('view_agenda_cirugias',    'agenda', 'Ver agenda de cirugías'),
        ('manage_agenda_cirugias',  'agenda', 'Capturar y editar cirugías'),
        ('view_agenda_consultas',   'agenda', 'Ver agenda de consultas'),
        ('manage_agenda_consultas', 'agenda', 'Capturar y editar consultas'),
        ('view_private_reception',    'private_reception', 'Ver pacientes de consulta del Profesional privado'),
        ('manage_private_reception',  'private_reception', 'Capturar agenda, notas y documentos del Profesional privado'),
        # Medicamentos controlados (recetas COFEPRIS)
        ('manage_medicamentos_controlados', 'medicamentos_controlados',
         'Emitir y consultar recetas de medicamentos controlados'),
        # Expediente documental de médicos (cédulas, INE, CONACEM, etc. para GMM)
        ('view_medicos_documental',     'medicos', 'Ver el expediente documental propio (PII: RFC/CURP)'),
        ('view_medicos_documental_all', 'medicos', 'Ver expediente documental de TODOS los médicos'),
        ('manage_medicos_documental',   'medicos', 'Subir, reemplazar y exportar documentos de médicos'),
        # Descuentos y cortesías en cuentas (preserva renglones para no distorsionar stats)
        ('apply_discount', 'facturacion', 'Aplicar % de descuento y marcar cargos como cortesía del hospital'),
    ]

    for pname, module, desc in permissions_data:
        if not Permission.query.filter_by(name=pname).first():
            db.session.add(Permission(name=pname, module=module, description=desc))

    db.session.commit()

    # Matriz de permisos por rol (según especificación técnica)
    role_permissions_map = {
        'admin': [
            'create_patient', 'view_patient', 'edit_patient', 'delete_patient',
            'print_forms', 'view_audit', 'manage_users', 'manage_medicos',
            'view_catalog', 'edit_catalog', 'view_stock', 'manage_stock', 'register_usage',
            'create_encounter', 'view_encounter', 'edit_encounter',
            'generate_bill', 'modify_bill', 'view_reports',
            'fill_bitacoras', 'manage_bitacoras',
            'solicitar_medicamento', 'view_solicitudes',
            'edit_expediente_clinico', 'edit_expediente_admision', 'edit_expediente_enfermeria',
            'manage_mantenimiento', 'fill_mantenimiento', 'aprobar_jefe_mant', 'aprobar_sanitario',
            'view_agenda_cirugias', 'manage_agenda_cirugias',
            'view_agenda_consultas', 'manage_agenda_consultas',
            'view_private_reception', 'manage_private_reception',
            'manage_medicamentos_controlados',
            'view_medicos_documental', 'view_medicos_documental_all', 'manage_medicos_documental',
            'apply_discount',
        ],
        'director_medico': [
            'view_patient', 'edit_patient', 'print_forms', 'view_audit',
            'view_catalog', 'view_stock',
            'view_encounter',
            'generate_bill', 'view_reports',
            'manage_bitacoras',
            'view_solicitudes',
            'edit_expediente_clinico',
            'manage_medicos',
            'aprobar_sanitario',
            'view_agenda_cirugias',
            'view_agenda_consultas',
            'view_private_reception', 'manage_private_reception',
            'manage_medicamentos_controlados',
            'view_medicos_documental', 'view_medicos_documental_all', 'manage_medicos_documental',
            'apply_discount',
        ],
        'responsable_sanitario': [
            'view_patient', 'print_forms', 'view_audit',
            'view_encounter', 'view_reports',
            'manage_bitacoras',
            'view_solicitudes',
            'edit_expediente_clinico',
            'manage_mantenimiento', 'fill_mantenimiento', 'aprobar_sanitario', 'aprobar_jefe_mant',
            'view_agenda_cirugias',
            'view_agenda_consultas',
            'view_private_reception', 'manage_private_reception',
        ],
        'jefe_mantenimiento': [
            'view_patient', 'print_forms',
            'view_encounter',
            'manage_bitacoras', 'fill_bitacoras',
            'manage_mantenimiento', 'fill_mantenimiento', 'aprobar_jefe_mant',
            'view_agenda_cirugias',
        ],
        'tecnico_mantenimiento': [
            'fill_bitacoras',
            'fill_mantenimiento',
        ],
        'medico': [
            'create_patient', 'view_patient', 'edit_patient', 'print_forms',
            'view_catalog', 'view_stock', 'register_usage',
            'create_encounter', 'view_encounter', 'edit_encounter',
            'solicitar_medicamento', 'view_solicitudes',
            'edit_expediente_clinico', 'edit_expediente_enfermeria',
            'manage_medicos',
            'view_agenda_consultas',
            'view_medicos_documental',
        ],
        'enfermeria': [
            'view_encounter',
            'fill_bitacoras',
            'solicitar_medicamento',
            'edit_expediente_enfermeria',
        ],
        'jefe_enfermeria': [
            'view_encounter',
            'fill_bitacoras',
            'manage_bitacoras',
            'solicitar_medicamento',
            'edit_expediente_enfermeria',
            'manage_users',
        ],
        'recepcion': [
            'create_patient', 'view_patient', 'edit_patient', 'print_forms',
            'generate_bill',
            'create_encounter', 'view_encounter', 'edit_encounter',
            'edit_expediente_admision',
            'manage_medicos',
            'view_agenda_cirugias', 'manage_agenda_cirugias',
            'view_agenda_consultas', 'manage_agenda_consultas',
            'view_private_reception', 'manage_private_reception',
            'view_medicos_documental', 'view_medicos_documental_all',
        ],
        'farmacia': [
            'view_catalog', 'edit_catalog', 'view_stock', 'manage_stock',
            'register_usage', 'view_reports', 'view_solicitudes',
        ],
        'administrativo': [
            'create_patient', 'view_patient', 'edit_patient',
            'view_encounter', 'create_encounter', 'edit_encounter',
            'edit_expediente_admision',
            'print_forms',
            'generate_bill', 'view_reports',
            'manage_users',
            'view_catalog',
            'view_solicitudes',
            'view_audit',
            'view_agenda_cirugias', 'manage_agenda_cirugias',
            'view_agenda_consultas', 'manage_agenda_consultas',
        ],
    }

    for role_name, perm_names in role_permissions_map.items():
        role = Role.query.filter_by(name=role_name).first()
        if not role:
            continue
        expected = set(perm_names)
        # Añadir permisos faltantes
        existing_names = {p.name for p in role.permissions}
        for pname in expected:
            if pname not in existing_names:
                perm = Permission.query.filter_by(name=pname).first()
                if perm:
                    role.permissions.append(perm)
        # Quitar permisos que ya no corresponden al rol
        for perm in list(role.permissions):
            if perm.name not in expected:
                role.permissions.remove(perm)

    db.session.commit()


def _seed_usuarios_sistema():
    """Crea una cuenta institucional privada si se configuró por entorno."""
    from app.models.user import User, Role
    from flask import current_app
    import uuid, bcrypt as _bcrypt

    private_user = {
        'username': os.environ.get('HMS_PRIVATE_USER_USERNAME', '').strip(),
        'email': os.environ.get('HMS_PRIVATE_USER_EMAIL', '').strip() or None,
        'nombre_completo': os.environ.get('HMS_PRIVATE_USER_NAME', '').strip(),
        'role_name': os.environ.get('HMS_PRIVATE_USER_ROLE', 'responsable_sanitario').strip(),
        'password': os.environ.get('HMS_PRIVATE_USER_PASSWORD', ''),
    }
    if not private_user['username'] or not private_user['nombre_completo'] or not private_user['password']:
        current_app.logger.warning(
            'HMS_SEED_PRIVATE_USERS activo, pero faltan HMS_PRIVATE_USER_USERNAME, '
            'HMS_PRIVATE_USER_NAME o HMS_PRIVATE_USER_PASSWORD; no se creó usuario privado.'
        )
        return

    for u in [private_user]:
        # Idempotente: la cuenta puede existir ya con otro username pero el mismo email;
        # email tiene UNIQUE constraint y haría crashear create_app().
        existing = User.query.filter_by(username=u['username']).first()
        if not existing and u['email']:
            existing = User.query.filter_by(email=u['email']).first()
        if existing:
            continue
        role = Role.query.filter_by(name=u['role_name']).first()
        if not role:
            continue
        user = User(
            id=str(uuid.uuid4()),
            username=u['username'],
            email=u['email'],
            nombre_completo=u['nombre_completo'],
            role_id=role.id,
            is_active=True,
        )
        user.password_hash = _bcrypt.hashpw(u['password'].encode(), _bcrypt.gensalt()).decode()
        db.session.add(user)

    db.session.commit()


def _migrate_bitacoras_schema():
    """DEPRECADO — usar `flask db migrate` + `flask db upgrade` para nuevas columnas.
    Esta función será eliminada en el siguiente deploy después del 2026-05-01.
    Baseline stamp aplicado: 801e2f6507d1 (2026-04-26).
    """
    from sqlalchemy import text
    with db.engine.connect() as conn:
        for sql in [
            "ALTER TABLE bitacoras ADD COLUMN frecuencia VARCHAR(10) NOT NULL DEFAULT 'diaria'",
            "ALTER TABLE bitacora_asignaciones ADD COLUMN dias VARCHAR(30)",
            "ALTER TABLE users ADD COLUMN session_token VARCHAR(36)",
            "ALTER TABLE patients ADD COLUMN contacto_emergencia_direccion TEXT",
            "ALTER TABLE patients ADD COLUMN contacto_emergencia_parentesco VARCHAR(80)",
            "ALTER TABLE bitacora_hab_registros ADD COLUMN supervisor_id VARCHAR(36)",
            "ALTER TABLE bitacora_hab_registros ADD COLUMN supervisor_firmado_at DATETIME",
            "ALTER TABLE medicos ADD COLUMN universidad_pregrado VARCHAR(200)",
            "ALTER TABLE medicos ADD COLUMN universidad_especialidad VARCHAR(200)",
            "ALTER TABLE medicos ADD COLUMN activo_aseguradora BOOLEAN NOT NULL DEFAULT 0",
            "ALTER TABLE medicos ADD COLUMN foto_profesional VARCHAR(200)",
            "DELETE FROM role_permissions WHERE role_id IN (SELECT id FROM roles WHERE name='lectura')",
            "DELETE FROM roles WHERE name='lectura'",
            "ALTER TABLE mant_planes ADD COLUMN programa VARCHAR(30) NOT NULL DEFAULT 'general'",
            # Bitácora Temperatura — nuevas columnas
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN mes INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN anio INTEGER NOT NULL DEFAULT 2025",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN equipo_tipo VARCHAR(50)",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN modelo_equipo VARCHAR(100)",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN numero_serie VARCHAR(100)",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN temp_max FLOAT",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN temp_min FLOAT",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN temp_avg FLOAT",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN hum_max FLOAT",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN hum_min FLOAT",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN hum_avg FLOAT",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN archivo_excel VARCHAR(200)",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN accion_correctiva BOOLEAN DEFAULT 0",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN accion_descripcion TEXT",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN aprobado_jefe BOOLEAN DEFAULT 0",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN aprobado_rs BOOLEAN DEFAULT 0",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN aprobacion_jefe_id VARCHAR(36)",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN aprobacion_rs_id VARCHAR(36)",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN aprobacion_fecha DATETIME",
            # Temperatura — formato oficial: gráfica + campos del reporte
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN grafica_svg TEXT",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN clave_doc VARCHAR(50)",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN ref_temp VARCHAR(100)",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN ref_humedad VARCHAR(100)",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN firma_realizo_nombre VARCHAR(150)",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN firma_rs_nombre VARCHAR(150)",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN firma_tercero_nombre VARCHAR(150)",
            "ALTER TABLE mant_bitacora_temperatura ADD COLUMN firma_tercero_rol VARCHAR(80)",
            # Bitácora Plagas — nuevas columnas
            "ALTER TABLE mant_bitacora_plagas ADD COLUMN tipo_servicio VARCHAR(50)",
            "ALTER TABLE mant_bitacora_plagas ADD COLUMN certificado_num VARCHAR(100)",
            "ALTER TABLE mant_bitacora_plagas ADD COLUMN aprobado_jefe BOOLEAN DEFAULT 0",
            "ALTER TABLE mant_bitacora_plagas ADD COLUMN aprobado_rs BOOLEAN DEFAULT 0",
            "ALTER TABLE mant_bitacora_plagas ADD COLUMN aprobacion_jefe_id VARCHAR(36)",
            "ALTER TABLE mant_bitacora_plagas ADD COLUMN aprobacion_rs_id VARCHAR(36)",
            "ALTER TABLE mant_bitacora_plagas ADD COLUMN aprobacion_fecha DATETIME",
            # Bitácora Calibración — nuevas columnas
            "ALTER TABLE mant_bitacora_calibracion ADD COLUMN empresa VARCHAR(150)",
            "ALTER TABLE mant_bitacora_calibracion ADD COLUMN aprobado_jefe BOOLEAN DEFAULT 0",
            "ALTER TABLE mant_bitacora_calibracion ADD COLUMN aprobacion_jefe_id VARCHAR(36)",
            "ALTER TABLE mant_bitacora_calibracion ADD COLUMN aprobacion_fecha DATETIME",
            # Consentimiento — expiración 72h
            "ALTER TABLE firmas_consentimientos ADD COLUMN expires_at DATETIME",
            # Paciente — campos sociodemográficos + facturación
            "ALTER TABLE patients ADD COLUMN ocupacion VARCHAR(100)",
            "ALTER TABLE patients ADD COLUMN lugar_nacimiento VARCHAR(150)",
            "ALTER TABLE patients ADD COLUMN estado_civil VARCHAR(20)",
            "ALTER TABLE patients ADD COLUMN identificacion_oficial_numero VARCHAR(50)",
            "ALTER TABLE patients ADD COLUMN identificacion_familiar_numero VARCHAR(50)",
            "ALTER TABLE patients ADD COLUMN aseguradora VARCHAR(50)",
            "ALTER TABLE patients ADD COLUMN no_requiere_factura BOOLEAN NOT NULL DEFAULT 0",
        ]:
            try:
                conn.execute(text(sql))
                conn.commit()
            except Exception:
                pass  # columna ya existe


def _migrate_agenda_schema():
    """DEPRECADO — usar `flask db migrate` + `flask db upgrade` para nuevas columnas.
    Esta función será eliminada en el siguiente deploy después del 2026-05-01.
    """
    from sqlalchemy import text
    ddl_statements = [
        """CREATE TABLE IF NOT EXISTS agenda_cirugias (
            id VARCHAR(36) PRIMARY KEY,
            fecha DATE NOT NULL,
            hora_inicio TIME NOT NULL,
            hora_fin TIME,
            paciente_id VARCHAR(36) REFERENCES patients(id),
            paciente_nombre_libre VARCHAR(200),
            medico_id VARCHAR(36) REFERENCES medicos(id),
            medico_nombre_libre VARCHAR(200),
            sala VARCHAR(50),
            tipo_procedimiento VARCHAR(200) NOT NULL,
            anestesiologo_id VARCHAR(36) REFERENCES medicos(id),
            anestesiologo VARCHAR(150),
            estado VARCHAR(20) NOT NULL DEFAULT 'programada',
            internamiento_id VARCHAR(36) REFERENCES internamientos(id),
            notas TEXT,
            created_by VARCHAR(36) REFERENCES users(id),
            created_at DATETIME,
            updated_at DATETIME
        )""",
        "CREATE INDEX IF NOT EXISTS ix_agenda_cirugias_fecha ON agenda_cirugias(fecha)",
        """CREATE TABLE IF NOT EXISTS agenda_consultas (
            id VARCHAR(36) PRIMARY KEY,
            fecha DATE NOT NULL,
            hora TIME NOT NULL,
            paciente_id VARCHAR(36) REFERENCES patients(id),
            paciente_nombre_libre VARCHAR(200),
            medico_id VARCHAR(36) NOT NULL REFERENCES medicos(id),
            consultorio VARCHAR(50),
            tipo_consulta VARCHAR(20) DEFAULT 'seguimiento',
            estado VARCHAR(20) NOT NULL DEFAULT 'programada',
            notas TEXT,
            created_by VARCHAR(36) REFERENCES users(id),
            created_at DATETIME,
            updated_at DATETIME
        )""",
        "CREATE INDEX IF NOT EXISTS ix_agenda_consultas_fecha ON agenda_consultas(fecha)",
        """CREATE TABLE IF NOT EXISTS medico_paciente (
            medico_id VARCHAR(36) NOT NULL REFERENCES medicos(id),
            paciente_id VARCHAR(36) NOT NULL REFERENCES patients(id),
            created_at DATETIME,
            PRIMARY KEY (medico_id, paciente_id)
        )""",
        """CREATE TABLE IF NOT EXISTS agenda_notif_config (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre VARCHAR(100) NOT NULL,
            whatsapp VARCHAR(20) NOT NULL,
            recibe_cirugia_semanal BOOLEAN NOT NULL DEFAULT 1,
            recibe_agenda_diaria BOOLEAN NOT NULL DEFAULT 0,
            activo BOOLEAN NOT NULL DEFAULT 1
        )""",
        "ALTER TABLE medicos ADD COLUMN whatsapp VARCHAR(20)",
        "ALTER TABLE agenda_cirugias ADD COLUMN medico_nombre_libre VARCHAR(200)",
        "ALTER TABLE agenda_cirugias ADD COLUMN anestesiologo_id VARCHAR(36) REFERENCES medicos(id)",
        "ALTER TABLE agenda_cirugias ADD COLUMN modalidad VARCHAR(10)",
        """CREATE TABLE IF NOT EXISTS medicos_sin_registrar (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre VARCHAR(200) NOT NULL UNIQUE,
            created_at DATETIME
        )""",
        """INSERT OR IGNORE INTO medicos_sin_registrar (nombre)
           SELECT DISTINCT medico_nombre_libre FROM agenda_cirugias
           WHERE medico_nombre_libre IS NOT NULL AND medico_nombre_libre != ''""",
        """INSERT OR IGNORE INTO medicos_sin_registrar (nombre)
           SELECT DISTINCT anestesiologo FROM agenda_cirugias
           WHERE anestesiologo_id IS NULL AND anestesiologo IS NOT NULL AND anestesiologo != ''""",
        # Bot WhatsApp bidireccional — permisos por destinatario
        "ALTER TABLE agenda_notif_config ADD COLUMN puede_cirugias_hoy BOOLEAN NOT NULL DEFAULT 0",
        "ALTER TABLE agenda_notif_config ADD COLUMN puede_cirugias_semana BOOLEAN NOT NULL DEFAULT 0",
        "ALTER TABLE agenda_notif_config ADD COLUMN puede_consultas_hoy BOOLEAN NOT NULL DEFAULT 0",
        "ALTER TABLE agenda_notif_config ADD COLUMN medico_id VARCHAR(36) REFERENCES medicos(id)",
        "ALTER TABLE agenda_notif_config ADD COLUMN recibe_nueva_cirugia BOOLEAN NOT NULL DEFAULT 0",
        # Fase 2: notificaciones proactivas
        "ALTER TABLE agenda_notif_config ADD COLUMN recibe_ingreso_paciente BOOLEAN NOT NULL DEFAULT 0",
        "ALTER TABLE agenda_notif_config ADD COLUMN recibe_recordatorio_cirugia BOOLEAN NOT NULL DEFAULT 0",
        "ALTER TABLE agenda_notif_config ADD COLUMN puede_cirugias_mes BOOLEAN NOT NULL DEFAULT 0",
        "ALTER TABLE agenda_cirugias ADD COLUMN recordatorio_2h_enviado DATE",
        "ALTER TABLE agenda_notif_config ADD COLUMN recibe_alerta_backup BOOLEAN NOT NULL DEFAULT 0",
        # Fase 1 bot pacientes — teléfono para recordatorio D-1
        "ALTER TABLE agenda_consultas ADD COLUMN paciente_telefono VARCHAR(20)",
        "ALTER TABLE agenda_notif_config ADD COLUMN puede_consultas_semana BOOLEAN NOT NULL DEFAULT 0",
        "ALTER TABLE agenda_notif_config ADD COLUMN recibe_alertas_consultas BOOLEAN NOT NULL DEFAULT 0",
        """CREATE TABLE IF NOT EXISTS conversacion_bot (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            numero VARCHAR(20) NOT NULL,
            estado VARCHAR(30) NOT NULL DEFAULT 'esperando_confirmacion',
            consulta_id VARCHAR(36) REFERENCES agenda_consultas(id),
            paciente_nombre VARCHAR(200),
            intentos INTEGER DEFAULT 0,
            expira_en DATETIME,
            created_at DATETIME,
            updated_at DATETIME
        )""",
        "CREATE INDEX IF NOT EXISTS ix_conversacion_bot_numero ON conversacion_bot(numero)",
        # Fase 3 booking autónomo — estado multi-turno
        "ALTER TABLE conversacion_bot ADD COLUMN datos_extra TEXT",
        # Consultorios — calendarios por sala
        """CREATE TABLE IF NOT EXISTS consultorios (
            id VARCHAR(36) PRIMARY KEY,
            nombre VARCHAR(100) NOT NULL,
            color VARCHAR(20) NOT NULL DEFAULT '#3B82F6',
            activo BOOLEAN NOT NULL DEFAULT 1,
            orden INTEGER DEFAULT 0
        )""",
        "ALTER TABLE agenda_consultas ADD COLUMN consultorio_id VARCHAR(36) REFERENCES consultorios(id)",
        "ALTER TABLE agenda_consultas ADD COLUMN duracion_min INTEGER NOT NULL DEFAULT 60",
        # Generador eléctrico MNT-PR-002-05
        """CREATE TABLE IF NOT EXISTS mant_bitacora_generador (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha DATE NOT NULL,
            items_json TEXT,
            observaciones TEXT,
            realizado_por_id VARCHAR(36) REFERENCES users(id),
            created_at DATETIME,
            aprobado_jefe BOOLEAN NOT NULL DEFAULT 0,
            aprobacion_jefe_id VARCHAR(36) REFERENCES users(id),
            aprobacion_jefe_fecha DATETIME,
            aprobado_rs BOOLEAN NOT NULL DEFAULT 0,
            aprobacion_rs_id VARCHAR(36) REFERENCES users(id),
            aprobacion_rs_fecha DATETIME
        )""",
    ]
    with db.engine.connect() as conn:
        for sql in ddl_statements:
            try:
                conn.execute(text(sql))
                conn.commit()
            except Exception:
                pass

        # Reasignar programa a planes que quedaron con 'general' por el ALTER TABLE DEFAULT
        fix_programa = [
            """UPDATE mant_planes SET programa='farmacia'
               WHERE programa='general'
               AND area_id IN (SELECT id FROM mant_areas WHERE nombre LIKE '%armacia%')""",
            """UPDATE mant_planes SET programa='agua_cloracion'
               WHERE programa='general'
               AND area_id IN (SELECT id FROM mant_areas
                               WHERE nombre LIKE '%Agua%' OR nombre LIKE '%loraci%')""",
        ]
        for sql in fix_programa:
            try:
                conn.execute(text(sql))
                conn.commit()
            except Exception:
                pass

        # Si medico_id en agenda_cirugias todavía tiene NOT NULL, recrear tabla para quitarlo
        cols = conn.execute(text("PRAGMA table_info(agenda_cirugias)")).fetchall()
        medico_col = next((c for c in cols if c[1] == 'medico_id'), None)
        if medico_col and medico_col[3] == 1:  # notnull = 1
            recreate = [
                """CREATE TABLE agenda_cirugias_new (
                    id VARCHAR(36) PRIMARY KEY,
                    fecha DATE NOT NULL,
                    hora_inicio TIME NOT NULL,
                    hora_fin TIME,
                    paciente_id VARCHAR(36) REFERENCES patients(id),
                    paciente_nombre_libre VARCHAR(200),
                    medico_id VARCHAR(36) REFERENCES medicos(id),
                    medico_nombre_libre VARCHAR(200),
                    sala VARCHAR(50),
                    tipo_procedimiento VARCHAR(200) NOT NULL,
                    anestesiologo VARCHAR(150),
                    estado VARCHAR(20) NOT NULL DEFAULT 'programada',
                    internamiento_id VARCHAR(36) REFERENCES internamientos(id),
                    notas TEXT,
                    created_by VARCHAR(36) REFERENCES users(id),
                    created_at DATETIME,
                    updated_at DATETIME
                )""",
                """INSERT INTO agenda_cirugias_new
                   SELECT id, fecha, hora_inicio, hora_fin, paciente_id, paciente_nombre_libre,
                          medico_id, medico_nombre_libre, sala, tipo_procedimiento, anestesiologo,
                          estado, internamiento_id, notas, created_by, created_at, updated_at
                   FROM agenda_cirugias""",
                "DROP TABLE agenda_cirugias",
                "ALTER TABLE agenda_cirugias_new RENAME TO agenda_cirugias",
                "CREATE INDEX IF NOT EXISTS ix_agenda_cirugias_fecha ON agenda_cirugias(fecha)",
            ]
            for sql in recreate:
                conn.execute(text(sql))
            conn.commit()


def _run_idempotent_ddl(label, ddl_list):
    """Helper para migraciones SQLite manuales: corre ALTER/CREATE silenciando
    "ya existe" pero logueando cualquier otra excepción para no enmascarar bugs."""
    from sqlalchemy import text
    from flask import current_app
    with db.engine.connect() as conn:
        for sql in ddl_list:
            try:
                conn.execute(text(sql))
                conn.commit()
            except Exception as exc:
                msg = str(exc).lower()
                # SQLite: "duplicate column name" o "already exists"
                if 'duplicate' in msg or 'already exists' in msg:
                    continue
                current_app.logger.warning(
                    f'{label}: DDL ignorado por error inesperado — {sql[:60]}...: {exc}')


def _migrate_private_reception_schema():
    _run_idempotent_ddl('migrate_private_reception', [
        """CREATE TABLE IF NOT EXISTS private_reception_patients (
            id VARCHAR(36) PRIMARY KEY,
            nombre VARCHAR(200) NOT NULL,
            telefono VARCHAR(30) NOT NULL,
            telefono_normalizado VARCHAR(15) NOT NULL UNIQUE,
            notas TEXT,
            activo BOOLEAN NOT NULL DEFAULT 1,
            created_by VARCHAR(36) REFERENCES users(id),
            created_at DATETIME,
            updated_at DATETIME
        )""",
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_private_reception_patients_tel ON private_reception_patients(telefono_normalizado)",
        "CREATE INDEX IF NOT EXISTS ix_private_reception_patients_nombre ON private_reception_patients(nombre)",
        """CREATE TABLE IF NOT EXISTS private_reception_consults (
            id VARCHAR(36) PRIMARY KEY,
            paciente_id VARCHAR(36) NOT NULL REFERENCES private_reception_patients(id),
            fecha DATE NOT NULL,
            hora TIME,
            duracion_min INTEGER NOT NULL DEFAULT 60,
            notas TEXT,
            tipo VARCHAR(20) NOT NULL DEFAULT 'agenda',
            activo BOOLEAN NOT NULL DEFAULT 1,
            created_by VARCHAR(36) REFERENCES users(id),
            created_at DATETIME,
            updated_at DATETIME
        )""",
        "CREATE INDEX IF NOT EXISTS ix_private_reception_consults_paciente ON private_reception_consults(paciente_id)",
        "CREATE INDEX IF NOT EXISTS ix_private_reception_consults_fecha ON private_reception_consults(fecha)",
        "ALTER TABLE private_reception_consults ADD COLUMN duracion_min INTEGER NOT NULL DEFAULT 60",
        """CREATE TABLE IF NOT EXISTS private_reception_documents (
            id VARCHAR(36) PRIMARY KEY,
            paciente_id VARCHAR(36) NOT NULL REFERENCES private_reception_patients(id),
            filename_original VARCHAR(255) NOT NULL,
            filename_storage VARCHAR(255) NOT NULL,
            mime_type VARCHAR(120),
            size_bytes INTEGER,
            activo BOOLEAN NOT NULL DEFAULT 1,
            uploaded_by VARCHAR(36) REFERENCES users(id),
            uploaded_at DATETIME
        )""",
        "CREATE INDEX IF NOT EXISTS ix_private_reception_documents_paciente ON private_reception_documents(paciente_id)",
    ])


def _migrate_medicos_documental_schema():
    """Columnas extra en `medicos` para gestión documental (aseguradoras GMM).
    La tabla `medico_documentos` la crea db.create_all() vía el modelo."""
    _run_idempotent_ddl('migrate_medicos_documental', [
        "ALTER TABLE medicos ADD COLUMN whatsapp VARCHAR(20)",
        "ALTER TABLE medicos ADD COLUMN rfc VARCHAR(13)",
        "ALTER TABLE medicos ADD COLUMN curp VARCHAR(18)",
        "ALTER TABLE medicos ADD COLUMN aseguradoras_terceros TEXT",
        "CREATE INDEX IF NOT EXISTS ix_medicos_rfc  ON medicos(rfc)",
        "CREATE INDEX IF NOT EXISTS ix_medicos_curp ON medicos(curp)",
    ])


def _migrate_medico_contactos_schema():
    """Tabla `medico_contactos` para reemplazar campos planos `telefono`/`whatsapp`
    en `medicos` con múltiples contactos por médico (móvil, asistente, etc.).
    `db.create_all()` también la crea por el modelo, pero esta migración
    explícita asegura el schema esperado y los índices."""
    _run_idempotent_ddl('migrate_medico_contactos', [
        """CREATE TABLE IF NOT EXISTS medico_contactos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            medico_id VARCHAR(36) NOT NULL REFERENCES medicos(id),
            tipo VARCHAR(20) NOT NULL DEFAULT 'movil',
            nombre VARCHAR(100),
            valor VARCHAR(120) NOT NULL,
            notas VARCHAR(200),
            principal BOOLEAN NOT NULL DEFAULT 0,
            orden INTEGER NOT NULL DEFAULT 0,
            created_at DATETIME,
            updated_at DATETIME
        )""",
        "CREATE INDEX IF NOT EXISTS ix_medico_contactos_medico_id ON medico_contactos(medico_id)",
    ])


def _migrate_cuenta_descuento_schema():
    """Columnas para descuento porcentual + cortesía sin borrar renglones.
    Preserva la historia de cargos reales (importante para stats de utilización)."""
    _run_idempotent_ddl('migrate_cuenta_descuento', [
        "ALTER TABLE cuentas ADD COLUMN descuento_pct NUMERIC(5, 2) NOT NULL DEFAULT 0",
        "ALTER TABLE cuentas ADD COLUMN descuento_motivo VARCHAR(200)",
        "ALTER TABLE cargos  ADD COLUMN cortesia BOOLEAN NOT NULL DEFAULT 0",
        "ALTER TABLE cargos  ADD COLUMN cortesia_motivo VARCHAR(200)",
    ])


def _migrate_firma_versiones():
    """Versionado de firmas: backfill de una versión inicial por usuario que ya
    tenga firma, fechada en el año 2000 para que todo documento histórico
    resuelva a la firma actual (sin cambio visible). De aquí en adelante, cada
    cambio de firma agrega una versión nueva y los documentos quedan anclados a
    la firma con la que se firmaron. La tabla la crea db.create_all(). Idempotente."""
    from datetime import datetime as _dt
    from app.models.user import User
    from app.models.firma import UserFirmaVersion

    insp = db.inspect(db.engine)
    if 'user_firma_versiones' not in insp.get_table_names():
        UserFirmaVersion.__table__.create(db.engine, checkfirst=True)

    SENTINEL = _dt(2000, 1, 1)
    nuevos = 0
    for u in User.query.filter(User.firma_imagen.isnot(None)).all():
        if UserFirmaVersion.query.filter_by(user_id=u.id).first():
            continue
        db.session.add(UserFirmaVersion(
            user_id=u.id, firma_imagen=u.firma_imagen,
            created_at=SENTINEL, created_by=None,
        ))
        nuevos += 1
    if nuevos:
        db.session.commit()


def _migrate_roperia_funda_almohada():
    """Inserta 'Funda para Almohada' en Ropería y Ropería CEyE si no existe.
    Las bitácoras ya están en producción y _seed_bitacoras es no-op cuando
    tienen items; esta migración inserta el ítem nuevo respetando registros previos."""
    from app.models.bitacora import Bitacora, BitacoraItem
    cant_por_clave = {
        'ENF-PR-001-11': '50',
        'ENF-PR-001-17': '05',
    }
    cambios = False
    for clave, cant in cant_por_clave.items():
        b = Bitacora.query.filter_by(clave=clave).first()
        if not b:
            continue
        existe = BitacoraItem.query.filter_by(
            bitacora_id=b.id, nombre='Funda para Almohada'
        ).first()
        if existe:
            continue
        max_orden = db.session.query(db.func.max(BitacoraItem.orden))\
            .filter_by(bitacora_id=b.id).scalar() or -1
        db.session.add(BitacoraItem(
            bitacora_id=b.id,
            orden=max_orden + 1,
            grupo=None,
            nombre='Funda para Almohada',
            cantidad_stock=cant,
        ))
        cambios = True
    if cambios:
        db.session.commit()


def _seed_bitacoras():
    """Inserta las 15 bitácoras de enfermería con sus ítems si no existen."""
    from app.models.bitacora import Bitacora, BitacoraItem, BitacoraColumna
    import json as _json

    # ── Datos de las bitácoras ─────────────────────────────────────────────
    # Formato: (clave, nombre, tipo, doble_firma, frecuencia)
    bitacoras_data = [
        ('ENF-PR-001-01', 'Material Sala 1',                       'checklist',   False, 'diaria'),
        ('ENF-PR-001-02', 'Material Sala 2',                       'checklist',   False, 'diaria'),
        ('ENF-PR-001-03', 'Material Sala 3',                       'checklist',   False, 'diaria'),
        ('ENF-PR-001-04', 'Material Sala 4',                       'checklist',   False, 'diaria'),
        ('ENF-PR-001-05', 'Instrumental de CEYE',                  'checklist',   False, 'diaria'),
        ('ENF-PR-001-06', 'Bitácora Central 1',                    'checklist',   False, 'diaria'),
        ('ENF-PR-001-07', 'Bitácora Central 3',                    'checklist',   False, 'diaria'),
        ('ENF-PR-001-08', 'Almacén Equipo Médico',                 'checklist',   False, 'diaria'),
        ('ENF-PR-001-09', 'Recuperación',                          'checklist',   False, 'diaria'),
        ('ENF-PR-001-10', 'Cunero',                                'checklist',   False, 'diaria'),
        ('ENF-PR-001-11', 'Ropería',                               'checklist',   False, 'diaria'),
        ('ENF-PR-001-12', 'Bitácora de Exhaustivos',               'log',         True,  'diaria'),
        ('ENF-PR-001-13', 'Recepción del Carro de Paro',           'log',         True,  'diaria'),
        ('ENF-PR-001-14', 'Revisión de Caducidades Carro de Paro', 'caducidades', True,  'mensual'),
        ('ENF-PR-001-15', 'Prueba de Desfibrilador',               'log',         True,  'semanal'),
        ('ENF-PR-001-16', 'Sala de Yesos',                         'checklist',   False, 'por_evento'),
        ('ENF-PR-001-17', 'Ropería CEyE',                          'checklist',   False, 'diaria'),
        ('ENF-PR-001-18', 'Esterilización (CEYE)',                 'log',         False, 'diaria'),
        ('ENF-HAB-001',   'Ropa de Habitaciones',                  'habitaciones', False, 'diaria'),
    ]

    for clave, nombre, tipo, doble, freq in bitacoras_data:
        existing = Bitacora.query.filter_by(clave=clave).first()
        if not existing:
            db.session.add(Bitacora(clave=clave, nombre=nombre, tipo=tipo,
                                    area='enfermeria', doble_firma=doble,
                                    frecuencia=freq))
        elif existing.frecuencia != freq:
            existing.frecuencia = freq
    db.session.commit()

    # ── Ítems de bitácoras checklist ───────────────────────────────────────
    items_sala = [
        (None, 'Mesa Quirúrgica',           '1'),
        (None, 'Mesa Pasteur',              '1'),
        (None, 'Mesa Riñón',                '1'),
        (None, 'Mesa Mayo',                 '1'),
        (None, 'Máquina de Anestesio',      '1'),
        (None, 'Monitor C/Cable',           '1/1'),
        (None, 'Cauterio C/Placa',          '1/1'),
        (None, 'Aspirador c/Frasco',        '1/1'),
        (None, 'Braceras',                  '2'),
        (None, 'Tripie',                    '1'),
        (None, 'Banco de Altura',           '1'),
        (None, 'Bancos',                    '3'),
        (None, 'Contenedor Punzocortantes', '1'),
        (None, 'Bote de RPBI',              '2'),
        (None, 'Toma de Oxígeno',           '1'),
        (None, 'Toma de Aire',              '1'),
        (None, 'Negatoscopio',              '1'),
        (None, 'Teléfono',                  '1'),
        (None, 'Frasco de Isodine',         '1'),
        (None, 'Frasco de Alcohol',         '1'),
        (None, 'Frasco de Benzal',          '1'),
        (None, 'Frasco de Jabón',           '1'),
        (None, 'Agua Oxigenada',            '1'),
        (None, 'Microdacyn',                '1'),
        (None, 'Torundero',                 '1'),
        (None, 'Benjuí',                    '1'),
        (None, 'Pinza de Traslado',         '1'),
        (None, 'Cinta',                     '1'),
        (None, 'Tabla de Expediente',       '1'),
        (None, 'Quirófano Limpio',          None),
    ]

    items_ceye = [
        ('GAVETA 1', 'GAVETA 1',              None,  True),
        ('GAVETA 1', 'Frascos',               '3',   False),
        ('GAVETA 1', 'Flaneras',              '8',   False),
        ('GAVETA 1', 'Tinteros',              '4',   False),
        ('GAVETA 1', 'Anoscopios',            '3',   False),
        ('GAVETA 1', 'Maleables',             '1',   False),
        ('GAVETA 1', 'Separador Honey',       '1',   False),
        ('GAVETA 1', 'Valvas Sims',           '3',   False),
        ('GAVETA 1', 'Separador Sullivan',    '1/1', False),
        ('GAVETA 2', 'GAVETA 2',              None,  True),
        ('GAVETA 2', 'Valvas',                '5',   False),
        ('GAVETA 2', 'Valvas Sullivan',       '2',   False),
        ('GAVETA 2', 'Espejo Vaginal',        '3',   False),
        ('GAVETA 2', 'Separador Balfut',      '6',   False),
        ('GAVETA 2', 'Separador Diver',       '4',   False),
        ('GAVETA 3', 'GAVETA 3',              None,  True),
        ('GAVETA 3', 'Charola para Cesárea',         '2',   False),
        ('GAVETA 3', 'Charola de Cirugía Menor',     '6',   False),
        ('GAVETA 3', 'Equipo de Sutura',             '1',   False),
        ('GAVETA 3', 'Equipo Circuncisión Pediátrica','1',  False),
        ('GAVETA 3', 'Equipo Circuncisión Adulto',   '1',   False),
        ('GAVETA 3', 'Equipo Dr. Remess',            '1',   False),
        ('GAVETA 4', 'GAVETA 4',              None,  True),
        ('GAVETA 4', 'Palanganas',            '12',  False),
        ('GAVETA 4', 'Riñones',               '5',   False),
        ('GAVETA 4', 'Charola',               '3',   False),
        ('GAVETA 4', 'Equipo de Bloqueo',     '6',   False),
        ('ESTANTE 1', 'ESTANTE 1',            None,  True),
        ('ESTANTE 1', 'Pinza Gine',           '8',   False),
        ('ESTANTE 1', 'Pinza Swit',           '4',   False),
        ('ESTANTE 1', 'Coladera',             '2',   False),
        ('ESTANTE 1', 'Pinza Anillo',         '1',   False),
        ('ESTANTE 1', 'Porta Aguja',          '8',   False),
        ('ESTANTE 1', 'Paquete C/2 de Sen Miller',   '8', False),
        ('ESTANTE 1', 'Paquete de Adson',     '8',   False),
        ('ESTANTE 1', 'Paquetes de Allis',    '8',   False),
        ('ESTANTE 1', 'Tijera de Mayo',       '8',   False),
        ('ESTANTE 1', 'Tijera de Metzen',     '8',   False),
        ('ESTANTE 1', 'Pinzas de Disección',  '8',   False),
        ('ESTANTE 2', 'ESTANTE 2',            None,  True),
        ('ESTANTE 2', 'Pinzas Bacokc',        '7',   False),
        ('ESTANTE 2', 'Pinzas Piel y Campo',  '13',  False),
        ('ESTANTE 2', 'Pinzas Rochester',     '4',   False),
        ('ESTANTE 2', 'Pinzas Pozzy',         '7',   False),
        ('ESTANTE 2', 'Pinzas Kocher',        '14',  False),
        ('ESTANTE 2', 'Pinzas Mosquito',      '14',  False),
        ('ESTANTE 2', 'Cuchara',              '1',   False),
        ('ESTANTE 2', 'Onfalotomo',           '3',   False),
        ('ESTANTE 2', 'Regla',                '1',   False),
        ('ESTANTE 2', 'Pinza Kelly Curva',    '0',   False),
        ('ESTANTE 2', 'Pinza Kelly Recta',    '0',   False),
        ('ESTANTE 2', 'Pinza Lattey',         '0',   False),
        ('ESTANTE 2', 'Pinza Bozeman',        '0',   False),
        ('ESTANTE 2', 'Tijera Mixta',         '1',   False),
        ('ESTANTE 2', 'Paq. Separador Richarson',    '5', False),
        ('ESTANTE 2', 'Paq. Separador Farabeut',     '3', False),
        ('ESTANTE 2', 'Paq. Dilatadores',     '2',   False),
        ('ESTANTE 2', 'Forceps',              '1',   False),
        ('ESTANTE 2', 'Charola de Exploración','1',  False),
        ('ESTANTE 2', 'Charola Mayo',         '3',   False),
        ('ESTANTE 2', 'Charola de Histerectomía',    '2', False),
        ('ESTANTE 2', 'Separador Harrigton',  '1',   False),
        ('ESTANTE 2', 'Charola Legrado',      '2',   False),
        ('ESTANTE 2', 'Mango Bisturí',        '9',   False),
        ('ESTANTE 2', "Frasier 9' 11' 12'",   '3',   False),
        ('ESTANTE 2', 'Separador Herina',     '1',   False),
        ('ESTANTE 2', 'Osteotomo',            '1',   False),
        ('ESTANTE 2', 'Paq. Pinza Garra',     '4',   False),
        ('ESTANTE 2', 'Paq. Separador Parker','5',   False),
        ('ESTANTE 2', 'Separador Automático', '1',   False),
        ('ESTANTE 2', 'Paq. Clamps Curvas',   '2',   False),
        ('ESTANTE 2', 'Tijeras Iris',         '2',   False),
        ('ESTANTE 2', 'Piel y campo no penetrante',  '1', False),
    ]

    items_central = [
        (None, 'Baumanometros',                '1'),
        (None, 'Estetoscopio',                 '2'),
        (None, 'Termómetro',                   '2'),
        (None, 'Glucómetro',                   '1'),
        (None, 'Charola Metálica',             '1'),
        (None, 'Oximetro',                     '2'),
        (None, 'Tijeras',                      '1'),
        (None, 'Torniquete',                   '1'),
        (None, 'Contenedor de Punzocortantes', '1'),
        (None, 'Silla',                        '1'),
        (None, 'Reloj',                        '1'),
        (None, 'Torundas',                     '1'),
        (None, 'Juego de Cintas',              '1'),
        (None, 'Alcohol',                      '1'),
        (None, 'Agua Oxigenada',               '1'),
        (None, 'Benjuí',                       '1'),
        (None, 'Jabón',                        '1'),
        (None, 'Microdacyn',                   '1'),
        (None, 'Isodine',                      '1'),
        (None, 'Benzal',                       '1'),
    ]

    items_almacen = [
        ('ROPA DE CAMA',  'ROPA DE CAMA',         None,  True),
        ('ROPA DE CAMA',  'Sabana Estándar',       '1',   False),
        ('ROPA DE CAMA',  'Sabana Clínica',        '1',   False),
        ('ROPA DE CAMA',  'Cobertores',            '1',   False),
        ('ROPA DE CAMA',  'Almohadas',             '1',   False),
        ('ROPA DE CAMA',  'Fundas Para Almohadas', '1',   False),
        ('ROPA DE CAMA',  'Batas',                 '1/1', False),
        ('ROPA DE CAMA',  'Toallas',               '1/1', False),
        ('EQUIPO MÉDICO', 'EQUIPO MÉDICO',         None,  True),
        ('EQUIPO MÉDICO', 'Torre',                 '1',   False),
        ('EQUIPO MÉDICO', 'Cuna Térmica',          '2',   False),
        ('EQUIPO MÉDICO', 'Cauterio Excalibur',    '2',   False),
        ('EQUIPO MÉDICO', 'Cauterio Bard',         '1',   False),
        ('EQUIPO MÉDICO', 'Cal Sodada',            '1',   False),
        ('EQUIPO MÉDICO', 'Mesa Mayo',             '2',   False),
        ('EQUIPO MÉDICO', 'Centrifugado',          '1',   False),
        ('EQUIPO MÉDICO', 'Pierneras',             '9',   False),
        ('EQUIPO MÉDICO', 'Capnografo',            '1',   False),
        ('EQUIPO MÉDICO', 'Extractor',             '1',   False),
        ('EQUIPO MÉDICO', 'Tanque de O2',          '1',   False),
        ('EQUIPO MÉDICO', 'Lámpara UV',            '1',   False),
        ('EQUIPO MÉDICO', 'Aspirador Dr. Navarrete','1',  False),
    ]

    items_recuperacion = [
        (None, 'Camilla de Parto',             '1'),
        (None, 'Camillas',                     '3'),
        (None, 'Camillas de Traslado',         '1'),
        (None, 'Banco de Altura',              '1'),
        (None, 'Teléfono',                     '1'),
        (None, 'Tripies',                      '2'),
        (None, 'Soplete',                      '1'),
        (None, 'Baumanometro y Estetoscopio',  '1/1'),
        (None, 'Oximetro',                     '1'),
        (None, 'Cintas',                       '1'),
        (None, 'Torundero',                    '1'),
        (None, 'Cydex',                        '3'),
        (None, 'Control para el aire',         '1'),
        (None, 'Silla',                        '2'),
        (None, 'Bote Para la Ropa',            '1'),
        (None, 'Cobertores',                   '3'),
        (None, 'Almohadas',                    '3'),
        (None, 'Recuperación Limpio',          None),
    ]

    items_cunero = [
        (None, 'Bacinete',         '4'),
        (None, 'Colchones',        '7'),
        (None, 'Almohadas',        '3'),
        (None, 'Incubadora',       '3'),
        (None, 'Bascula',          '2'),
        (None, 'Microdacyn',       '1'),
        (None, 'Teléfono',         '1'),
        (None, 'Esterilizador',    '1'),
        (None, 'Horno',            '1'),
        (None, 'Sábanas Bebé',     '15'),
        (None, 'Escafandra',       '1'),
        (None, 'Oximetro',         '1'),
        (None, 'Cinta Métrica',    '1'),
        (None, 'Cojinete',         '1'),
        (None, 'Estetoscopio',     '1'),
        (None, 'Crema',            '1'),
        (None, 'Shampoo',          '1'),
        (None, 'Peine',            '1'),
        (None, 'Cepillo',          '1'),
        (None, 'Toalla baño bebé', '3'),
    ]

    items_roperia = [
        (None, 'Cx mayor',           '10'),
        (None, 'Cx menor',           '10'),
        (None, 'B. 3 batas',         '15'),
        (None, 'B. parto',           '10'),
        (None, 'B. 1 bata',          '20'),
        (None, 'B. pierneras',       '05'),
        (None, 'S. pie',             '05'),
        (None, 'S. hendida',         '05'),
        (None, 'B. 4 campos',        '10'),
        (None, 'Sabana regular',     '80'),
        (None, 'Sabana clínica',     '50'),
        (None, 'Funda para Almohada','50'),
        (None, 'Bata paciente',      '70'),
        (None, 'Toallas p/baño',     '15'),
        (None, 'Cobertores',         '20'),
    ]

    items_roperia_ceye = [
        (None, 'Cx mayor',           '05'),
        (None, 'Cx menor',           '05'),
        (None, 'B. 3 batas',         '05'),
        (None, 'B. parto',           '05'),
        (None, 'B. 1 bata',          '05'),
        (None, 'B. pierneras',       '05'),
        (None, 'S. pie',             '05'),
        (None, 'S. hendida',         '05'),
        (None, 'B. 4 campos',        '05'),
        (None, 'Sabana regular',     '05'),
        (None, 'Sabana clínica',     '05'),
        (None, 'Funda para Almohada','05'),
        (None, 'Bata paciente',      '05'),
        (None, 'Toallas p/baño',     '05'),
        (None, 'Cobertores',         '05'),
    ]

    items_caducidades = [
        ('MEDICAMENTOS', 'MEDICAMENTOS',            None,        None, True),
        ('MEDICAMENTOS', 'Epinefrina/Adrenalina',   '1 mg/ml',   '3',  False),
        ('MEDICAMENTOS', 'Atropina',                '1 mg/ml',   '3',  False),
        ('MEDICAMENTOS', 'Digoxina',                '0.5 mg/2ml','1',  False),
        ('MEDICAMENTOS', 'Bicarbonato Sodio 7.5%',  '3.75mg/50ml','2', False),
        ('MEDICAMENTOS', 'Bicarbonato Sodio 7.5%',  '0.75mg/10ml','3', False),
        ('MEDICAMENTOS', 'Gluconato de Calcio',     '100mg/10ml','1',  False),
        ('MEDICAMENTOS', 'Sulfato de Magnesio',     '1gr/10ml',  '1',  False),
        ('MEDICAMENTOS', 'Agua Inyectable',         '10ml',      '3',  False),
        ('MEDICAMENTOS', 'Dopamina',                '200mg/5ml', '1',  False),
        ('MEDICAMENTOS', 'Norepinefrina',           '4mg/4ml',   '2',  False),
        ('MEDICAMENTOS', 'Lidocaína 50ml',          '20mg/ml',   '1',  False),
        ('MEDICAMENTOS', 'Lidocaína Spray',         '10%',       '1',  False),
        ('MEDICAMENTOS', 'Hidrocortisona',          '10mg/3ml',  '1',  False),
        ('MEDICAMENTOS', 'Hidrocortisona',          '500mg/3ml', '1',  False),
        ('MEDICAMENTOS', 'Metilprednisolona',       '500mg/8ml', '1',  False),
        ('MEDICAMENTOS', 'Dextrosa 50%',            '25gr/50ml', '1',  False),
        ('MEDICAMENTOS', 'Relacum',                 '15mg/3ml',  '1',  False),
        ('MEDICAMENTOS', 'Fenitoína',               '250mg/5ml', '1',  False),
        ('MEDICAMENTOS', 'Amiodarona',              '150mg/3ml', '1',  False),
        ('MEDICAMENTOS', 'Dexametasona',            '8mg/2ml',   '1',  False),
        ('CAJÓN 1 — VÍA AÉREA', 'CAJÓN 1 — VÍA AÉREA',           None, None, True),
        ('CAJÓN 1 — VÍA AÉREA', 'Mango Laringoscopio Adulto',     None, '1',  False),
        ('CAJÓN 1 — VÍA AÉREA', 'Hoja Laringoscopio Recta #4',    None, '1',  False),
        ('CAJÓN 1 — VÍA AÉREA', 'Hoja Laringoscopia Curva #4',    None, '1',  False),
        ('CAJÓN 1 — VÍA AÉREA', 'Hoja Laringoscopia Curva #3',    None, '1',  False),
        ('CAJÓN 1 — VÍA AÉREA', 'Hoja Laringoscopio Curva #2',    None, '1',  False),
        ('CAJÓN 1 — VÍA AÉREA', 'Hoja Laringoscopio Curva #1',    None, '1',  False),
        ('CAJÓN 2 — VÍA AÉREA', 'CAJÓN 2 — VÍA AÉREA',           None, None, True),
        ('CAJÓN 2 — VÍA AÉREA', 'Cánula Endotraqueal #6',         None, '2',  False),
        ('CAJÓN 2 — VÍA AÉREA', 'Cánula Endotraqueal #7',         None, '2',  False),
        ('CAJÓN 2 — VÍA AÉREA', 'Cánula Endotraqueal #7.5',       None, '2',  False),
        ('CAJÓN 2 — VÍA AÉREA', 'Cánula Endotraqueal #8',         None, '2',  False),
        ('CAJÓN 2 — VÍA AÉREA', 'Cánula Endotraqueal #8.5',       None, '2',  False),
        ('CAJÓN 2 — VÍA AÉREA', 'Mascarilla Laríngea #4',         None, '1',  False),
        ('CAJÓN 2 — VÍA AÉREA', 'Cánula Guedel #8/#9/#10',        None, '1',  False),
        ('CAJÓN 2 — VÍA AÉREA', 'Guías para Intubación',          None, '2',  False),
        ('CAJÓN 2 — VÍA AÉREA', 'Pinza Magguil',                  None, '1',  False),
        ('CAJÓN 2 — VÍA AÉREA', 'Cubrebocas con Careta',          None, '2',  False),
        ('CAJÓN 2 — VÍA AÉREA', 'Cubrebocas',                     None, '5',  False),
        ('CAJÓN 2 — VÍA AÉREA', 'Yamkawer',                       None, '1',  False),
        ('CAJÓN 2 — VÍA AÉREA', 'Mascarilla Reservorio',          None, '1',  False),
        ('CAJÓN 2 — VÍA AÉREA', 'Puntas Nasales Adulto',          None, '1',  False),
        ('CAJÓN 3 — CIRCULACIÓN', 'CAJÓN 3 — CIRCULACIÓN',        None, None, True),
        ('CAJÓN 3 — CIRCULACIÓN', 'Equipo Venoclisis',             None, '1',  False),
        ('CAJÓN 3 — CIRCULACIÓN', 'Jeringa 60ml',                  None, '1',  False),
        ('CAJÓN 3 — CIRCULACIÓN', 'Jeringas 20ml',                 None, '3',  False),
        ('CAJÓN 3 — CIRCULACIÓN', 'Jeringas 10ml',                 None, '3',  False),
        ('CAJÓN 3 — CIRCULACIÓN', 'Jeringas 5ml',                  None, '3',  False),
        ('CAJÓN 3 — CIRCULACIÓN', 'Jeringas 3ml',                  None, '3',  False),
        ('CAJÓN 3 — CIRCULACIÓN', 'Agujas #20',                    None, '5',  False),
        ('CAJÓN 3 — CIRCULACIÓN', 'Agujas #18',                    None, '5',  False),
        ('CAJÓN 3 — CIRCULACIÓN', 'Jelcos #18',                    None, '2',  False),
        ('CAJÓN 3 — CIRCULACIÓN', 'Jelcos #20',                    None, '2',  False),
        ('CAJÓN 3 — CIRCULACIÓN', 'Jelcos #22',                    None, '2',  False),
        ('CAJÓN 3 — CIRCULACIÓN', 'Jelcos #24',                    None, '2',  False),
        ('CAJÓN 3 — CIRCULACIÓN', 'Gasas 10x10 Sencillas',         None, '5',  False),
        ('CAJÓN 3 — CIRCULACIÓN', 'Gasas 10x10 Dobles',            None, '3',  False),
        ('CAJÓN 3 — CIRCULACIÓN', 'Pares Guantes Ambiderm',        None, '5',  False),
        ('CAJÓN 3 — CIRCULACIÓN', 'Electrodos Adultos',            None, '10', False),
        ('CAJÓN 3 — CIRCULACIÓN', 'Toallitas Alcoholadas',         None, '10', False),
        ('CAJÓN 4',  'CAJÓN 4',                                    None, None, True),
        ('CAJÓN 4',  'Resucitador Manual Adulto',                  None, '1',  False),
        ('CAJÓN 4',  'Tubo para Aspiración',                       None, '1',  False),
        ('CAJÓN 4',  'Hartmann 1000cc',                            None, '1',  False),
        ('CAJÓN 4',  'Salina 1000cc',                              None, '1',  False),
        ('CAJÓN 4',  'Mixta 1000cc',                               None, '1',  False),
        ('CAJÓN 4',  'Sol PI 1000cc',                              None, '1',  False),
        ('CAJÓN 4',  'Dx5% 1000cc',                                None, '1',  False),
        ('CAJÓN 4',  'Voluven 500cc',                              None, '1',  False),
        ('CAJÓN 4',  'Salina 500cc',                               None, '1',  False),
        ('CAJÓN 4',  'Hartmann 500cc',                             None, '1',  False),
        ('CAJÓN 4',  'Dx5% 250cc',                                 None, '1',  False),
        ('CAJÓN 4',  'Hartmann 250cc',                             None, '1',  False),
        ('CAJÓN 4',  'Salina 250cc',                               None, '1',  False),
        ('CAJÓN 4',  'Salinas 100cc',                              None, '2',  False),
        ('ANEXOS',   'ANEXOS',                                     None, None, True),
        ('ANEXOS',   'Gel Conductor',                              None, '1',  False),
        ('ANEXOS',   'Tabla',                                      None, '1',  False),
    ]

    items_sala_yesos = [
        (None, 'Mesa Quirúrgica',      '1'),
        (None, 'Mesa Auxiliar',        '1'),
        (None, 'Camilla',              '1'),
        (None, 'Tarja',                '1'),
        (None, 'Máquina de Anestesia', '1'),
        (None, 'Monitor c/Cable',      '1/1'),
        (None, 'Aspirador c/Frasco',   '2/1'),
        (None, 'Lámpara',              '1'),
        (None, 'Braceras',             '2'),
        (None, 'Tripié',               '1'),
        (None, 'Banco de Altura',      '1'),
        (None, 'Banco',                '1'),
        (None, 'Bote de RPBI',         '1'),
        (None, 'Toma de Oxígeno',      '1'),
        (None, 'Control p/el Aire',    '1'),
        (None, 'Aire Acondicionado',   '1'),
        (None, 'Reloj',                '1'),
        (None, 'Toma de Aire',         '1'),
        (None, 'Frasco de Isodine',    '1'),
        (None, 'Frasco de Alcohol',    '1'),
        (None, 'Frasco de Benzal',     '1'),
        (None, 'Frasco de Jabón',      '1'),
        (None, 'Agua Oxigenada',       '1'),
        (None, 'Microdacyn',           '1'),
        (None, 'Torundero',            '1'),
        (None, 'Pinza de Traslado',    '1'),
        (None, 'Cinta',                '1'),
        (None, 'Tabla de Expediente',  '1'),
        (None, 'Batas',                '2'),
        (None, 'Sábana Regular',       '2'),
        (None, 'Almohada',             '1'),
        (None, 'Cobertor',             '1'),
        (None, 'Área de Yesos Limpia', None),
        (None, 'Firma de Enfermería',  None),
    ]

    def _add_items_simple(bitacora, items):
        if bitacora.items.count() > 0:
            return
        for i, (grupo, nombre, cant) in enumerate(items):
            db.session.add(BitacoraItem(bitacora_id=bitacora.id, orden=i,
                grupo=grupo, nombre=nombre, cantidad_stock=cant))

    def _add_items_grouped(bitacora, items):
        if bitacora.items.count() > 0:
            return
        for i, (grupo, nombre, cant, es_sep) in enumerate(items):
            db.session.add(BitacoraItem(bitacora_id=bitacora.id, orden=i,
                grupo=grupo, nombre=nombre, cantidad_stock=cant, es_separador=es_sep))

    def _add_items_caducidades(bitacora, items):
        if bitacora.items.count() > 0:
            return
        for i, (grupo, nombre, pres, cant, es_sep) in enumerate(items):
            db.session.add(BitacoraItem(bitacora_id=bitacora.id, orden=i,
                grupo=grupo, nombre=nombre, presentacion=pres,
                cantidad_stock=cant, es_separador=es_sep))

    for clave in ['ENF-PR-001-01', 'ENF-PR-001-02', 'ENF-PR-001-03', 'ENF-PR-001-04']:
        b = Bitacora.query.filter_by(clave=clave).first()
        if b:
            _add_items_simple(b, items_sala)

    b = Bitacora.query.filter_by(clave='ENF-PR-001-05').first()
    if b:
        _add_items_grouped(b, items_ceye)

    for clave in ['ENF-PR-001-06', 'ENF-PR-001-07']:
        b = Bitacora.query.filter_by(clave=clave).first()
        if b:
            _add_items_simple(b, items_central)

    b = Bitacora.query.filter_by(clave='ENF-PR-001-08').first()
    if b:
        _add_items_grouped(b, items_almacen)

    b = Bitacora.query.filter_by(clave='ENF-PR-001-09').first()
    if b:
        _add_items_simple(b, items_recuperacion)

    b = Bitacora.query.filter_by(clave='ENF-PR-001-10').first()
    if b:
        _add_items_simple(b, items_cunero)

    b = Bitacora.query.filter_by(clave='ENF-PR-001-11').first()
    if b:
        _add_items_simple(b, items_roperia)

    b = Bitacora.query.filter_by(clave='ENF-PR-001-17').first()
    if b:
        _add_items_simple(b, items_roperia_ceye)

    b = Bitacora.query.filter_by(clave='ENF-PR-001-14').first()
    if b:
        _add_items_caducidades(b, items_caducidades)

    b = Bitacora.query.filter_by(clave='ENF-PR-001-16').first()
    if b:
        _add_items_simple(b, items_sala_yesos)

    items_ropa_hab = [
        ('Ropa de Cama', 'Sábana en Cama (Regular)',  None),
        ('Ropa de Cama', 'Sábana en Cama (Clínica)',  None),
        ('Ropa de Cama', 'Cobertor',                  None),
        ('Ropa de Cama', 'Funda para Almohada',       None),
        ('Ropa de Cama', 'Almohada',                  None),
        ('Ropa de Cama', 'Bata para Paciente',        None),
        ('Mobiliario',   'Tripié',                    None),
        ('Mobiliario',   'Mesa Puente',               None),
        ('Mobiliario',   'Toma de Oxígeno',           None),
        ('Mobiliario',   'Toma de Aire',              None),
        ('Ambiente',     'Limpieza',                  None),
    ]
    b = Bitacora.query.filter_by(clave='ENF-HAB-001').first()
    if b:
        _add_items_simple(b, items_ropa_hab)

    # ── Columnas para bitácoras tipo log ───────────────────────────────────
    b12 = Bitacora.query.filter_by(clave='ENF-PR-001-12').first()
    if b12 and b12.columnas.count() == 0:
        db.session.add(BitacoraColumna(bitacora_id=b12.id, orden=0,
            nombre='dia', label='Día', tipo_campo='date'))
        db.session.add(BitacoraColumna(bitacora_id=b12.id, orden=1,
            nombre='no_quirofano', label='No. Quirófano', tipo_campo='text'))
        db.session.add(BitacoraColumna(bitacora_id=b12.id, orden=2,
            nombre='hora', label='Hora (24hrs)', tipo_campo='time'))

    b13 = Bitacora.query.filter_by(clave='ENF-PR-001-13').first()
    if b13 and b13.columnas.count() == 0:
        db.session.add(BitacoraColumna(bitacora_id=b13.id, orden=0,
            nombre='turno', label='Turno', tipo_campo='select',
            opciones=_json.dumps(['Matutino', 'Vespertino', 'Nocturno'])))
        db.session.add(BitacoraColumna(bitacora_id=b13.id, orden=1,
            nombre='no_candado', label='N° de Candado', tipo_campo='text'))

    b15 = Bitacora.query.filter_by(clave='ENF-PR-001-15').first()
    if b15 and b15.columnas.count() == 0:
        db.session.add(BitacoraColumna(bitacora_id=b15.id, orden=0,
            nombre='turno', label='Turno', tipo_campo='select',
            opciones=_json.dumps(['Matutino', 'Vespertino', 'Nocturno'])))
        db.session.add(BitacoraColumna(bitacora_id=b15.id, orden=1,
            nombre='resultado', label='Resultado', tipo_campo='select',
            opciones=_json.dumps(['Funciona correctamente',
                                  'No funciona',
                                  'Requiere mantenimiento'])))
        db.session.add(BitacoraColumna(bitacora_id=b15.id, orden=2,
            nombre='trazo', label='Foto del trazo EKG', tipo_campo='foto'))
        db.session.add(BitacoraColumna(bitacora_id=b15.id, orden=3,
            nombre='observaciones', label='Observaciones', tipo_campo='text'))

    db.session.commit()


def _seed_areas_mantenimiento():
    """Inserta las áreas de mantenimiento predefinidas y planes de bitácora si no existen."""
    from app.models.mantenimiento import (
        AreaMantenimiento, PlanMantenimiento,
        BitacoraTemperatura, BitacoraPlagas, BitacoraCalibración,
    )
    areas_data = [
        ('Planta Eléctrica',          'Generador, tableros, instalación eléctrica general'),
        ('Sistema de Agua / Cloración', 'Sistemas #1, #2 y #3 — tinacos, aljibes, cloración'),
        ('Farmacia',                   'Mantenimientos especiales normativos del área de farmacia'),
        ('Quirófanos (Aires)',         'Aires acondicionados y sistema de ventilación de quirófanos'),
        ('Habitaciones',              'Mantenimiento de habitaciones de hospitalización'),
        ('Consultorios',              'Mantenimiento de consultorios médicos'),
        ('Elevadores',                'Elevador 1 (operativo) y Elevador 2'),
        ('Recepción',                 'Área de recepción y acceso principal'),
        ('Rayos X',                   'Equipo e instalaciones de radiología'),
        ('Cocina',                    'Área de cocina y comedor del hospital'),
        ('Yesos',                     'Sala de procedimientos menores / yesos'),
        ('CEyE',                      'Central de Esterilización y Equipos'),
        ('Descanso Médico',           'Área de descanso y sanitarios para médicos'),
        ('General / Exterior',        'Fachada, estacionamiento, áreas comunes exteriores'),
    ]
    for nombre, desc in areas_data:
        if not AreaMantenimiento.query.filter_by(nombre=nombre).first():
            db.session.add(AreaMantenimiento(nombre=nombre, descripcion=desc))
    db.session.commit()

    # Planes de cloración — vinculados al área Sistema de Agua / Cloración
    area_agua = AreaMantenimiento.query.filter_by(nombre='Sistema de Agua / Cloración').first()
    if area_agua:
        planes_cloracion = [
            ('Cloración — Suministro de cloro (pastillas)',
             'Registro semanal MNT-PR-001-01: pastillas en aljibes y tinacos de los 3 sistemas.',
             'semanal'),
            ('Cloración — Registro de cloro residual libre',
             'Registro semanal MNT-PR-001-02: lecturas de cloro residual libre por sistema y área.',
             'semanal'),
        ]
        from datetime import date as _date, timedelta as _td
        # fecha_base = lunes de la semana actual, para que next_due sea este lunes + 7 días
        hoy = _date.today()
        lunes_actual = hoy - _td(days=hoy.weekday())  # inicio de semana actual
        for nombre, desc, periodo in planes_cloracion:
            existente = PlanMantenimiento.query.filter_by(nombre=nombre).first()
            if not existente:
                db.session.add(PlanMantenimiento(
                    area_id=area_agua.id,
                    nombre=nombre,
                    descripcion=desc,
                    periodicidad=periodo,
                    fecha_base=lunes_actual,
                    instrucciones='El registro se realiza a través de la Bitácora de Cloración.',
                    requiere_aprobacion=True,
                    activo=True,
                    tipo='bitacora',
                    bitacora_tipo='cloracion',
                    programa='agua_cloracion',
                ))
            else:
                if existente.fecha_base is None:
                    existente.fecha_base = lunes_actual
                if existente.tipo != 'bitacora':
                    existente.tipo = 'bitacora'
                if existente.bitacora_tipo != 'cloracion':
                    existente.bitacora_tipo = 'cloracion'
                if existente.programa != 'agua_cloracion':
                    existente.programa = 'agua_cloracion'
        db.session.commit()

    # Planes de bitácoras adicionales — temperatura, plagas, calibración
    area_general = AreaMantenimiento.query.filter_by(nombre='General / Exterior').first()
    area_farmacia = AreaMantenimiento.query.filter_by(nombre='Farmacia').first()
    planes_bitacoras = [
        {
            'nombre': 'Temperatura — Cadena de frío',
            'desc': 'Registro mensual de temperaturas de refrigeradores y congeladores (upload Excel termómetro digital).',
            'periodo': 'mensual',
            'bitacora_tipo': 'temperatura',
            'programa': 'farmacia',
            'area': area_farmacia,
        },
        {
            'nombre': 'Control de plagas — Fumigación externa',
            'desc': 'Visita de empresa certificada para fumigación (3 veces al año).',
            'periodo': 'trimestral',
            'bitacora_tipo': 'plagas',
            'programa': 'general',
            'area': area_general,
        },
        {
            'nombre': 'Calibración de equipos',
            'desc': 'Calibración semestral de equipos de farmacia por empresa externa con certificado.',
            'periodo': 'semestral',
            'bitacora_tipo': 'calibracion',
            'programa': 'farmacia',
            'area': area_farmacia,
        },
    ]
    for p in planes_bitacoras:
        existente = PlanMantenimiento.query.filter_by(nombre=p['nombre']).first()
        if not existente:
            db.session.add(PlanMantenimiento(
                area_id=p['area'].id if p['area'] else None,
                nombre=p['nombre'],
                descripcion=p['desc'],
                periodicidad=p['periodo'],
                activo=True,
                tipo='bitacora',
                bitacora_tipo=p['bitacora_tipo'],
                programa=p['programa'],
            ))
        else:
            if existente.tipo != 'bitacora':
                existente.tipo = 'bitacora'
            if existente.bitacora_tipo != p['bitacora_tipo']:
                existente.bitacora_tipo = p['bitacora_tipo']
            if existente.programa != p['programa']:
                existente.programa = p['programa']
    db.session.commit()


def _seed_catalogos_cie():
    """Carga CIE-9 y CIE-10 si las tablas están vacías."""
    from app.models.catalogo import CatalogoCIE9, CatalogoCIE10

    # ── CIE-9: Procedimientos quirúrgicos comunes ─────────────────────────────
    CIE9 = [
        # Vesícula y vías biliares
        ('51.23', 'Colecistectomía laparoscópica'),
        ('51.22', 'Colecistectomía abierta'),
        ('51.51', 'Exploración de colédoco'),
        ('51.59', 'Coledocolitotomía'),
        ('51.13', 'Colangiografía intraoperatoria'),
        # Apéndice
        ('47.01', 'Apendicectomía laparoscópica'),
        ('47.09', 'Apendicectomía abierta'),
        # Hernias
        ('53.00', 'Reparación de hernia inguinal unilateral'),
        ('53.01', 'Reparación de hernia inguinal bilateral'),
        ('53.05', 'Reparación laparoscópica de hernia inguinal'),
        ('53.41', 'Reparación de hernia umbilical'),
        ('53.51', 'Reparación de hernia epigástrica'),
        ('53.69', 'Reparación de hernia ventral o incisional'),
        ('53.62', 'Reparación laparoscópica de hernia incisional'),
        # Estómago
        ('43.89', 'Gastrectomía parcial'),
        ('43.91', 'Gastrectomía total'),
        ('44.38', 'Funduplicatura de Nissen laparoscópica'),
        ('44.67', 'Gastrectomía en manga laparoscópica'),
        ('44.31', 'Gastrorrafia'),
        # Intestino delgado y colon
        ('45.62', 'Resección de intestino delgado'),
        ('45.73', 'Hemicolectomía derecha'),
        ('45.75', 'Hemicolectomía izquierda'),
        ('45.76', 'Sigmoidectomía'),
        ('45.79', 'Colectomía total'),
        ('48.50', 'Resección abdominoperineal de recto'),
        ('48.69', 'Resección anterior de recto'),
        ('46.10', 'Colostomía'),
        ('46.20', 'Ileostomía'),
        ('46.52', 'Cierre de colostomía'),
        # Recto y ano
        ('49.46', 'Hemorroidectomía'),
        ('49.11', 'Fisurectomía anal'),
        ('49.01', 'Drenaje de absceso anorrectal'),
        ('49.12', 'Fistulotomía anal'),
        # Hígado y páncreas
        ('50.22', 'Resección hepática parcial'),
        ('52.51', 'Pancreatectomía distal'),
        ('52.7',  'Pancreaticoduodenectomía (Whipple)'),
        ('52.22', 'Pancreatitis — drenaje de pseudoquiste'),
        # Tiroides y paratiroides
        ('06.39', 'Tiroidectomía total'),
        ('06.2',  'Hemitiroidectomía'),
        ('06.81', 'Paratiroidectomía'),
        # Mama
        ('85.41', 'Mastectomía radical modificada'),
        ('85.21', 'Biopsia de mama'),
        ('85.32', 'Cuadrantectomía'),
        ('85.45', 'Mastectomía simple'),
        ('85.54', 'Reconstrucción mamaria con implante'),
        # Ginecología
        ('68.41', 'Histerectomía laparoscópica total'),
        ('68.49', 'Histerectomía laparoscópica subtotal'),
        ('68.59', 'Histerectomía abdominal'),
        ('68.71', 'Histerectomía vaginal'),
        ('65.61', 'Salpingooforectomía laparoscópica'),
        ('65.25', 'Ooforectomía'),
        ('65.29', 'Quistectomía ovárica laparoscópica'),
        ('66.29', 'Salpingectomía bilateral'),
        ('66.32', 'Ligadura tubaria laparoscópica'),
        ('70.77', 'Colpoplastia anterior y posterior'),
        ('71.09', 'Vulvectomía'),
        # Obstetricia
        ('74.1',  'Cesárea clásica'),
        ('74.0',  'Cesárea transperitoneal baja'),
        ('72.7',  'Fórceps'),
        ('69.02', 'Legrado uterino'),
        # Urología
        ('55.51', 'Nefrectomía laparoscópica'),
        ('55.54', 'Nefrectomía abierta'),
        ('56.74', 'Ureterolitotomía'),
        ('57.6',  'Cistectomía parcial'),
        ('60.29', 'Prostatectomía transuretral'),
        ('60.5',  'Prostatectomía radical'),
        ('63.1',  'Varicocelectomía'),
        ('61.2',  'Hidrocelectomía'),
        ('62.3',  'Orquiectomía'),
        # Cirugía vascular
        ('38.69', 'Safenectomía'),
        ('39.29', 'Bypass aortoilíaco'),
        ('38.89', 'Resección de aneurisma aórtico'),
        # Cirugía torácica
        ('32.41', 'Lobectomía pulmonar'),
        ('34.02', 'Toracotomía'),
        ('34.21', 'Toracoscopía diagnóstica'),
        # Pared abdominal y otros
        ('54.11', 'Laparoscopía exploradora'),
        ('54.19', 'Laparotomía exploradora'),
        ('54.3',  'Drenaje de absceso abdominal'),
        ('86.22', 'Desbridamiento de herida'),
        ('86.60', 'Injerto de piel'),
        # Ortopedia frecuente
        ('81.54', 'Artroplastia total de rodilla'),
        ('81.51', 'Artroplastia total de cadera'),
        ('79.36', 'Osteosíntesis de fémur'),
        ('79.32', 'Osteosíntesis de radio y cúbito'),
        ('80.26', 'Artroscopía de rodilla'),
        ('80.6',  'Meniscectomía artroscópica'),
        ('83.65', 'Reparación de tendón de Aquiles'),
        # Neurocirugía
        ('01.25', 'Craneotomía'),
        ('03.09', 'Laminectomía lumbar'),
        ('02.02', 'Derivación ventrículo-peritoneal'),
        ('01.51', 'Evacuación de hematoma epidural'),
        ('01.59', 'Evacuación de hematoma subdural'),
        ('03.4',  'Excisión de quiste sinovial raquídeo'),
        ('80.51', 'Discectomía lumbar'),
        # ORL — otorrinolaringología
        ('28.0',  'Amigdalectomía'),
        ('28.2',  'Adenoidectomía'),
        ('28.3',  'Amigdalectomía y adenoidectomía'),
        ('21.5',  'Septoplastia'),
        ('21.86', 'Rinoplastia'),
        ('21.31', 'Polipectomía nasal'),
        ('20.01', 'Miringotomía con colocación de tubos'),
        ('22.63', 'Cirugía endoscópica funcional de senos paranasales (FESS)'),
        ('22.2',  'Antrostomía maxilar endoscópica'),
        ('20.42', 'Mastoidectomía simple'),
        ('30.09', 'Laringoscopía directa con biopsia'),
        # Oftalmología
        ('13.71', 'Facoemulsificación con implante de lente intraocular'),
        ('13.19', 'Extracción extracapsular de catarata'),
        ('14.74', 'Reparación de desprendimiento de retina'),
        ('14.73', 'Vitrectomía'),
        ('12.64', 'Trabeculectomía'),
        ('08.44', 'Blefaroplastia'),
        ('08.36', 'Corrección quirúrgica de ptosis palpebral'),
        # Cirugía plástica y reconstructiva
        ('86.83', 'Abdominoplastia'),
        ('86.91', 'Liposucción'),
        ('85.6',  'Mastopexia'),
        ('85.85', 'Reconstrucción mamaria con colgajo TRAM'),
        ('86.61', 'Injerto de piel de espesor total'),
        ('86.71', 'Colgajo pediculado'),
        ('86.09', 'Escisión de quiste sebáceo / lipoma'),
        # Más ginecología
        ('65.01', 'Drenaje de quiste ovárico'),
        ('65.62', 'Salpingooforectomía unilateral laparoscópica'),
        ('66.22', 'Salpingostomía laparoscópica — embarazo ectópico'),
        ('70.50', 'Cistocelectomía anterior'),
        ('70.52', 'Rectocelectomía posterior'),
        ('59.79', 'Sling suburetral — incontinencia urinaria femenina'),
        ('68.16', 'Histeroscopía quirúrgica'),
        ('69.52', 'Fertilización in vitro — transferencia embrionaria'),
        ('75.69', 'Miomectomía'),
        # Más urología
        ('57.33', 'Cistoscopía diagnóstica'),
        ('55.87', 'Nefrolitotomía percutánea'),
        ('56.0',  'Ureterolitotomía abierta'),
        ('60.21', 'Resección transuretral de próstata (TURP)'),
        ('64.5',  'Circuncisión'),
        ('62.5',  'Biopsia de testículo'),
        ('61.49', 'Hidrocele — reparación'),
        ('63.71', 'Varicocelectomía'),
        # Más ortopedia y traumatología
        ('80.06', 'Artroscopía de hombro'),
        ('83.63', 'Reparación del manguito rotador'),
        ('81.07', 'Artrodesis de columna lumbar'),
        ('81.08', 'Artrodesis de columna cervical'),
        ('81.45', 'Artrodesis de tobillo'),
        ('77.51', 'Corrección de hallux valgus'),
        ('79.31', 'Osteosíntesis de cadera — clavo cefalomedular'),
        ('79.39', 'Osteosíntesis de tobillo'),
        ('79.11', 'Osteosíntesis de húmero proximal'),
        ('79.21', 'Osteosíntesis de radio distal'),
        ('84.14', 'Amputación de miembro inferior'),
        ('84.01', 'Amputación de miembro superior'),
        # Cirugía vascular adicional
        ('39.25', 'Endarterectomía carotídea'),
        ('38.48', 'Resección de arteria ilíaca con prótesis'),
        # Cirugía bariátrica
        ('44.39', 'Bypass gástrico laparoscópico'),
        ('44.68', 'Banda gástrica ajustable laparoscópica'),
        # Bazo y suprarrenal
        ('41.5',  'Esplenectomía'),
        ('41.43', 'Esplenectomía laparoscópica'),
        ('07.29', 'Adrenalectomía laparoscópica'),
        # Cardiotorácica adicional
        ('36.11', 'Bypass coronario con vena safena'),
        ('36.19', 'Bypass coronario arterial (mamaria interna)'),
        ('35.21', 'Reemplazo valvular mitral'),
        ('35.22', 'Reemplazo valvular aórtico'),
        ('34.09', 'Videotoracoscopía (VATS)'),
        ('32.29', 'Resección en cuña pulmonar'),
        ('32.5',  'Neumonectomía'),
        # Digestivo adicional
        ('43.6',  'Gastrectomía total'),
        ('44.13', 'Gastroduodenoscopía diagnóstica'),
        ('44.43', 'Gastrostomía'),
        ('46.39', 'Anastomosis intestinal'),
        ('54.51', 'Adherenciolisis laparoscópica'),
        ('48.35', 'Resección local de pólipo rectal'),
        ('45.43', 'Colonoscopía diagnóstica'),
        # Cabeza y cuello adicional
        ('06.39', 'Tiroidectomía parcial'),
        ('06.4',  'Tiroidectomía total con disección ganglionar'),
        ('07.3',  'Adrenalectomía'),
        ('40.3',  'Disección ganglionar cervical'),
        # Pequeñas cirugías frecuentes
        ('86.04', 'Punción de absceso / seroma'),
        ('86.28', 'Excisión de lesión cutánea'),
        ('54.4',  'Excisión de masa abdominal'),
        ('49.39', 'Drenaje fistuloso perianal'),
    ]

    # ── CIE-10: Diagnósticos frecuentes en cirugía ────────────────────────────
    CIE10 = [
        # Vesícula y vías biliares
        ('K80.0',  'Colelitiasis con colecistitis aguda'),
        ('K80.1',  'Colelitiasis con otras colecistitis'),
        ('K80.2',  'Colelitiasis sin colecistitis'),
        ('K80.4',  'Cálculos biliares con colangitis'),
        ('K81.0',  'Colecistitis aguda'),
        ('K81.1',  'Colecistitis crónica'),
        ('K83.1',  'Obstrucción del conducto biliar'),
        # Apéndice
        ('K35.8',  'Apendicitis aguda sin peritonitis'),
        ('K35.2',  'Apendicitis aguda con peritonitis generalizada'),
        ('K36',    'Apendicitis crónica'),
        # Hernias
        ('K40.0',  'Hernia inguinal bilateral con obstrucción'),
        ('K40.3',  'Hernia inguinal unilateral con obstrucción'),
        ('K40.9',  'Hernia inguinal sin obstrucción'),
        ('K41.9',  'Hernia femoral sin obstrucción'),
        ('K42.9',  'Hernia umbilical sin obstrucción'),
        ('K43.9',  'Hernia ventral sin obstrucción'),
        ('K43.6',  'Hernia epigástrica sin obstrucción'),
        # Estómago y esófago
        ('K25.0',  'Úlcera gástrica aguda con hemorragia'),
        ('K26.9',  'Úlcera duodenal sin hemorragia ni perforación'),
        ('K21.0',  'Reflujo gastroesofágico con esofagitis'),
        ('K31.8',  'Estenosis pilórica del adulto'),
        ('K22.1',  'Úlcera de esófago'),
        # Intestino delgado y colon
        ('K56.6',  'Obstrucción intestinal'),
        ('K56.0',  'Íleo paralítico'),
        ('K57.3',  'Enfermedad diverticular de colon sin perforación'),
        ('K57.2',  'Enfermedad diverticular de colon con perforación'),
        ('K63.1',  'Perforación de intestino'),
        ('K92.1',  'Melena'),
        # Colon y recto
        ('C18.9',  'Tumor maligno del colon'),
        ('C19',    'Tumor maligno de la unión rectosigmoidea'),
        ('C20',    'Tumor maligno del recto'),
        ('K62.1',  'Pólipo rectal'),
        # Recto y ano
        ('K64.9',  'Hemorroides sin complicación'),
        ('K60.0',  'Fisura anal aguda'),
        ('K61.0',  'Absceso anal'),
        ('K60.3',  'Fístula anal'),
        # Hígado y páncreas
        ('K74.6',  'Cirrosis hepática'),
        ('K76.0',  'Hígado graso'),
        ('K85.9',  'Pancreatitis aguda'),
        ('K86.1',  'Pancreatitis crónica'),
        ('K86.2',  'Quiste del páncreas'),
        # Tiroides
        ('E04.1',  'Bocio uninodular no tóxico'),
        ('E04.2',  'Bocio multinodular no tóxico'),
        ('E05.0',  'Tirotoxicosis con bocio difuso'),
        ('C73',    'Tumor maligno de tiroides'),
        # Mama
        ('C50.9',  'Tumor maligno de mama'),
        ('D24',    'Tumor benigno de mama'),
        ('N60.0',  'Quiste solitario de mama'),
        ('N64.5',  'Mastalgia'),
        # Ginecología
        ('N80.0',  'Endometriosis del útero'),
        ('N83.2',  'Quiste ovárico'),
        ('D27',    'Tumor benigno de ovario'),
        ('C56',    'Tumor maligno de ovario'),
        ('D25.9',  'Leiomioma uterino'),
        ('N97.9',  'Infertilidad femenina'),
        ('N85.0',  'Hiperplasia endometrial'),
        ('C54.1',  'Tumor maligno del endometrio'),
        # Obstetricia
        ('O82',    'Parto por cesárea'),
        ('O34.2',  'Atención materna por cicatriz uterina previa'),
        ('O63.9',  'Parto prolongado'),
        ('O20.0',  'Amenaza de aborto'),
        # Urología
        ('N20.0',  'Cálculo del riñón'),
        ('N20.1',  'Cálculo del uréter'),
        ('N21.0',  'Cálculo en vejiga urinaria'),
        ('N40',    'Hiperplasia de próstata'),
        ('C61',    'Tumor maligno de próstata'),
        ('C64',    'Tumor maligno del riñón'),
        ('N39.0',  'Infección de vías urinarias'),
        # Cirugía vascular
        ('I83.9',  'Várices de extremidades inferiores'),
        ('I74.9',  'Embolia y trombosis arterial'),
        ('I71.4',  'Aneurisma de aorta abdominal'),
        ('I73.9',  'Enfermedad vascular periférica'),
        # Ortopedia frecuente
        ('M17.1',  'Gonartrosis primaria'),
        ('M16.1',  'Coxartrosis primaria'),
        ('S82.2',  'Fractura de tibia'),
        ('S72.0',  'Fractura de cuello de fémur'),
        ('S52.5',  'Fractura de radio distal'),
        ('M23.2',  'Lesión de menisco'),
        ('M75.1',  'Síndrome del manguito rotador'),
        # Neurocirugía / columna
        ('M54.5',  'Lumbago'),
        ('M51.1',  'Hernia de disco lumbar con radiculopatía'),
        ('G35',    'Esclerosis múltiple'),
        ('I67.9',  'Enfermedad cerebrovascular'),
        # Pared abdominal / otros
        ('L02.9',  'Absceso cutáneo'),
        ('T14.1',  'Herida de región no especificada'),
        ('K65.0',  'Peritonitis aguda'),
    ]

    existentes9 = {r[0] for r in db.session.query(CatalogoCIE9.codigo).all()}
    nuevos9 = [CatalogoCIE9(codigo=c, descripcion=d) for c, d in CIE9 if c not in existentes9]
    if nuevos9:
        db.session.bulk_save_objects(nuevos9)
        db.session.commit()

    existentes10 = {r[0] for r in db.session.query(CatalogoCIE10.codigo).all()}
    nuevos10 = [CatalogoCIE10(codigo=c, descripcion=d) for c, d in CIE10 if c not in existentes10]
    if nuevos10:
        db.session.bulk_save_objects(nuevos10)
        db.session.commit()


def _seed_consultorios():
    """Inserta los 3 consultorios fijos si no existen. Idempotente."""
    from app.models.agenda import Consultorio
    defaults = [
        dict(id='c1111111-1111-1111-1111-111111111111',
             nombre='Profesional demo', color='#3B82F6', orden=1),
        dict(id='c2222222-2222-2222-2222-222222222222',
             nombre='Consultorio Gine', color='#EAB308', orden=2),
        dict(id='c3333333-3333-3333-3333-333333333333',
             nombre='Consultorio 3',    color='#8B5CF6', orden=3),
    ]
    changed = False
    for d in defaults:
        if not db.session.get(Consultorio, d['id']):
            db.session.add(Consultorio(**d))
            changed = True
    if changed:
        db.session.commit()


def _seed_medicamentos_controlados():
    """
    Siembra el módulo de medicamentos controlados desde seeds limpios (sin PII
    ni secretos), de forma idempotente:

      - app/seed_data/medicamentos_catalogo.json → MedicamentoControlado
        (upsert por nombre). Es el catálogo del dropdown.
      - app/seed_data/folios_control.json → FolioControl. Espejo one-time del
        documento maestro de control de uso. Solo INSERTA folios faltantes;
        NUNCA sobre-escribe filas existentes (preserva los 'USADA' que el
        propio sistema marca al emitir recetas).

    Además purga filas basura de RecetaControlada que se importaron de la hoja
    DB_Recetas_Especiales (marcadores 'USADO' y la prueba de QA): nunca son
    recetas reales (fecha real = DD/MM/YYYY, nombre = persona), así que es
    seguro ejecutarlo en cada arranque.

    Si los JSON no existen, no hace nada (instalación nueva sin datos previos).
    """
    import json
    from app.models.medicamento_controlado import (
        MedicamentoControlado, RecetaControlada, FolioControl,
    )

    seed_dir = os.path.join(os.path.dirname(__file__), 'seed_data')
    changed = False

    # ── Catálogo de medicamentos (upsert) ──────────────────────────────────
    cat_path = os.path.join(seed_dir, 'medicamentos_catalogo.json')
    if os.path.exists(cat_path):
        try:
            with open(cat_path, encoding='utf-8') as f:
                catalogo = json.load(f)
        except Exception:
            catalogo = []
        for m in catalogo:
            nombre = (m.get('Medicamento') or '').strip()
            if not nombre:
                continue
            med = MedicamentoControlado.query.filter(
                db.func.lower(MedicamentoControlado.nombre) == nombre.lower()
            ).first()
            campos = dict(
                cantidad=str(m.get('Cantidad', '') or ''),
                presentacion=str(m.get('Presentacion', '') or ''),
                dosificacion=str(m.get('Dosificacion', '') or ''),
                no_dias_prescripcion=str(m.get('No_dias_prescripcion', '') or ''),
                via_administracion=str(m.get('Via_administracion', '') or ''),
                grupo_cofepris=str(m.get('Grupo_COFEPRIS', '') or ''),
            )
            if med is None:
                db.session.add(MedicamentoControlado(nombre=nombre, **campos))
                changed = True
            else:
                for k, v in campos.items():
                    if getattr(med, k) != v:
                        setattr(med, k, v)
                        changed = True

    # ── FolioControl (insert-missing; nunca sobre-escribe) ─────────────────
    fol_path = os.path.join(seed_dir, 'folios_control.json')
    if os.path.exists(fol_path):
        try:
            with open(fol_path, encoding='utf-8') as f:
                folios = json.load(f)
        except Exception:
            folios = []
        existentes = {fc.folio for fc in FolioControl.query
                      .with_entities(FolioControl.folio).all()}
        for r in folios:
            try:
                folio = int(r.get('folio'))
            except (TypeError, ValueError):
                continue
            if folio in existentes:
                continue
            db.session.add(FolioControl(
                folio=folio,
                recetario=str(r.get('recetario') or
                              ('1-200' if folio <= 200 else '201-400')),
                folio_interno=str(r.get('folio_interno') or 'N/A'),
                registro=str(r.get('registro') or ''),
                confirmacion=str(r.get('confirmacion') or ''),
                estado='USADA' if str(r.get('estado', '')).upper() == 'USADA'
                       else 'LIBRE',
            ))
            existentes.add(folio)
            changed = True

    # ── Purga de RecetaControlada basura (import viejo + prueba QA) ─────────
    # Solo marcadores explícitos del import viejo y la prueba de QA. NO se usa
    # cadena vacía '' como criterio: es un registro legal de estupefacientes y
    # nunca debe borrarse una receta real por tener un campo vacío.
    basura = (RecetaControlada.query
              .filter(db.or_(
                  RecetaControlada.fecha.in_(('USADO', 'USADA')),
                  RecetaControlada.nombre_paciente.in_(
                      ('USADO', 'USADA', 'Paciente Prueba QA')),
              )).all())
    for rc in basura:
        db.session.delete(rc)
        changed = True

    # ── Invariante: todo folio con receta real DEBE estar USADA ────────────
    # Garantiza consistencia aunque el .xlsx maestro esté desactualizado
    # (caso real folios 94–99: recetas emitidas pero el maestro los tenía LIBRE).
    # Nunca se puede tener una receta sin su folio marcado como usado.
    for rc in RecetaControlada.query.all():
        fc = db.session.get(FolioControl, rc.folio)
        if fc is None:
            db.session.add(FolioControl(
                folio=rc.folio,
                recetario='1-200' if rc.folio <= 200 else '201-400',
                folio_interno='N/A',
                registro='Registro Interno',
                confirmacion=f'Registrada {rc.fecha}' if rc.fecha else '',
                estado='USADA',
            ))
            changed = True
        elif (fc.estado or '').upper() != 'USADA':
            fc.estado = 'USADA'
            if not fc.registro:
                fc.registro = 'Registro Interno'
            if not fc.confirmacion and rc.fecha:
                fc.confirmacion = f'Registrada {rc.fecha}'
            changed = True

    if changed:
        db.session.commit()
