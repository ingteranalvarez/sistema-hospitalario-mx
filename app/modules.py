"""Module registry for Sistema Hospitalario MX.

The public distribution is intentionally a modular monolith: modules are still
Flask blueprints inside one app, but each module declares its blueprint, models,
runtime directories and profile membership here. That gives installations a
simple way to run only the tools they need without introducing a plugin system
before the project has a stable public API.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from importlib import import_module
from typing import Iterable
import os


@dataclass(frozen=True)
class ModuleSpec:
    key: str
    label: str
    blueprint_module: str | None = None
    blueprint_attr: str | None = None
    model_modules: tuple[str, ...] = ()
    upload_dirs: tuple[str, ...] = ()
    private: bool = False
    csrf_exempt: bool = False
    depends_on: tuple[str, ...] = field(default_factory=tuple)


MODULES: tuple[ModuleSpec, ...] = (
    ModuleSpec('auth', 'Autenticación', 'app.routes.auth', 'auth_bp',
               ('app.models.user', 'app.models.audit')),
    ModuleSpec('main', 'Inicio', 'app.routes.main', 'main_bp'),
    ModuleSpec('patients', 'Pacientes', 'app.routes.patients', 'patients_bp',
               ('app.models.patient',), ('ids',)),
    ModuleSpec('users', 'Usuarios y roles', 'app.routes.users', 'users_bp',
               ('app.models.user', 'app.models.firma')),
    ModuleSpec('medicos', 'Médicos', 'app.routes.medicos', 'medicos_bp',
               ('app.models.medico',)),
    ModuleSpec('internamientos', 'Internamientos', 'app.routes.internamientos', 'internamientos_bp',
               ('app.models.internamiento',), depends_on=('patients', 'medicos', 'inventario')),
    ModuleSpec('inventario', 'Inventario', 'app.routes.inventario', 'inventario_bp',
               ('app.models.inventario',)),
    ModuleSpec('auditoria', 'Auditoría', 'app.routes.auditoria', 'auditoria_bp',
               ('app.models.audit',)),
    ModuleSpec('expediente', 'Expediente clínico', 'app.routes.expediente', 'expediente_bp',
               ('app.models.expediente', 'app.models.firma'), ('ine', 'otros_docs'),
               depends_on=('patients', 'internamientos')),
    ModuleSpec('firma', 'Firmas', 'app.routes.firma', 'firma_bp',
               ('app.models.firma',), ('firmas',)),
    ModuleSpec('catalogos', 'Catálogos clínicos', 'app.routes.catalogos', 'catalogos_bp',
               ('app.models.catalogo',)),
    ModuleSpec('professional-documents', 'Expediente documental profesional',
               'app.routes.medicos_documental', 'medicos_documental_bp',
               ('app.models.medico_documento',), ('medicos',), depends_on=('medicos', 'auditoria')),
    ModuleSpec('solicitudes', 'Solicitudes de medicamento', 'app.routes.solicitudes', 'solicitudes_bp',
               ('app.models.solicitud',), depends_on=('patients', 'internamientos')),
    ModuleSpec('bitacoras', 'Bitácoras de enfermería', 'app.routes.bitacoras', 'bitacoras_bp',
               ('app.models.bitacora',), ('bitacoras',)),
    ModuleSpec('mantenimiento', 'Mantenimiento', 'app.routes.mantenimiento', 'mantenimiento_bp',
               ('app.models.mantenimiento',), ('mantenimiento',)),
    ModuleSpec('bitacoras-control', 'Bitácoras de control', 'app.routes.bitacoras_control', 'ctrl_bp',
               ('app.models.mantenimiento',), ('temperatura',), depends_on=('mantenimiento',)),
    ModuleSpec('aprobaciones', 'Aprobaciones', 'app.routes.aprobaciones', 'aprobaciones_bp',
               depends_on=('mantenimiento',)),
    ModuleSpec('api', 'API pública', 'app.routes.api', 'api_bp', csrf_exempt=True, private=True),
    ModuleSpec('web', 'Sitio web institucional', 'app.routes.web', 'web_bp',
               ('app.models.web',), private=True),
    ModuleSpec('agenda-cirugias', 'Agenda de cirugías', 'app.routes.agenda_cirugias', 'agenda_cir_bp',
               ('app.models.agenda',), private=True),
    ModuleSpec('agenda-consultas', 'Agenda de consultas', 'app.routes.agenda_consultas', 'agenda_con_bp',
               ('app.models.agenda',), private=True),
    ModuleSpec('whatsapp', 'WhatsApp / Twilio', 'app.routes.whatsapp_bot', 'whatsapp_bot_bp',
               ('app.models.agenda',), private=True),
    ModuleSpec('controlled-medicines', 'Medicamentos controlados', 'app.routes.medicamentos_controlados',
               'medicamentos_bp', ('app.models.medicamento_controlado',), private=True),
    ModuleSpec('medicos-import', 'Importación documental con IA', 'app.routes.medicos_import',
               'medicos_import_bp', private=True, depends_on=('professional-documents',)),
    ModuleSpec('private-reception', 'Recepción privada', 'app.routes.private_reception',
               'private_reception_bp', ('app.models.private_reception',), private=True),
)

MODULES_BY_KEY = {spec.key: spec for spec in MODULES}

PROFILES: dict[str, tuple[str, ...]] = {
    'clinic-core': (
        'auth', 'main', 'patients', 'users', 'medicos', 'internamientos',
        'inventario', 'auditoria', 'expediente', 'firma', 'catalogos',
        'professional-documents',
    ),
    'demo': (
        'auth', 'main', 'patients', 'users', 'medicos', 'internamientos',
        'inventario', 'auditoria', 'expediente', 'firma', 'catalogos',
        'professional-documents',
    ),
    'ops-lite': (
        'auth', 'main', 'users', 'inventario', 'auditoria',
        'bitacoras', 'mantenimiento',
    ),
    # Compatibility profile for the private Sistema Hospitalario MX deployment.
    'private-full': tuple(spec.key for spec in MODULES),
}

ALWAYS_ON = {'auth', 'main'}


def parse_enabled_modules(raw: str | None, profile: str = 'clinic-core') -> tuple[str, ...]:
    """Resolve HMS_ENABLED_MODULES/HMS_PROFILE into a stable ordered key tuple."""
    if raw:
        keys = [part.strip() for part in raw.split(',') if part.strip()]
    else:
        keys = list(PROFILES.get(profile, PROFILES['clinic-core']))

    resolved: list[str] = []

    def add_with_deps(key: str) -> None:
        if key not in MODULES_BY_KEY:
            raise RuntimeError(f'Módulo desconocido en HMS_ENABLED_MODULES: {key}')
        for dep in MODULES_BY_KEY[key].depends_on:
            add_with_deps(dep)
        if key not in resolved:
            resolved.append(key)

    for key in tuple(ALWAYS_ON) + tuple(keys):
        add_with_deps(key)

    return tuple(resolved)


def enabled_modules_from_config(config: dict) -> tuple[str, ...]:
    return tuple(config.get('HMS_ENABLED_MODULES', ()))


def module_enabled(config: dict, key: str) -> bool:
    return key in enabled_modules_from_config(config)


def enabled_specs(config: dict) -> tuple[ModuleSpec, ...]:
    enabled = set(enabled_modules_from_config(config))
    return tuple(spec for spec in MODULES if spec.key in enabled)


def import_model_modules(config: dict) -> None:
    imported: set[str] = set()
    for spec in enabled_specs(config):
        for module_name in spec.model_modules:
            if module_name not in imported:
                import_module(module_name)
                imported.add(module_name)


def register_enabled_blueprints(app, csrf) -> None:
    for spec in enabled_specs(app.config):
        if not spec.blueprint_module:
            continue
        module = import_module(spec.blueprint_module)
        blueprint = getattr(module, spec.blueprint_attr)
        if spec.csrf_exempt:
            csrf.exempt(blueprint)
        app.register_blueprint(blueprint)


def ensure_runtime_dirs(app) -> None:
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    for spec in enabled_specs(app.config):
        for rel in spec.upload_dirs:
            os.makedirs(os.path.join(app.config['UPLOAD_FOLDER'], rel), exist_ok=True)

    if module_enabled(app.config, 'controlled-medicines'):
        os.makedirs(app.config['RECETARIOS_DIR'], exist_ok=True)
        os.makedirs(app.config['OUTPUT_PDFS_DIR'], exist_ok=True)
