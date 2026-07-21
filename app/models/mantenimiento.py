"""
Módulo Mantenimiento — Sistema Hospitalario MX
Modelos para planes, registros, fotos, aprobaciones y bitácoras de cloración.
"""
import uuid
from datetime import datetime, date, timedelta, timezone

from app import db


# ── Catálogo de áreas ─────────────────────────────────────────────────────────

class AreaMantenimiento(db.Model):
    __tablename__ = 'mant_areas'

    id          = db.Column(db.Integer, primary_key=True)
    nombre      = db.Column(db.String(100), nullable=False)
    descripcion = db.Column(db.String(300))
    activo      = db.Column(db.Boolean, default=True, nullable=False)

    planes = db.relationship('PlanMantenimiento', backref='area', lazy='dynamic')

    def __repr__(self):
        return f'<AreaMantenimiento {self.nombre}>'


# ── Planes de mantenimiento programado ───────────────────────────────────────

PERIODICIDADES = [
    ('diaria',      'Diaria'),
    ('semanal',     'Semanal'),
    ('quincenal',   'Quincenal'),
    ('mensual',     'Mensual'),
    ('trimestral',  'Trimestral'),
    ('semestral',   'Semestral'),
    ('anual',       'Anual'),
    ('bianual',     'Bianual (2 años)'),
]

PROGRAMAS_MANTENIMIENTO = [
    ('general',          'Mantenimiento General'),
    ('farmacia',         'Programa Farmacia'),
    ('agua_cloracion',   'Programa Agua / Cloración'),
    ('equipos_medicos',  'Programa Equipos Médicos'),
]

_DELTA_MAP = {
    'diaria':     timedelta(days=1),
    'semanal':    timedelta(weeks=1),
    'quincenal':  timedelta(days=15),
    'mensual':    timedelta(days=30),
    'trimestral': timedelta(days=90),
    'semestral':  timedelta(days=180),
    'anual':      timedelta(days=365),
    'bianual':    timedelta(days=730),
}

DIAS_ALERTA = 3   # avisar N días antes del vencimiento (global default)


class PlanMantenimiento(db.Model):
    __tablename__ = 'mant_planes'

    id                   = db.Column(db.Integer, primary_key=True)
    area_id              = db.Column(db.Integer, db.ForeignKey('mant_areas.id'))
    nombre               = db.Column(db.String(150), nullable=False)
    descripcion          = db.Column(db.Text)
    periodicidad         = db.Column(db.String(20))   # ver PERIODICIDADES
    instrucciones        = db.Column(db.Text)
    requiere_aprobacion  = db.Column(db.Boolean, default=False, nullable=False)
    activo               = db.Column(db.Boolean, default=True, nullable=False)
    created_at           = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    # Alerta anticipada por plan (None = usar DIAS_ALERTA global)
    dias_alerta          = db.Column(db.Integer, nullable=True)
    # Fecha base histórica: última realización antes de entrar al sistema
    fecha_base           = db.Column(db.Date, nullable=True)
    # Programa al que pertenece este plan
    programa      = db.Column(db.String(30), default='general', nullable=False)
    # 'general' | 'farmacia' | 'agua_cloracion' | 'equipos_medicos'
    # Tipo de plan y subtipo de bitácora
    tipo          = db.Column(db.String(20), default='preventivo', nullable=False)
    # 'preventivo' | 'bitacora'
    bitacora_tipo = db.Column(db.String(30), nullable=True)
    # 'cloracion' | 'temperatura' | 'plagas' | 'calibracion' | null

    registros = db.relationship(
        'RegistroMantenimiento',
        foreign_keys='RegistroMantenimiento.plan_id',
        backref='plan',
        lazy='dynamic',
        order_by='RegistroMantenimiento.fecha.desc()',
    )

    @property
    def ultimo_registro(self):
        return self.registros.first()

    @property
    def next_due(self):
        delta = _DELTA_MAP.get(self.periodicidad)
        if not delta:
            return None
        ultimo = self.ultimo_registro
        if ultimo:
            base = ultimo.fecha
        elif self.fecha_base:
            base = self.fecha_base
        else:
            return None   # sin base histórica ni registros → sin fecha calculable
        return base + delta

    @property
    def estado_alerta(self):
        hoy   = date.today()
        nd    = self.next_due
        if nd is None:
            return 'sin_periodicidad'
        alerta = self.dias_alerta if self.dias_alerta is not None else DIAS_ALERTA
        if nd < hoy:
            return 'vencido'
        if (nd - hoy).days <= alerta:
            return 'proximo'
        return 'al_corriente'

    def __repr__(self):
        return f'<PlanMantenimiento {self.nombre}>'


