import uuid
import hashlib
from datetime import datetime, timezone, date
from app import db


def _hash_contenido(*campos):
    """SHA-256 de la concatenación de campos de texto de una nota."""
    texto = '|'.join(str(c or '') for c in campos)
    return hashlib.sha256(texto.encode('utf-8')).hexdigest()


class Consentimiento(db.Model):
    __tablename__ = 'consentimientos'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    expediente_id = db.Column(db.String(36), db.ForeignKey('expedientes.id'), nullable=False)
    tipo = db.Column(db.String(30), nullable=False)
    # hospitalizacion | no_consentimiento | anestesia | procedimiento

    diagnosticos_presuntivos = db.Column(db.Text, nullable=True)
    tipo_procedimiento = db.Column(db.String(300), nullable=True)
    nombre_medico = db.Column(db.String(200), nullable=True)  # pre-fill override

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        db.UniqueConstraint('expediente_id', 'tipo', name='uq_consentimiento_tipo'),
    )

    expediente = db.relationship('ExpedienteMedico', backref='consentimientos')
    creator = db.relationship('User', foreign_keys=[created_by])

    TIPOS = {
        'hospitalizacion': 'Consentimiento de hospitalización',
        'no_consentimiento': 'No consentimiento informado',
        'anestesia': 'Consentimiento de sedación / anestesia',
        'procedimiento': 'Consentimiento para procedimiento',
    }

    @property
    def tipo_display(self):
        return self.TIPOS.get(self.tipo, self.tipo)


class INEUpload(db.Model):
    __tablename__ = 'ine_uploads'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    expediente_id = db.Column(db.String(36), db.ForeignKey('expedientes.id'), nullable=False)
    tipo = db.Column(db.String(20), nullable=False)   # paciente | familiar
    lado = db.Column(db.String(10), nullable=False, default='frente')  # frente | reverso
    filename = db.Column(db.String(255), nullable=False)      # stored name (UUID-based)
    original_filename = db.Column(db.String(255), nullable=True)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    expediente = db.relationship('ExpedienteMedico', backref='ine_uploads')
    creator = db.relationship('User', foreign_keys=[created_by])


