import os
from dotenv import load_dotenv
from app.modules import parse_enabled_modules

load_dotenv()

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _env_bool(name, default='0'):
    return os.environ.get(name, default).strip().lower() in {'1', 'true', 'yes', 'on'}


class Config:
    HMS_ORG_NAME = os.environ.get('HMS_ORG_NAME', 'Sistema Hospitalario MX')
    HMS_ORG_LEGAL_NAME = os.environ.get('HMS_ORG_LEGAL_NAME', HMS_ORG_NAME)
    HMS_ORG_ADDRESS = os.environ.get('HMS_ORG_ADDRESS', '')
    HMS_ORG_PHONE = os.environ.get('HMS_ORG_PHONE', '')
    HMS_ORG_WEBSITE = os.environ.get('HMS_ORG_WEBSITE', '')
    HMS_LOGO_URL = os.environ.get('HMS_LOGO_URL', '')
    HMS_ICON_URL = os.environ.get('HMS_ICON_URL', '')
    HMS_COUNTRY = os.environ.get('HMS_COUNTRY', 'MX')
    HMS_TIMEZONE = os.environ.get('HMS_TIMEZONE', 'America/Mexico_City')
    HMS_PUBLIC_BASE_URL = os.environ.get('PUBLIC_BASE_URL', '')
    HMS_USER_EMAIL_DOMAIN = os.environ.get('HMS_USER_EMAIL_DOMAIN', 'example.local')
    HMS_PROFILE = os.environ.get('HMS_PROFILE', 'clinic-core')
    HMS_ENABLED_MODULES = parse_enabled_modules(
        os.environ.get('HMS_ENABLED_MODULES'),
        HMS_PROFILE,
    )
    HMS_AUTO_INIT = _env_bool('HMS_AUTO_INIT', '1')
    HMS_SEED_PRIVATE_USERS = _env_bool('HMS_SEED_PRIVATE_USERS', '0')
    HMS_ENABLE_DEMO_WARNING = _env_bool('HMS_ENABLE_DEMO_WARNING', '0')
    SECRET_KEY = os.environ.get('SECRET_KEY')
    if not SECRET_KEY:
        raise RuntimeError(
            'SECRET_KEY no está definida. Crea o verifica el archivo .env antes de arrancar.'
        )
    JWT_SECRET_KEY = os.environ.get('JWT_SECRET_KEY', SECRET_KEY)
    JWT_ACCESS_TOKEN_EXPIRES = 3600   # 1 hora
    SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL', 'sqlite:///hms_mx.db')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = None          # sin expiración de token CSRF (sesión controla el ciclo de vida)
    # Sesión expira después de 8 horas (un turno completo)
    PERMANENT_SESSION_LIFETIME = 28800
    # Cookies de sesión
    SESSION_COOKIE_HTTPONLY = True      # JS no puede leer la cookie de sesión
    SESSION_COOKIE_SAMESITE = 'Lax'    # Protección CSRF adicional para navegadores modernos
    # Uploads
    UPLOAD_FOLDER = os.environ.get('UPLOAD_FOLDER', os.path.join(_BASE_DIR, 'instance', 'uploads'))
    LOG_DIR = os.environ.get('LOG_DIR', os.path.join(_BASE_DIR, 'instance', 'logs'))
    HMS_CORS_ORIGINS = tuple(
        origin.strip() for origin in os.environ.get('HMS_CORS_ORIGINS', '').split(',')
        if origin.strip()
    )
    MAX_CONTENT_LENGTH = 25 * 1024 * 1024  # 25 MB
    ALLOWED_UPLOAD_EXTENSIONS = {'jpg', 'jpeg', 'png', 'webp', 'heic', 'heif', 'pdf'}
    FAL_KEY = os.environ.get('FAL_KEY', '')
    # Medicamentos controlados — PDFs recetario (binarios grandes, fuera de git)
    # y PDFs generados. Viven bajo instance/ (gitignored).
    RECETARIOS_DIR = os.environ.get(
        'RECETARIOS_DIR', os.path.join(_BASE_DIR, 'instance', 'recetarios'))
    OUTPUT_PDFS_DIR = os.environ.get(
        'OUTPUT_PDFS_DIR', os.path.join(_BASE_DIR, 'instance', 'output_pdfs'))
    # Expediente documental de médicos — PDFs/imágenes de cédulas, INE, CONACEM,
    # etc. (gitignored). Subdirectorio por médico: <DIR>/<medico_id>/<tipo>_<ts>.<ext>
    MEDICOS_UPLOAD_DIR = os.environ.get(
        'MEDICOS_UPLOAD_DIR', os.path.join(_BASE_DIR, 'instance', 'uploads', 'medicos'))
    MEDICOS_DOC_MAX_BYTES = 25 * 1024 * 1024  # 25 MB — expedientes médicos consolidados pesan más que 10 MB
    # Instructivo COFEPRIS — credenciales del portal y de los recetarios privados.
    # SECRETOS: solo en .env (local y servidor), NUNCA en git/DB/seed.
    COFEPRIS_PORTAL_URL = os.environ.get(
        'COFEPRIS_PORTAL_URL',
        'https://tramiteselectronicos02.cofepris.gob.mx/FrontEndPortalFarmacias/')
    COFEPRIS_PORTAL_USER = os.environ.get('COFEPRIS_PORTAL_USER', '')
    COFEPRIS_PORTAL_PASS = os.environ.get('COFEPRIS_PORTAL_PASS', '')
    COFEPRIS_RECETARIO_1_URL = os.environ.get('COFEPRIS_RECETARIO_1_URL', '')
    COFEPRIS_RECETARIO_2_URL = os.environ.get('COFEPRIS_RECETARIO_2_URL', '')
    COFEPRIS_RECETARIO_PWD = os.environ.get('COFEPRIS_RECETARIO_PWD', '')

class DevelopmentConfig(Config):
    DEBUG = True
    SESSION_COOKIE_SECURE = False       # HTTP en desarrollo local

class ProductionConfig(Config):
    DEBUG = False
    # SESSION_COOKIE_SECURE = True  # Activar cuando se configure HTTPS

config = {
    'development': DevelopmentConfig,
    'production': ProductionConfig,
    # Fail-safe (M-06): sin FLASK_ENV el arranque NO debe caer en DEBUG.
    'default': ProductionConfig,
}