# ── Registros de mantenimiento ────────────────────────────────────────────────

class RegistroMantenimiento(db.Model):
    __tablename__ = 'mant_registros'

    id               = db.Column(db.String(36), primary_key=True,
                                 default=lambda: str(uuid.uuid4()))
    plan_id          = db.Column(db.Integer,    db.ForeignKey('mant_planes.id'),  nullable=True)
    area_id          = db.Column(db.Integer,    db.ForeignKey('mant_areas.id'),   nullable=True)
    tipo             = db.Column(db.String(20), nullable=False)   # programado | no_programado
    equipo_ref       = db.Column(db.String(200))                  # referencia libre si no hay área
    fecha            = db.Column(db.Date,       nullable=False, default=date.today)
    realizado_por_id = db.Column(db.String(36), db.ForeignKey('users.id'))
    observaciones    = db.Column(db.Text)
    estado           = db.Column(db.String(20), default='completado')  # completado | con_observaciones
    created_at       = db.Column(db.DateTime,   default=lambda: datetime.now(timezone.utc))
    # Trazabilidad hacia bitácoras específicas
    bitacora_tipo    = db.Column(db.String(30), nullable=True)   # 'cloracion' | 'temperatura' | ...
    bitacora_id      = db.Column(db.String(36), nullable=True)   # ID del registro en la bitácora

    area_rel         = db.relationship('AreaMantenimiento', foreign_keys=[area_id])
    realizado_por    = db.relationship('User',              foreign_keys=[realizado_por_id])
    fotos            = db.relationship('FotoRegistroMant',
                                       backref='registro', lazy='dynamic',
                                       cascade='all, delete-orphan')
    aprobaciones     = db.relationship('AprobacionRegistroMant',
                                       backref='registro', lazy='dynamic',
                                       cascade='all, delete-orphan')

    @property
    def area_nombre(self):
        if self.area_rel:
            return self.area_rel.nombre
        return self.equipo_ref or '—'

    def __repr__(self):
        return f'<RegistroMantenimiento {self.id[:8]} {self.fecha}>'


class FotoRegistroMant(db.Model):
    __tablename__ = 'mant_fotos'

    id          = db.Column(db.Integer, primary_key=True)
    registro_id = db.Column(db.String(36),
                            db.ForeignKey('mant_registros.id', ondelete='CASCADE'),
                            nullable=False)
    filename    = db.Column(db.String(200), nullable=False)
    tipo        = db.Column(db.String(10), default='general')   # antes | despues | general
    uploaded_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))


class AprobacionRegistroMant(db.Model):
    __tablename__ = 'mant_aprobaciones'

    id           = db.Column(db.Integer, primary_key=True)
    registro_id  = db.Column(db.String(36),
                             db.ForeignKey('mant_registros.id', ondelete='CASCADE'),
                             nullable=False)
    aprobador_id = db.Column(db.String(36), db.ForeignKey('users.id'))
    rol          = db.Column(db.String(60))   # 'jefe_mantenimiento' | 'responsable_sanitario'
    fecha        = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    aprobador = db.relationship('User', foreign_keys=[aprobador_id])


# ── Bitácora de Cloración ─────────────────────────────────────────────────────
#
# Procedimiento: MNT-PR-001-00-Rev.03
# Formulario suministro:  MNT-PR-001-01-Rev.02
# Formulario cloro libre: MNT-PR-001-02-Rev.01
#
# Sistemas de agua:
#   Sistema 1 → Algibe 1, Tinaco 1        | áreas: Baño, Consultorio, Habitación
#   Sistema 2 → Algibe 2, Tinaco 2, Tinaco 3 | áreas: Baño, Yesos, Recuperación, Habitación
#   Sistema 3 → Tinaco 4, Tinaco 5        | áreas: Baño, Cocina, Consultorio
#
# Rangos cloro residual libre: 0-0.2 | 0.21-1.5 | 1.51+