class HistoriaClinica(db.Model):
    __tablename__ = 'historias_clinicas'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    expediente_id = db.Column(db.String(36), db.ForeignKey('expedientes.id'),
                              nullable=False, unique=True)

    fecha_elaboracion = db.Column(db.DateTime, nullable=True)

    # Datos adicionales del paciente (no en Patient)
    religion    = db.Column(db.String(60), nullable=True)
    ocupacion   = db.Column(db.String(100), nullable=True)
    escolaridad = db.Column(db.String(60), nullable=True)
    estado_civil = db.Column(db.String(30), nullable=True)

    # Motivo de consulta y evolución del padecimiento
    motivo_consulta         = db.Column(db.Text, nullable=True)
    evolucion_padecimiento  = db.Column(db.Text, nullable=True)

    # Antecedentes Heredofamiliares (AHF)
    ahf_diabetes        = db.Column(db.String(200), nullable=True)
    ahf_hipertension    = db.Column(db.String(200), nullable=True)
    ahf_cancer          = db.Column(db.String(200), nullable=True)
    ahf_renal           = db.Column(db.String(200), nullable=True)
    ahf_cardiovascular  = db.Column(db.String(200), nullable=True)
    ahf_genetico        = db.Column(db.String(200), nullable=True)
    ahf_otros           = db.Column(db.Text, nullable=True)

    # Antecedentes No Patológicos (ANP)
    anp_actividad_fisica = db.Column(db.String(200), nullable=True)
    anp_alimentacion     = db.Column(db.String(200), nullable=True)
    anp_hogar            = db.Column(db.String(200), nullable=True)
    anp_animales         = db.Column(db.String(200), nullable=True)
    anp_inmunizaciones   = db.Column(db.String(200), nullable=True)
    anp_grupo_sanguineo  = db.Column(db.String(10),  nullable=True)
    anp_protesis         = db.Column(db.String(200), nullable=True)

    # Antecedentes Personales Patológicos (APP)
    app_tabaquismo        = db.Column(db.String(200), nullable=True)
    app_alcoholismo       = db.Column(db.String(200), nullable=True)
    app_toxicomanias      = db.Column(db.String(200), nullable=True)
    app_alergias          = db.Column(db.Text, nullable=True)
    app_transfusiones     = db.Column(db.String(200), nullable=True)
    app_enf_infancia      = db.Column(db.Text, nullable=True)
    app_quirurgicos       = db.Column(db.Text, nullable=True)
    app_traumaticos       = db.Column(db.Text, nullable=True)
    app_hospitalizaciones = db.Column(db.Text, nullable=True)
    app_enfermedades      = db.Column(db.Text, nullable=True)
    app_medicamentos      = db.Column(db.Text, nullable=True)

    # Antecedentes Gineco-Obstétricos (AGO) — aplica a mujeres
    ago_menarca           = db.Column(db.String(10),  nullable=True)
    ago_menstruacion      = db.Column(db.String(100), nullable=True)
    ago_ritmo             = db.Column(db.String(20),  nullable=True)
    ago_fum               = db.Column(db.String(20),  nullable=True)
    ago_gestas            = db.Column(db.String(5),   nullable=True)
    ago_partos            = db.Column(db.String(5),   nullable=True)
    ago_cesareas          = db.Column(db.String(5),   nullable=True)
    ago_abortos           = db.Column(db.String(5),   nullable=True)
    ago_ultimo_parto        = db.Column(db.String(20),  nullable=True)
    ago_complicaciones      = db.Column(db.Text, nullable=True)
    ago_lactancia           = db.Column(db.String(100), nullable=True)
    ago_ultima_citologia    = db.Column(db.String(20),  nullable=True)
    ago_resultado_citologia = db.Column(db.String(200), nullable=True)
    ago_ivsa                = db.Column(db.String(10),  nullable=True)
    ago_num_parejas         = db.Column(db.String(5),   nullable=True)
    ago_planificacion       = db.Column(db.String(100), nullable=True)

    # Familiar responsable
    familiar_responsable_nombre   = db.Column(db.String(200), nullable=True)
    familiar_responsable_telefono = db.Column(db.String(30),  nullable=True)

    # Interrogatorio por Aparatos y Sistemas (IAS)
    ias_respiratorio_cardiovascular = db.Column(db.Text, nullable=True)
    ias_digestivo                   = db.Column(db.Text, nullable=True)
    ias_endocrino                   = db.Column(db.Text, nullable=True)
    ias_musculo_esqueletico         = db.Column(db.Text, nullable=True)
    ias_genito_urinario             = db.Column(db.Text, nullable=True)
    ias_hematopoyetico              = db.Column(db.Text, nullable=True)
    ias_piel                        = db.Column(db.Text, nullable=True)
    ias_neurologico                 = db.Column(db.Text, nullable=True)

    # Exploración Física — Signos vitales
    ef_talla       = db.Column(db.String(10), nullable=True)
    ef_peso        = db.Column(db.String(10), nullable=True)
    ef_ta          = db.Column(db.String(15), nullable=True)
    ef_fr          = db.Column(db.String(10), nullable=True)
    ef_fc          = db.Column(db.String(10), nullable=True)
    ef_temperatura = db.Column(db.String(10), nullable=True)

    # Exploración Física — Por regiones
    ef_habitus_exterior = db.Column(db.Text, nullable=True)
    ef_piel             = db.Column(db.Text, nullable=True)
    ef_cabeza_cuello    = db.Column(db.Text, nullable=True)
    ef_torax            = db.Column(db.Text, nullable=True)
    ef_abdomen          = db.Column(db.Text, nullable=True)
    ef_genitales        = db.Column(db.Text, nullable=True)
    ef_extremidades     = db.Column(db.Text, nullable=True)
    ef_sistema_nervioso = db.Column(db.Text, nullable=True)

    # Exámenes previos y observaciones
    examenes_previos = db.Column(db.Text, nullable=True)
    observaciones    = db.Column(db.Text, nullable=True)

    # Diagnóstico y plan
    diagnosticos   = db.Column(db.Text, nullable=True)
    plan_estudio   = db.Column(db.Text, nullable=True)
    plan_manejo    = db.Column(db.Text, nullable=True)
    pronostico     = db.Column(db.Text, nullable=True)

    # Médico
    nombre_medico = db.Column(db.String(200), nullable=True)

    # Firma electrónica
    firmado        = db.Column(db.Boolean, default=False, nullable=False)
    firmado_at     = db.Column(db.DateTime, nullable=True)
    firmado_por_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    firma_hash     = db.Column(db.String(64), nullable=True)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    expediente  = db.relationship('ExpedienteMedico',
                                  backref=db.backref('historia_clinica', uselist=False))
    creator     = db.relationship('User', foreign_keys=[created_by])
    firmado_por = db.relationship('User', foreign_keys=[firmado_por_id])


class NotaIngreso(db.Model):
    __tablename__ = 'notas_ingreso'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    expediente_id = db.Column(db.String(36), db.ForeignKey('expedientes.id'),
                              nullable=False, unique=True)

    fecha_hora    = db.Column(db.DateTime, nullable=True)
    contenido     = db.Column(db.Text, nullable=True)  # nota libre
    nombre_medico = db.Column(db.String(200), nullable=True)

    # Firma electrónica
    firmado        = db.Column(db.Boolean, default=False, nullable=False)
    firmado_at     = db.Column(db.DateTime, nullable=True)
    firmado_por_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    firma_hash     = db.Column(db.String(64), nullable=True)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    expediente  = db.relationship('ExpedienteMedico',
                                  backref=db.backref('nota_ingreso', uselist=False))
    creator     = db.relationship('User', foreign_keys=[created_by])
    firmado_por = db.relationship('User', foreign_keys=[firmado_por_id])


class NotaEvolucion(db.Model):
    __tablename__ = 'notas_evolucion'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    expediente_id = db.Column(db.String(36), db.ForeignKey('expedientes.id'), nullable=False)
    fecha_hora    = db.Column(db.DateTime, nullable=True)
    contenido     = db.Column(db.Text, nullable=True)
    nombre_medico = db.Column(db.String(200), nullable=True)

    # Firma electrónica
    firmado        = db.Column(db.Boolean, default=False, nullable=False)
    firmado_at     = db.Column(db.DateTime, nullable=True)
    firmado_por_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    firma_hash     = db.Column(db.String(64), nullable=True)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    expediente  = db.relationship('ExpedienteMedico', backref='notas_evolucion')
    creator     = db.relationship('User', foreign_keys=[created_by])
    firmado_por = db.relationship('User', foreign_keys=[firmado_por_id])