SISTEMAS_AGUA = {
    1: {
        'nombre': 'Sistema #1',
        'areas': ['Baño', 'Consultorio', 'Habitación'],
        'aljibes': ['Algibe 1'],
        'tinacos': ['Tinaco 1'],
    },
    2: {
        'nombre': 'Sistema #2',
        'areas': ['Baño', 'Yesos', 'Recuperación', 'Habitación'],
        'aljibes': ['Algibe 2'],
        'tinacos': ['Tinaco 2', 'Tinaco 3'],
    },
    3: {
        'nombre': 'Sistema #3',
        'areas': ['Baño', 'Cocina', 'Consultorio'],
        'aljibes': [],
        'tinacos': ['Tinaco 4', 'Tinaco 5'],
    },
}

RANGOS_CLORO = ['0 – 0.2', '0.21 – 1.5', '1.51 +']


class BitacoraCloracion(db.Model):
    """
    Registro semanal conjunto:
    - MNT-PR-001-01 → suministro (pastillas / litros por contenedor)
    - MNT-PR-001-02 → cloro residual libre (lecturas por área y sistema)
    Aprobación mensual doble: jefe de mantenimiento + responsable sanitario.
    """
    __tablename__ = 'mant_cloracion'

    id               = db.Column(db.Integer, primary_key=True)
    semana           = db.Column(db.Integer, nullable=False)   # isoweek 1-53
    anio             = db.Column(db.Integer, nullable=False)
    fecha_registro   = db.Column(db.Date,    nullable=False, default=date.today)
    realizado_por_id = db.Column(db.String(36), db.ForeignKey('users.id'))

    # ── MNT-PR-001-02: Lecturas de cloro residual libre ──────────────────────
    # JSON: {"s1": [{"area":"Baño","rango":"0.21 – 1.5"}, ...], "s2":[...], "s3":[...]}
    lecturas_json = db.Column(db.Text, default='{}')

    # ── MNT-PR-001-01: Suministro de cloro ───────────────────────────────────
    # Sistema 1
    s1_algibe1      = db.Column(db.Integer)  # pastillas 1"
    s1_tinaco1      = db.Column(db.Integer)  # pastillas 1"

    # Sistema 2
    s2_algibe2      = db.Column(db.Integer)  # pastillas 1"
    s2_tinaco2      = db.Column(db.Integer)
    s2_tinaco3      = db.Column(db.Integer)

    # Sistema 3 (tinacos suelen llevar ≥2 pastillas)
    s3_tinaco4      = db.Column(db.Integer)
    s3_tinaco5      = db.Column(db.Integer)

    observaciones   = db.Column(db.Text)

    # ── Aprobación mensual ────────────────────────────────────────────────────
    aprobado_jefe       = db.Column(db.Boolean, default=False)
    aprobado_rs         = db.Column(db.Boolean, default=False)
    aprobacion_jefe_id  = db.Column(db.String(36), db.ForeignKey('users.id'))
    aprobacion_rs_id    = db.Column(db.String(36), db.ForeignKey('users.id'))
    aprobacion_fecha    = db.Column(db.DateTime)

    # FK directa al plan de mantenimiento (evita lookup por nombre)
    plan_id = db.Column(db.Integer, db.ForeignKey('mant_planes.id'), nullable=True)

    realizado_por  = db.relationship('User', foreign_keys=[realizado_por_id])
    aprobador_jefe = db.relationship('User', foreign_keys=[aprobacion_jefe_id])
    aprobador_rs   = db.relationship('User', foreign_keys=[aprobacion_rs_id])
    plan           = db.relationship('PlanMantenimiento', foreign_keys=[plan_id])

    @property
    def aprobado_mensual(self):
        return self.aprobado_jefe and self.aprobado_rs

    @property
    def lecturas(self):
        import json
        try:
            return json.loads(self.lecturas_json or '{}')
        except Exception:
            return {}

    def __repr__(self):
        return f'<BitacoraCloracion semana={self.semana} año={self.anio}>'


# ── Bitácoras de control — stubs (formularios completos en sprint futuro) ──────

EQUIPOS_TEMPERATURA = [
    ('farmacia_temp_hum', 'Farmacia — Temperatura y Humedad (GSP-6G)'),
    ('refri_farmacia',    'Refrigerador Farmacia'),
    ('cocina_refri1',     'Cocina — Refrigerador 1 (RC-5)'),
    ('cocina_refri2',     'Cocina — Refrigerador 2 (RC-5)'),
    ('rpbi',              'Congelador RPBI'),
]

# Defaults por equipo para el "Análisis mensual de registro electrónico de temperatura".
# El usuario puede sobrescribir clave/referencias/firmantes en el formulario; esto solo
# pre-llena el formato oficial (ver Downloads/Ejemplo *.pdf).
AREA_TEMP_META = {
    'farmacia_temp_hum': {
        'area': 'FARMACIA', 'descripcion': 'en Farmacia',
        'clave': 'FRM-PR-006-02', 'ref_temp': '15°C - 30°C', 'ref_humedad': '>65%',
        'tiene_humedad': True, 'tercero_rol': 'Auxiliar Sanitario.',
        'modelo_default': 'GSP-6G',
    },
    'refri_farmacia': {
        'area': 'FARMACIA', 'descripcion': 'en el Refrigerador de Farmacia',
        'clave': 'FRM-PR-006-02', 'ref_temp': '2°C - 8°C', 'ref_humedad': None,
        'tiene_humedad': False, 'tercero_rol': 'Auxiliar Sanitario.',
        'modelo_default': 'RC-5',
    },
    'cocina_refri1': {
        'area': 'COCINA', 'descripcion': 'en el área de COCINA equipo 1',
        'clave': 'CNN-PR-002-01', 'ref_temp': '≤ 7°C', 'ref_humedad': None,
        'tiene_humedad': False, 'tercero_rol': 'Jefe de Cocina',
        'modelo_default': 'RC-5',
    },
    'cocina_refri2': {
        'area': 'COCINA', 'descripcion': 'en el área de COCINA equipo 2',
        'clave': 'CNN-PR-002-01', 'ref_temp': '≤ 7°C', 'ref_humedad': None,
        'tiene_humedad': False, 'tercero_rol': 'Jefe de Cocina',
        'modelo_default': 'RC-5',
    },
    'rpbi': {
        'area': 'RPBI', 'descripcion': 'en el Congelador RPBI',
        'clave': 'TBD', 'ref_temp': '≤ -15°C', 'ref_humedad': None,
        'tiene_humedad': False, 'tercero_rol': 'Auxiliar Sanitario.',
        'modelo_default': '',
    },
}
_AREA_TEMP_FALLBACK = {
    'area': '', 'descripcion': '', 'clave': 'TBD', 'ref_temp': '', 'ref_humedad': None,
    'tiene_humedad': False, 'tercero_rol': 'Auxiliar Sanitario.', 'modelo_default': '',
}


def area_temp_meta(equipo_tipo):
    return AREA_TEMP_META.get(equipo_tipo, _AREA_TEMP_FALLBACK)