class OrdenMedica(db.Model):
    __tablename__ = 'ordenes_medicas'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    expediente_id = db.Column(db.String(36), db.ForeignKey('expedientes.id'), nullable=False)
    fecha_hora    = db.Column(db.DateTime, nullable=True)
    contenido     = db.Column(db.Text, nullable=True)
    nombre_medico = db.Column(db.String(200), nullable=True)

    # Firma electrónica
    firmado        = db.Column(db.Boolean, default=False, nullable=False)
    firmado_at     = db.Column(db.DateTime, nullable=True)
    firmado_por_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    firma_hash     = db.Column(db.String(64), nullable=True)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    expediente  = db.relationship('ExpedienteMedico', backref='ordenes_medicas')
    creator     = db.relationship('User', foreign_keys=[created_by])
    firmado_por = db.relationship('User', foreign_keys=[firmado_por_id])


class NotaPreanestesica(db.Model):
    __tablename__ = 'notas_preanestesicas'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    expediente_id = db.Column(db.String(36), db.ForeignKey('expedientes.id'),
                              nullable=False, unique=True)

    fecha_elaboracion = db.Column(db.DateTime, nullable=True)
    nombre_medico     = db.Column(db.String(200), nullable=True)  # anestesiólogo

    # Antecedentes No Patológicos
    anp_tabaquismo       = db.Column(db.String(3), nullable=True)   # si/no
    anp_alcoholismo      = db.Column(db.String(3), nullable=True)
    anp_farmacodependencia = db.Column(db.String(3), nullable=True)
    anp_transfusiones    = db.Column(db.String(3), nullable=True)

    # Antecedentes Personales Patológicos (APP)
    app_cardiopatia       = db.Column(db.String(3), nullable=True)
    app_cardiopatia_cual  = db.Column(db.String(200), nullable=True)
    app_diabetes          = db.Column(db.String(3), nullable=True)
    app_diabetes_cual     = db.Column(db.String(200), nullable=True)
    app_hepatopatia       = db.Column(db.String(3), nullable=True)
    app_hepatopatia_cual  = db.Column(db.String(200), nullable=True)
    app_has               = db.Column(db.String(3), nullable=True)
    app_has_cual          = db.Column(db.String(200), nullable=True)
    app_convulsiones      = db.Column(db.String(3), nullable=True)
    app_convulsiones_cual = db.Column(db.String(200), nullable=True)
    app_asma              = db.Column(db.String(3), nullable=True)
    app_asma_cual         = db.Column(db.String(200), nullable=True)
    app_paralisis         = db.Column(db.String(3), nullable=True)
    app_paralisis_cual    = db.Column(db.String(200), nullable=True)

    # Antecedentes
    alergias              = db.Column(db.Text, nullable=True)
    medicamentos          = db.Column(db.Text, nullable=True)
    ayuno_horas           = db.Column(db.String(10), nullable=True)
    antec_anest_previa    = db.Column(db.Text, nullable=True)
    cirugia_previa        = db.Column(db.String(3), nullable=True)
    cirugia_previa_fecha  = db.Column(db.String(20), nullable=True)
    cirugia_previa_comp   = db.Column(db.String(200), nullable=True)
    marcapasos            = db.Column(db.String(3), nullable=True)
    lentes_contacto       = db.Column(db.String(3), nullable=True)
    antec_otros           = db.Column(db.Text, nullable=True)

    # Revisión por aparatos (SI/NO + detalle)
    ap_cardiovascular         = db.Column(db.String(3), nullable=True)
    ap_cardiovascular_detalle = db.Column(db.String(300), nullable=True)
    ap_pulmonar               = db.Column(db.String(3), nullable=True)
    ap_pulmonar_detalle       = db.Column(db.String(300), nullable=True)
    ap_digestivo              = db.Column(db.String(3), nullable=True)
    ap_digestivo_detalle      = db.Column(db.String(300), nullable=True)
    ap_neurologico            = db.Column(db.String(3), nullable=True)
    ap_neurologico_detalle    = db.Column(db.String(300), nullable=True)
    ap_endocrino              = db.Column(db.String(3), nullable=True)
    ap_endocrino_detalle      = db.Column(db.String(300), nullable=True)
    ap_renal_hepatico         = db.Column(db.String(3), nullable=True)
    ap_renal_hepatico_detalle = db.Column(db.String(300), nullable=True)
    ap_otros                  = db.Column(db.Text, nullable=True)

    # Exploración física — signos vitales
    conciencia     = db.Column(db.String(100), nullable=True)
    ef_ta          = db.Column(db.String(15), nullable=True)
    ef_fc          = db.Column(db.String(10), nullable=True)
    ef_fr          = db.Column(db.String(10), nullable=True)
    ef_temperatura = db.Column(db.String(10), nullable=True)
    ef_spo2        = db.Column(db.String(10), nullable=True)
    ef_peso        = db.Column(db.String(10), nullable=True)
    ef_talla       = db.Column(db.String(10), nullable=True)

    # Exploración física — por regiones
    ef_cuello      = db.Column(db.String(200), nullable=True)
    ef_torax_pa    = db.Column(db.String(200), nullable=True)
    ef_abdomen     = db.Column(db.String(200), nullable=True)
    ef_extremidades = db.Column(db.String(200), nullable=True)
    ef_comentarios = db.Column(db.Text, nullable=True)

    # Vía aérea
    mallampati            = db.Column(db.String(5), nullable=True)
    apertura_bucal        = db.Column(db.String(10), nullable=True)
    distancia_tm          = db.Column(db.String(10), nullable=True)
    movilidad_cervical    = db.Column(db.String(50), nullable=True)
    protesis_dental       = db.Column(db.String(3), nullable=True)
    via_aerea_comentarios = db.Column(db.Text, nullable=True)

    # Estudios y plan
    estudios_preoperatorios  = db.Column(db.Text, nullable=True)
    tipo_anestesia           = db.Column(db.String(100), nullable=True)
    riesgo_asa               = db.Column(db.String(5), nullable=True)
    dx_preoperatorio         = db.Column(db.Text, nullable=True)
    medicacion_preanestesica = db.Column(db.Text, nullable=True)
    plan                     = db.Column(db.Text, nullable=True)

    # Firma electrónica
    firmado        = db.Column(db.Boolean, default=False, nullable=False)
    firmado_at     = db.Column(db.DateTime, nullable=True)
    firmado_por_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    firma_hash     = db.Column(db.String(64), nullable=True)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    expediente  = db.relationship('ExpedienteMedico',
                                  backref=db.backref('nota_preanestesica', uselist=False))
    creator     = db.relationship('User', foreign_keys=[created_by])
    firmado_por = db.relationship('User', foreign_keys=[firmado_por_id])