class BitacoraTemperatura(db.Model):
    """Registro mensual de temperaturas de cadena de frío (Excel upload RC-5/GSP-6G)."""
    __tablename__ = 'mant_bitacora_temperatura'

    id               = db.Column(db.Integer, primary_key=True)
    plan_id          = db.Column(db.Integer, db.ForeignKey('mant_planes.id'), nullable=True)
    registro_mant_id = db.Column(db.String(36), db.ForeignKey('mant_registros.id'), nullable=True)
    # (B4) Columna legacy aún presente en la tabla como NOT NULL sin default.
    # El modelo dejó de mapearla y todo INSERT fallaba (IntegrityError) → la bitácora
    # de temperatura nunca podía guardar. Se re-mapea con la fecha de captura.
    fecha            = db.Column(db.Date, nullable=False, default=date.today)
    # Periodo
    mes              = db.Column(db.Integer, nullable=False, default=1)
    anio             = db.Column(db.Integer, nullable=False, default=2025)
    equipo_tipo      = db.Column(db.String(50))   # farmacia_temp_hum | refri_farmacia | ...
    # Info del equipo (extraída del Excel)
    modelo_equipo    = db.Column(db.String(100))
    numero_serie     = db.Column(db.String(100))
    # Estadísticas de temperatura
    temp_max         = db.Column(db.Float)
    temp_min         = db.Column(db.Float)
    temp_avg         = db.Column(db.Float)
    # Estadísticas de humedad (solo GSP-6G / farmacia)
    hum_max          = db.Column(db.Float)
    hum_min          = db.Column(db.Float)
    hum_avg          = db.Column(db.Float)
    # Archivo Excel adjunto
    archivo_excel    = db.Column(db.String(200))
    # Gráfica del mes generada desde la serie cruda (SVG inline, formato oficial)
    grafica_svg      = db.Column(db.Text)
    # Campos del formato oficial (editables; default por área en la ruta)
    clave_doc        = db.Column(db.String(50))
    ref_temp         = db.Column(db.String(100))
    ref_humedad      = db.Column(db.String(100))
    firma_realizo_nombre = db.Column(db.String(150))
    firma_rs_nombre      = db.Column(db.String(150))
    firma_tercero_nombre = db.Column(db.String(150))
    firma_tercero_rol    = db.Column(db.String(80))
    # Acciones correctivas
    accion_correctiva  = db.Column(db.Boolean, default=False)
    accion_descripcion = db.Column(db.Text)
    observaciones      = db.Column(db.Text)
    realizado_por_id   = db.Column(db.String(36), db.ForeignKey('users.id'))
    created_at         = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    # Aprobación
    aprobado_jefe      = db.Column(db.Boolean, default=False)
    aprobado_rs        = db.Column(db.Boolean, default=False)
    aprobacion_jefe_id = db.Column(db.String(36), db.ForeignKey('users.id'))
    aprobacion_rs_id   = db.Column(db.String(36), db.ForeignKey('users.id'))
    aprobacion_fecha   = db.Column(db.DateTime)

    plan           = db.relationship('PlanMantenimiento', foreign_keys=[plan_id])
    realizado_por  = db.relationship('User', foreign_keys=[realizado_por_id])
    aprobador_jefe = db.relationship('User', foreign_keys=[aprobacion_jefe_id])
    aprobador_rs   = db.relationship('User', foreign_keys=[aprobacion_rs_id])

    @property
    def aprobado_completo(self):
        return self.aprobado_jefe and self.aprobado_rs

    @property
    def equipo_label(self):
        return dict(EQUIPOS_TEMPERATURA).get(self.equipo_tipo, self.equipo_tipo or '—')

    @property
    def meta(self):
        return area_temp_meta(self.equipo_tipo)

    @property
    def tiene_humedad(self):
        return self.hum_avg is not None or self.hum_max is not None

    @property
    def area_titulo(self):
        return self.meta['area']

    @property
    def descripcion_grafica(self):
        return self.meta['descripcion']

    @property
    def doc_titulo(self):
        base = 'ANÁLISIS MENSUAL DE REGISTRO ELECTRÓNICO DE TEMPERATURA'
        return base + (' Y HUMEDAD' if self.tiene_humedad else '')

    @property
    def doc_subtitulo(self):
        base = 'ANALISIS MENSUAL DE REGISTRO ELECTRONICO DE TEMPERATURA'
        return base + (' Y HUMEDAD' if self.tiene_humedad else '')

    @property
    def nombre_mes(self):
        meses = ['', 'ENERO', 'FEBRERO', 'MARZO', 'ABRIL', 'MAYO', 'JUNIO',
                 'JULIO', 'AGOSTO', 'SEPTIEMBRE', 'OCTUBRE', 'NOVIEMBRE', 'DICIEMBRE']
        return meses[self.mes] if 1 <= (self.mes or 0) <= 12 else ''

    @property
    def fuera_de_rango(self):
        """True si las stats del mes violan la referencia del registro (ref_temp).
        Compara contra el rango propio de cada equipo, no contra un límite fijo."""
        from app.utils.temp_chart import parse_rango
        lo, hi = parse_rango(self.ref_temp or self.meta['ref_temp'])
        if self.temp_max is not None and hi is not None and self.temp_max > hi:
            return True
        if self.temp_min is not None and lo is not None and self.temp_min < lo:
            return True
        return False

    def _estado_temperatura_valor(self, valor, texto_ok='Dentro de rango'):
        if valor is None:
            return {'texto': 'Sin dato', 'clase': 'secondary'}
        from app.utils.temp_chart import parse_rango
        lo, hi = parse_rango(self.ref_temp or self.meta['ref_temp'])
        fuera = (hi is not None and valor > hi) or (lo is not None and valor < lo)
        return {
            'texto': 'Fuera de rango' if fuera else texto_ok,
            'clase': 'danger' if fuera else 'success',
        }

    @property
    def resumen_temperatura(self):
        return [
            {
                'etiqueta': 'Máxima',
                'detalle': 'Temperatura Máxima',
                'valor': self.temp_max,
                'estado': self._estado_temperatura_valor(self.temp_max),
            },
            {
                'etiqueta': 'Promedio',
                'detalle': 'Temperatura Promedio',
                'valor': self.temp_avg,
                'estado': self._estado_temperatura_valor(self.temp_avg, texto_ok='Correcto'),
            },
            {
                'etiqueta': 'Mínima',
                'detalle': 'Temperatura Mínima',
                'valor': self.temp_min,
                'estado': self._estado_temperatura_valor(self.temp_min),
            },
        ]

    def __repr__(self):
        return f'<BitacoraTemperatura {self.equipo_tipo} {self.mes}/{self.anio}>'