class NotaPrequirurgica(db.Model):
    __tablename__ = 'notas_prequirurgicas'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    expediente_id = db.Column(db.String(36), db.ForeignKey('expedientes.id'),
                              nullable=False, unique=True)

    fecha_elaboracion      = db.Column(db.DateTime, nullable=True)
    fecha_cirugia          = db.Column(db.String(20), nullable=True)
    nombre_medico          = db.Column(db.String(200), nullable=True)
    diagnostico_preop      = db.Column(db.Text, nullable=True)
    procedimiento_planeado = db.Column(db.Text, nullable=True)
    tipo_intervencion      = db.Column(db.String(20), nullable=True)
    tipo_acceso            = db.Column(db.String(30), nullable=True)
    tipo_anestesia         = db.Column(db.String(100), nullable=True)  # mantenido en BD
    riesgo_quirurgico      = db.Column(db.String(20), nullable=True)
    pronostico             = db.Column(db.Text, nullable=True)
    plan_postoperatorio    = db.Column(db.Text, nullable=True)
    observaciones          = db.Column(db.Text, nullable=True)

    # Firma electrónica
    firmado        = db.Column(db.Boolean, default=False, nullable=False)
    firmado_at     = db.Column(db.DateTime, nullable=True)
    firmado_por_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    firma_hash     = db.Column(db.String(64), nullable=True)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    expediente  = db.relationship('ExpedienteMedico',
                                  backref=db.backref('nota_prequirurgica', uselist=False))
    creator     = db.relationship('User', foreign_keys=[created_by])
    firmado_por = db.relationship('User', foreign_keys=[firmado_por_id])


class ChecklistQuirurgico(db.Model):
    __tablename__ = 'checklists_quirurgicos'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    expediente_id = db.Column(db.String(36), db.ForeignKey('expedientes.id'),
                              nullable=False, unique=True)

    hora_inicio    = db.Column(db.String(10), nullable=True)
    aplica_marcaje = db.Column(db.String(20), nullable=True)

    # FASE 1: Antes de inducción anestésica
    f1_fecha_hora              = db.Column(db.DateTime, nullable=True)
    f1_paciente_identidad      = db.Column(db.String(3), nullable=True)
    f1_paciente_sitio          = db.Column(db.String(3), nullable=True)
    f1_paciente_consentimiento = db.Column(db.String(3), nullable=True)
    f1_marcaje_sitio           = db.Column(db.String(15), nullable=True)
    f1_valoracion_preanest     = db.Column(db.String(3), nullable=True)
    f1_premedicacion           = db.Column(db.String(3), nullable=True)
    f1_via_aerea_dificil       = db.Column(db.String(3), nullable=True)
    f1_identifica_alergias     = db.Column(db.String(3), nullable=True)
    f1_riesgo_hemorragia       = db.Column(db.String(3), nullable=True)
    f1_equipo_electromedico    = db.Column(db.String(3), nullable=True)
    f1_recurso_humano          = db.Column(db.String(3), nullable=True)
    f1_instrumental_esteril    = db.Column(db.String(3), nullable=True)
    f1_acceso_iv               = db.Column(db.String(3), nullable=True)
    f1_cateter_calibre         = db.Column(db.String(20), nullable=True)
    f1_riesgo_tromboembolico   = db.Column(db.String(3), nullable=True)
    f1_firma_enfermeria        = db.Column(db.String(200), nullable=True)

    # FASE 2: Tiempo fuera (antes de incisión)
    f2_fecha_hora                 = db.Column(db.DateTime, nullable=True)
    f2_equipo_identificado        = db.Column(db.String(3), nullable=True)
    f2_paciente_confirmado        = db.Column(db.String(3), nullable=True)
    f2_pasos_criticos             = db.Column(db.String(3), nullable=True)
    f2_pasos_criticos_detalle     = db.Column(db.Text, nullable=True)
    f2_duracion_prevista          = db.Column(db.String(50), nullable=True)
    f2_perdida_sangre_prevista    = db.Column(db.String(50), nullable=True)
    f2_problema_anestesia         = db.Column(db.String(3), nullable=True)
    f2_problema_anestesia_detalle = db.Column(db.Text, nullable=True)
    f2_antibiotico                = db.Column(db.String(3), nullable=True)
    f2_antibiotico_nombre         = db.Column(db.String(100), nullable=True)
    f2_instrumental_inicio        = db.Column(db.String(20), nullable=True)
    f2_instrumental_final         = db.Column(db.String(20), nullable=True)
    f2_textil_inicio              = db.Column(db.String(20), nullable=True)
    f2_textil_final               = db.Column(db.String(20), nullable=True)
    f2_punzocortantes_inicio      = db.Column(db.String(20), nullable=True)
    f2_punzocortantes_final       = db.Column(db.String(20), nullable=True)
    f2_imagenes_diagnosticas      = db.Column(db.String(3), nullable=True)

    # FASE 3: Antes de salida
    f3_fecha_hora                 = db.Column(db.DateTime, nullable=True)
    f3_procedimiento_confirmado   = db.Column(db.String(3), nullable=True)
    f3_recuento_completo          = db.Column(db.String(3), nullable=True)
    f3_muestra_patologia          = db.Column(db.String(3), nullable=True)
    f3_muestra_detalle            = db.Column(db.String(200), nullable=True)
    f3_mal_funcionamiento         = db.Column(db.String(3), nullable=True)
    f3_mal_funcionamiento_detalle = db.Column(db.String(200), nullable=True)
    f3_plan_recuperacion          = db.Column(db.String(3), nullable=True)

    # Equipo quirúrgico
    firma_cirujano       = db.Column(db.String(200), nullable=True)
    firma_anestesiologo  = db.Column(db.String(200), nullable=True)
    firma_instrumentista = db.Column(db.String(200), nullable=True)
    firma_circulante     = db.Column(db.String(200), nullable=True)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    expediente = db.relationship('ExpedienteMedico',
                                 backref=db.backref('checklist_quirurgico', uselist=False))
    creator = db.relationship('User', foreign_keys=[created_by])


class NotaPostquirurgica(db.Model):
    __tablename__ = 'notas_postquirurgicas'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    expediente_id = db.Column(db.String(36), db.ForeignKey('expedientes.id'),
                              nullable=False, unique=True)

    fecha_elaboracion     = db.Column(db.DateTime, nullable=True)
    nombre_medico         = db.Column(db.String(200), nullable=True)
    nombre_anestesiologo  = db.Column(db.String(200), nullable=True)
    nombre_instrumentista = db.Column(db.String(200), nullable=True)
    nombre_ayudante       = db.Column(db.String(200), nullable=True)
    diagnostico_preop      = db.Column(db.Text, nullable=True)
    diagnostico_postop     = db.Column(db.Text, nullable=True)
    operacion_realizada    = db.Column(db.Text, nullable=True)
    tecnica_quirurgica     = db.Column(db.Text, nullable=True)
    hallazgos              = db.Column(db.Text, nullable=True)
    duracion               = db.Column(db.String(50), nullable=True)
    sangrado_estimado      = db.Column(db.String(50), nullable=True)
    diuresis               = db.Column(db.String(50), nullable=True)
    fluidos_administrados  = db.Column(db.Text, nullable=True)
    transfusiones          = db.Column(db.String(200), nullable=True)
    reporte_gasas          = db.Column(db.String(200), nullable=True)
    incidentes_accidentes  = db.Column(db.Text, nullable=True)
    servicios_aux_transop  = db.Column(db.Text, nullable=True)
    nombre_circulante      = db.Column(db.String(200), nullable=True)
    complicaciones         = db.Column(db.Text, nullable=True)
    muestra_biopsica       = db.Column(db.String(300), nullable=True)
    estado_postquirurgico  = db.Column(db.Text, nullable=True)
    plan_postquirurgico    = db.Column(db.Text, nullable=True)
    pronostico             = db.Column(db.String(200), nullable=True)

    # Firma electrónica
    firmado        = db.Column(db.Boolean, default=False, nullable=False)
    firmado_at     = db.Column(db.DateTime, nullable=True)
    firmado_por_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    firma_hash     = db.Column(db.String(64), nullable=True)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    expediente  = db.relationship('ExpedienteMedico',
                                  backref=db.backref('nota_postquirurgica', uselist=False))
    creator     = db.relationship('User', foreign_keys=[created_by])
    firmado_por = db.relationship('User', foreign_keys=[firmado_por_id])