class BitacoraPlagas(db.Model):
    """Registro de visitas de control de plagas / fumigación."""
    __tablename__ = 'mant_bitacora_plagas'

    id               = db.Column(db.Integer, primary_key=True)
    plan_id          = db.Column(db.Integer, db.ForeignKey('mant_planes.id'), nullable=True)
    registro_mant_id = db.Column(db.String(36), db.ForeignKey('mant_registros.id'), nullable=True)
    fecha            = db.Column(db.Date, nullable=False, default=date.today)
    empresa          = db.Column(db.String(150))
    tecnico          = db.Column(db.String(150))
    tipo_servicio    = db.Column(db.String(50))   # fumigacion | desratizacion | ambos
    areas_tratadas   = db.Column(db.Text)
    productos        = db.Column(db.Text)
    certificado_num  = db.Column(db.String(100))
    observaciones    = db.Column(db.Text)
    realizado_por_id = db.Column(db.String(36), db.ForeignKey('users.id'))
    created_at       = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    # Aprobación
    aprobado_jefe      = db.Column(db.Boolean, default=False)
    aprobado_rs        = db.Column(db.Boolean, default=False)
    aprobacion_jefe_id = db.Column(db.String(36), db.ForeignKey('users.id'))
    aprobacion_rs_id   = db.Column(db.String(36), db.ForeignKey('users.id'))
    aprobacion_fecha   = db.Column(db.DateTime)

    plan           = db.relationship('PlanMantenimiento', foreign_keys=[plan_id])
    realizado_por  = db.relationship('User', foreign_keys=[realizado_por_id])
    aprobador_jefe = db.relationship('User', foreign_keys=[aprobacion_jefe_id])
    aprobador_rs   = db.relationship('User', foreign_keys=[aprobacion_rs_id])

    @property
    def aprobado_completo(self):
        return self.aprobado_jefe and self.aprobado_rs

    def __repr__(self):
        return f'<BitacoraPlagas {self.fecha}>'


AREAS_FAUNA_NOCIVA = [
    'Cocina',
    'Almacén de alimentos',
    'Comedor / Área de descanso',
    'Pasillos generales',
    'Habitaciones',
    'Urgencias',
    'Quirófano / CEYE',
    'Farmacia',
    'Baños',
    'Área de residuos / Contenedores',
    'Jardines / Exterior',
    'Bodega de suministros',
    'Recepción / Admisión',
    'Lavandería',
    'Área de Mantenimiento',
]