class OtroDocumento(db.Model):
    __tablename__ = 'otros_documentos'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    expediente_id = db.Column(db.String(36), db.ForeignKey('expedientes.id'), nullable=False)
    nombre = db.Column(db.String(200), nullable=False)       # nombre descriptivo
    filename = db.Column(db.String(255), nullable=False)      # nombre guardado (UUID)
    original_filename = db.Column(db.String(255), nullable=True)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    expediente = db.relationship('ExpedienteMedico', backref='otros_documentos')
    creator = db.relationship('User', foreign_keys=[created_by])

    @property
    def ext(self):
        return self.original_filename.rsplit('.', 1)[-1].lower() if self.original_filename and '.' in self.original_filename else ''

    @property
    def es_imagen(self):
        return self.ext in ('jpg', 'jpeg', 'png', 'webp')


class NotaEgreso(db.Model):
    __tablename__ = 'notas_egreso'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    expediente_id = db.Column(db.String(36), db.ForeignKey('expedientes.id'),
                              nullable=False, unique=True)

    fecha_hora           = db.Column(db.DateTime, nullable=True)
    motivo_egreso        = db.Column(db.String(30), nullable=True)
    # curacion | mejoria | voluntario | traslado | defuncion

    diagnostico_definitivo  = db.Column(db.Text, nullable=True)
    resumen_clinico         = db.Column(db.Text, nullable=True)
    condicion_egreso        = db.Column(db.Text, nullable=True)
    pronostico              = db.Column(db.Text, nullable=True)
    problemas_pendientes    = db.Column(db.Text, nullable=True)
    plan_terapeutico        = db.Column(db.Text, nullable=True)
    indicaciones_control    = db.Column(db.Text, nullable=True)
    nombre_medico           = db.Column(db.String(200), nullable=True)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    MOTIVOS = {
        'curacion':   'Curación',
        'mejoria':    'Mejoría',
        'voluntario': 'Voluntario',
        'traslado':   'Traslado',
        'defuncion':  'Defunción',
    }

    # Firma electrónica
    firmado        = db.Column(db.Boolean, default=False, nullable=False)
    firmado_at     = db.Column(db.DateTime, nullable=True)
    firmado_por_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    firma_hash     = db.Column(db.String(64), nullable=True)

    expediente  = db.relationship('ExpedienteMedico',
                                  backref=db.backref('nota_egreso', uselist=False))
    creator     = db.relationship('User', foreign_keys=[created_by])
    firmado_por = db.relationship('User', foreign_keys=[firmado_por_id])

    @property
    def motivo_display(self):
        return self.MOTIVOS.get(self.motivo_egreso, self.motivo_egreso or '—')


class RegEnfQuirofano(db.Model):
    """Registro de enfermería en el quirófano (uno por expediente)."""
    __tablename__ = 'reg_enf_quirofano'

    id            = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    expediente_id = db.Column(db.String(36), db.ForeignKey('expedientes.id'),
                              nullable=False, unique=True)

    # Encabezado
    fecha               = db.Column(db.String(10), nullable=True)   # dd/mm/yyyy
    nombre_cirujano     = db.Column(db.String(200), nullable=True)
    nombre_anestesiologo = db.Column(db.String(200), nullable=True)

    # Preparación pre-quirúrgica (S/N)
    prep_protocolo      = db.Column(db.String(1), nullable=True)
    prep_psicologica    = db.Column(db.String(1), nullable=True)
    prep_fisica         = db.Column(db.String(1), nullable=True)
    prep_cateter        = db.Column(db.String(1), nullable=True)
    prep_ayuno_horas    = db.Column(db.String(20), nullable=True)
    prep_alergias       = db.Column(db.String(1), nullable=True)
    prep_consentimiento = db.Column(db.String(1), nullable=True)
    prep_identificacion = db.Column(db.String(1), nullable=True)

    # Antecedentes de importancia (S/N)
    ant_hipertension      = db.Column(db.String(1), nullable=True)
    ant_diabetes          = db.Column(db.String(1), nullable=True)
    ant_cardiopatias      = db.Column(db.String(1), nullable=True)
    ant_transfusiones     = db.Column(db.String(1), nullable=True)
    ant_quirurgicos       = db.Column(db.String(1), nullable=True)
    ant_infectocontagiosas = db.Column(db.String(1), nullable=True)
    ant_hematologicas     = db.Column(db.String(1), nullable=True)
    ant_anticoagulantes   = db.Column(db.String(1), nullable=True)
    ant_otros             = db.Column(db.String(200), nullable=True)

    # Signos vitales pre-operatorios
    pre_ta   = db.Column(db.String(20), nullable=True)
    pre_fc   = db.Column(db.String(20), nullable=True)
    pre_fr   = db.Column(db.String(20), nullable=True)
    pre_temp = db.Column(db.String(20), nullable=True)
    pre_eva  = db.Column(db.String(10), nullable=True)
    pre_spo2 = db.Column(db.String(10), nullable=True)

    # Medicación pre-anestésica — JSON lista de 3 dicts {hora,med,dosis,via,dil,vel}
    premed_json = db.Column(db.Text, nullable=True)

    # Glasgow pre-op
    glasgow_ocular  = db.Column(db.Integer, nullable=True)
    glasgow_verbal  = db.Column(db.Integer, nullable=True)
    glasgow_motor   = db.Column(db.Integer, nullable=True)

    # Signos vitales trans/post (12 columnas) — JSON {horas,fc,fr,ta,temp,spo2,eva}
    sv_json = db.Column(db.Text, nullable=True)

    # Medicamentos trans-op — JSON lista de 5 dicts {hora,med,dosis,via,dil,vel}
    medtrans_json = db.Column(db.Text, nullable=True)

    # Control de líquidos — ingresos (ml)
    liq_soluciones      = db.Column(db.String(20), nullable=True)
    liq_hemoderivados   = db.Column(db.String(20), nullable=True)
    liq_infusion_iv     = db.Column(db.String(20), nullable=True)
    liq_medicamentos_ml = db.Column(db.String(20), nullable=True)
    liq_otros_ing       = db.Column(db.String(20), nullable=True)
    liq_total_ingresos  = db.Column(db.String(20), nullable=True)

    # Control de líquidos — egresos (ml)
    liq_orina         = db.Column(db.String(20), nullable=True)
    liq_evacuacion    = db.Column(db.String(20), nullable=True)
    liq_sangrado      = db.Column(db.String(20), nullable=True)
    liq_emesis        = db.Column(db.String(20), nullable=True)
    liq_sonda         = db.Column(db.String(20), nullable=True)
    liq_otros_eg      = db.Column(db.String(20), nullable=True)
    liq_total_egresos = db.Column(db.String(20), nullable=True)
    liq_balance       = db.Column(db.String(20), nullable=True)

    # Recuento textiles/instrumental (inicio / término / total)
    rec_gasa_g_i      = db.Column(db.String(10), nullable=True)
    rec_gasa_g_f      = db.Column(db.String(10), nullable=True)
    rec_gasa_g_t      = db.Column(db.String(10), nullable=True)
    rec_gasa_m_i      = db.Column(db.String(10), nullable=True)
    rec_gasa_m_f      = db.Column(db.String(10), nullable=True)
    rec_gasa_m_t      = db.Column(db.String(10), nullable=True)
    rec_compresas_i   = db.Column(db.String(10), nullable=True)
    rec_compresas_f   = db.Column(db.String(10), nullable=True)
    rec_compresas_t   = db.Column(db.String(10), nullable=True)
    rec_instrumental_i = db.Column(db.String(10), nullable=True)
    rec_instrumental_f = db.Column(db.String(10), nullable=True)
    rec_instrumental_t = db.Column(db.String(10), nullable=True)
    rec_otros_i       = db.Column(db.String(10), nullable=True)
    rec_otros_f       = db.Column(db.String(10), nullable=True)
    rec_otros_t       = db.Column(db.String(10), nullable=True)

    # Biopsias / muestras
    biopsia_etiquetado  = db.Column(db.String(1), nullable=True)   # S/N
    biopsia_verificacion = db.Column(db.String(1), nullable=True)  # S/N
    biopsia_destino     = db.Column(db.String(200), nullable=True)

    # Clasificación de la cirugía
    cirugia_clasificacion = db.Column(db.String(30), nullable=True)
    # limpia | limpia_contaminada | contaminada | sucia

    # Reporte de enfermería
    reporte = db.Column(db.Text, nullable=True)

    # Firma
    nombre_enfermera = db.Column(db.String(200), nullable=True)
    cedula_enfermera = db.Column(db.String(50),  nullable=True)
    nombre_jefatura  = db.Column(db.String(200), nullable=True)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    expediente = db.relationship('ExpedienteMedico',
                                 backref=db.backref('reg_enf_quirofano', uselist=False))
    creator    = db.relationship('User', foreign_keys=[created_by])


class RegEnfHospitalizacion(db.Model):
    """Registro de enfermería en hospitalización (uno por expediente, multiples turnos en JSON)."""
    __tablename__ = 'reg_enf_hospitalizacion'

    id            = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    expediente_id = db.Column(db.String(36), db.ForeignKey('expedientes.id'),
                              nullable=False, unique=True)

    fecha      = db.Column(db.String(10), nullable=True)   # dd/mm/yyyy
    habitacion = db.Column(db.String(20), nullable=True)
    servicio   = db.Column(db.String(100), nullable=True)
    dieta      = db.Column(db.String(100), nullable=True)

    # Signos vitales 24h — JSON {param: [h08,h10,...,h06]} 11 params × 12 horas
    sv_json    = db.Column(db.Text, nullable=True)

    # Control de líquidos — JSON {ingresos:{via_oral,...}, egresos:{uresis,...}}
    liq_json   = db.Column(db.Text, nullable=True)

    # Medicamentos — JSON lista de {med,dosis,via,freq,horario,alto_riesgo,doble_verif}
    med_json   = db.Column(db.Text, nullable=True)

    # Sondas y catéteres — JSON lista de {tipo,calibre,ubicacion,obs}
    sondas_json = db.Column(db.Text, nullable=True)

    # Estudios y procedimientos
    laboratorio    = db.Column(db.Text, nullable=True)
    gabinete       = db.Column(db.Text, nullable=True)
    procedimientos = db.Column(db.Text, nullable=True)

    # Reporte por turno
    reporte_mat = db.Column(db.Text, nullable=True)
    reporte_ves = db.Column(db.Text, nullable=True)
    reporte_noc = db.Column(db.Text, nullable=True)

    nombre_enf_mat = db.Column(db.String(200), nullable=True)
    cedula_enf_mat = db.Column(db.String(50),  nullable=True)
    nombre_enf_ves = db.Column(db.String(200), nullable=True)
    cedula_enf_ves = db.Column(db.String(50),  nullable=True)
    nombre_enf_noc = db.Column(db.String(200), nullable=True)
    cedula_enf_noc = db.Column(db.String(50),  nullable=True)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    expediente = db.relationship('ExpedienteMedico',
                                 backref=db.backref('reg_enf_hospitalizacion', uselist=False))
    creator    = db.relationship('User', foreign_keys=[created_by])

    @property
    def sv(self):
        import json
        try:
            return json.loads(self.sv_json or '{}')
        except Exception:
            return {}

    @property
    def liq(self):
        import json
        try:
            return json.loads(self.liq_json or '{}')
        except Exception:
            return {}

    def __repr__(self):
        return f'<RegEnfHospitalizacion exp={self.expediente_id}>'