class BitacoraFaunaNociva(db.Model):
    """MNT-PR-003-01 — Reporte quincenal interno de control de fauna nociva."""
    __tablename__ = 'mant_bitacora_fauna_nociva'

    id                   = db.Column(db.Integer, primary_key=True)
    fecha                = db.Column(db.Date, nullable=False, default=date.today)
    quincena             = db.Column(db.Integer, nullable=False, default=1)
    areas_json           = db.Column(db.Text)
    acciones_correctivas = db.Column(db.Text)
    observaciones        = db.Column(db.Text)
    proxima_inspeccion   = db.Column(db.Date)
    inspector_id         = db.Column(db.String(36), db.ForeignKey('users.id'))
    aprobado_jefe        = db.Column(db.Boolean, default=False, nullable=False)
    aprobacion_jefe_id   = db.Column(db.String(36), db.ForeignKey('users.id'))
    aprobacion_fecha     = db.Column(db.DateTime)
    created_at           = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    inspector      = db.relationship('User', foreign_keys=[inspector_id])
    aprobador_jefe = db.relationship('User', foreign_keys=[aprobacion_jefe_id])

    # Compatibilidad: la tabla se creó con nombres de "jefe", pero esta bitácora
    # la aprueba funcionalmente el Responsable Sanitario. Usar estos aliases en
    # rutas/plantillas nuevas para que la lógica de negocio sea legible.
    aprobado_rs = db.synonym('aprobado_jefe')
    aprobacion_rs_id = db.synonym('aprobacion_jefe_id')

    fotos          = db.relationship('FotoFaunaNociva',
                                     backref='reporte', lazy='dynamic',
                                     cascade='all, delete-orphan')

    @property
    def aprobador_rs(self):
        return self.aprobador_jefe

    @property
    def aprobado_completo(self):
        return self.aprobado_rs

    @property
    def areas(self):
        import json as _j
        return _j.loads(self.areas_json) if self.areas_json else []

    @property
    def tiene_hallazgos(self):
        return any(a.get('hallazgo') for a in self.areas)

    def __repr__(self):
        return f'<FaunaNociva {self.fecha} Q{self.quincena}>'


class FotoFaunaNociva(db.Model):
    """Fotos de evidencia anexas a un reporte de fauna nociva (MNT-PR-003-01)."""
    __tablename__ = 'mant_fauna_fotos'

    id          = db.Column(db.Integer, primary_key=True)
    fauna_id    = db.Column(db.Integer,
                            db.ForeignKey('mant_bitacora_fauna_nociva.id', ondelete='CASCADE'),
                            nullable=False)
    filename    = db.Column(db.String(200), nullable=False)
    descripcion = db.Column(db.String(200))
    uploaded_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))


class BitacoraGenerica(db.Model):
    """
    Bitácora genérica de texto libre — sirve para cualquier plan de control
    que no requiera una estructura específica (fauna nociva, rondas, extintores…).
    Se activa cuando PlanMantenimiento.bitacora_tipo == 'generica'.
    """
    __tablename__ = 'mant_bitacora_generica'

    id               = db.Column(db.Integer, primary_key=True)
    plan_id          = db.Column(db.Integer, db.ForeignKey('mant_planes.id'), nullable=False)
    registro_mant_id = db.Column(db.String(36), db.ForeignKey('mant_registros.id'), nullable=True)
    fecha_inicio     = db.Column(db.Date, nullable=False)
    fecha_fin        = db.Column(db.Date, nullable=False)
    cuerpo           = db.Column(db.Text)          # observaciones / avistamientos / notas
    accion_correctiva      = db.Column(db.Boolean, default=False, nullable=False)
    accion_descripcion     = db.Column(db.Text)    # descripción de la acción realizada
    realizado_por_id = db.Column(db.String(36), db.ForeignKey('users.id'))
    created_at       = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    plan          = db.relationship('PlanMantenimiento', foreign_keys=[plan_id])
    realizado_por = db.relationship('User', foreign_keys=[realizado_por_id])

    def __repr__(self):
        return f'<BitacoraGenerica plan={self.plan_id} {self.fecha_inicio}–{self.fecha_fin}>'


class BitacoraCalibración(db.Model):
    """Registro de calibración de equipos médicos e instrumentos de medición."""
    __tablename__ = 'mant_bitacora_calibracion'

    id               = db.Column(db.Integer, primary_key=True)
    plan_id          = db.Column(db.Integer, db.ForeignKey('mant_planes.id'), nullable=True)
    registro_mant_id = db.Column(db.String(36), db.ForeignKey('mant_registros.id'), nullable=True)
    fecha            = db.Column(db.Date, nullable=False, default=date.today)
    equipo           = db.Column(db.String(200))
    numero_serie     = db.Column(db.String(100))
    empresa          = db.Column(db.String(150))
    resultado        = db.Column(db.String(20))   # 'conforme' | 'no_conforme' | 'ajustado'
    certificado_num  = db.Column(db.String(100))
    proxima_cal      = db.Column(db.Date)
    observaciones    = db.Column(db.Text)
    realizado_por_id = db.Column(db.String(36), db.ForeignKey('users.id'))
    created_at       = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    # Aprobación
    aprobado_jefe      = db.Column(db.Boolean, default=False)
    aprobacion_jefe_id = db.Column(db.String(36), db.ForeignKey('users.id'))
    aprobacion_fecha   = db.Column(db.DateTime)

    plan           = db.relationship('PlanMantenimiento', foreign_keys=[plan_id])
    realizado_por  = db.relationship('User', foreign_keys=[realizado_por_id])
    aprobador_jefe = db.relationship('User', foreign_keys=[aprobacion_jefe_id])

    def __repr__(self):
        return f'<BitacoraCalibración {self.equipo} {self.fecha}>'