class RegEnfRecuperacion(db.Model):
    """Registro de enfermería en recuperación post-qx (uno por expediente)."""
    __tablename__ = 'reg_enf_recuperacion'

    id            = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    expediente_id = db.Column(db.String(36), db.ForeignKey('expedientes.id'),
                              nullable=False, unique=True)

    fecha              = db.Column(db.String(10), nullable=True)
    hora_ingreso       = db.Column(db.String(10), nullable=True)
    hora_egreso        = db.Column(db.String(10), nullable=True)
    nombre_cirujano    = db.Column(db.String(200), nullable=True)
    nombre_anestesiologo = db.Column(db.String(200), nullable=True)
    tipo_anestesia     = db.Column(db.String(80), nullable=True)
    destino            = db.Column(db.String(20), nullable=True)  # piso|uciq|domicilio|otro
    destino_otro       = db.Column(db.String(100), nullable=True)

    # Signos vitales post-op — JSON {param: [c1..c10]} 6 params × 10 columnas hora libre
    sv_json    = db.Column(db.Text, nullable=True)
    # Horas libres de las 10 columnas
    sv_horas_json = db.Column(db.Text, nullable=True)

    # Revaloración del dolor — JSON lista de {hora,nivel,localizacion,caract,acciones}
    dolor_json = db.Column(db.Text, nullable=True)

    # Medicamentos y soluciones — JSON lista de {hora,med,dosis,via,dil_vel}
    med_json   = db.Column(db.Text, nullable=True)

    # Valoración de Aldrete (0-2 por criterio)
    aldrete_actividad   = db.Column(db.Integer, nullable=True)
    aldrete_respiracion = db.Column(db.Integer, nullable=True)
    aldrete_circulacion = db.Column(db.Integer, nullable=True)
    aldrete_conciencia  = db.Column(db.Integer, nullable=True)
    aldrete_oxigenacion = db.Column(db.Integer, nullable=True)

    @property
    def aldrete_total(self):
        vals = [self.aldrete_actividad, self.aldrete_respiracion,
                self.aldrete_circulacion, self.aldrete_conciencia, self.aldrete_oxigenacion]
        if all(v is not None for v in vals):
            return sum(vals)
        return None

    # Reporte por turno
    reporte_mat = db.Column(db.Text, nullable=True)
    reporte_ves = db.Column(db.Text, nullable=True)
    reporte_noc = db.Column(db.Text, nullable=True)

    nombre_enf_mat  = db.Column(db.String(200), nullable=True)
    cedula_enf_mat  = db.Column(db.String(50),  nullable=True)
    supervisor_mat  = db.Column(db.String(200), nullable=True)
    nombre_enf_ves  = db.Column(db.String(200), nullable=True)
    cedula_enf_ves  = db.Column(db.String(50),  nullable=True)
    supervisor_ves  = db.Column(db.String(200), nullable=True)
    nombre_enf_noc  = db.Column(db.String(200), nullable=True)
    cedula_enf_noc  = db.Column(db.String(50),  nullable=True)
    supervisor_noc  = db.Column(db.String(200), nullable=True)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    expediente = db.relationship('ExpedienteMedico',
                                 backref=db.backref('reg_enf_recuperacion', uselist=False))
    creator    = db.relationship('User', foreign_keys=[created_by])

    @property
    def sv(self):
        import json
        try:
            return json.loads(self.sv_json or '{}')
        except Exception:
            return {}

    def __repr__(self):
        return f'<RegEnfRecuperacion exp={self.expediente_id}>'


class ExpedienteMedico(db.Model):
    __tablename__ = 'expedientes'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    internamiento_id = db.Column(db.String(36), db.ForeignKey('internamientos.id'),
                                  nullable=False, unique=True)
    numero = db.Column(db.String(20), unique=True, nullable=False)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    internamiento = db.relationship('Internamiento',
                                    backref=db.backref('expediente', uselist=False))
    creator = db.relationship('User', foreign_keys=[created_by])

    @staticmethod
    def generar_numero():
        year = date.today().year
        prefix = f'EXP-{year}-'
        ultimo = (ExpedienteMedico.query
                  .filter(ExpedienteMedico.numero.like(f'{prefix}%'))
                  .order_by(ExpedienteMedico.numero.desc())
                  .first())
        if ultimo:
            try:
                n = int(ultimo.numero.split('-')[-1]) + 1
            except (ValueError, IndexError):
                n = 1
        else:
            n = 1
        return f'{prefix}{n:04d}'

    def __repr__(self):
        return f'<ExpedienteMedico {self.numero}>'