# ── Generador Eléctrico (MNT-PR-002-05) ──────────────────────────────────────

ITEMS_GENERADOR = [
    "Verificar ausencia de fugas de combustible.",
    "Inspeccionar tanque de combustible por contaminación o agua.",
    "Revisar el nivel de combustible (administrar una garrafa si está por debajo de la mitad del tanque).",
    "Verificar y realizar limpieza general de la planta.",
    "Comprobar estado de las baterías y conexiones.",
    "Inspección de correas y mangueras para detectar desgaste o fisuras.",
    "Checar el estado del filtro de combustible.",
    "Verificar el nivel de aceite del motor.",
    "Verificar si el aceite del motor es inusualmente oscuro.",
    "Revisar nivel de refrigerante.",
    "Revisar la apariencia del refrigerante.",
    "Inspeccionar radiador y mangueras para detectar bloqueos o fugas.",
    "Verificar el estado del tablero.",
    "Limpiar el tablero con trapo seco.",
]


class BitacoraGenerador(db.Model):
    """MNT-PR-002-05 — Checklist mensual del generador eléctrico."""
    __tablename__ = 'mant_bitacora_generador'

    id               = db.Column(db.Integer, primary_key=True)
    fecha            = db.Column(db.Date, nullable=False, default=date.today)
    items_json       = db.Column(db.Text)          # [{ok: bool, comentario: str}, ...]
    observaciones    = db.Column(db.Text)
    realizado_por_id = db.Column(db.String(36), db.ForeignKey('users.id'))
    created_at       = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    # Aprobación doble
    aprobado_jefe      = db.Column(db.Boolean, default=False, nullable=False)
    aprobacion_jefe_id = db.Column(db.String(36), db.ForeignKey('users.id'))
    aprobacion_jefe_fecha = db.Column(db.DateTime)
    aprobado_rs        = db.Column(db.Boolean, default=False, nullable=False)
    aprobacion_rs_id   = db.Column(db.String(36), db.ForeignKey('users.id'))
    aprobacion_rs_fecha = db.Column(db.DateTime)

    realizado_por  = db.relationship('User', foreign_keys=[realizado_por_id])
    aprobador_jefe = db.relationship('User', foreign_keys=[aprobacion_jefe_id])
    aprobador_rs   = db.relationship('User', foreign_keys=[aprobacion_rs_id])

    fotos          = db.relationship('FotoBitacoraGenerador',
                                     backref='generador', lazy='dynamic',
                                     cascade='all, delete-orphan')

    @property
    def aprobado_completo(self):
        return self.aprobado_jefe and self.aprobado_rs

    @property
    def items(self):
        import json as _j
        raw = _j.loads(self.items_json) if self.items_json else []
        result = []
        for i, desc in enumerate(ITEMS_GENERADOR):
            d = raw[i] if i < len(raw) else {}
            result.append({'desc': desc, 'ok': d.get('ok', False), 'comentario': d.get('comentario', '')})
        return result

    @property
    def items_pendientes(self):
        return sum(1 for it in self.items if not it['ok'])

    def __repr__(self):
        return f'<BitacoraGenerador {self.fecha}>'


class FotoBitacoraGenerador(db.Model):
    """Fotos de evidencia del checklist del generador eléctrico."""
    __tablename__ = 'mant_generador_fotos'

    id           = db.Column(db.Integer, primary_key=True)
    generador_id = db.Column(db.Integer,
                             db.ForeignKey('mant_bitacora_generador.id', ondelete='CASCADE'),
                             nullable=False)
    filename     = db.Column(db.String(200), nullable=False)
    uploaded_at  = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
