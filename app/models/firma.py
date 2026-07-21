import uuid
from datetime import datetime, timedelta, timezone
from app import db


class FirmaElectronica(db.Model):
    """Registro inmutable de cada firma médica sobre una nota del expediente."""
    __tablename__ = 'firmas_electronicas'

    id           = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id      = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=False)
    nota_tipo    = db.Column(db.String(50), nullable=False)   # historia_clinica | nota_ingreso | ...
    nota_id      = db.Column(db.String(36), nullable=False)
    firma_hash   = db.Column(db.String(64), nullable=False)   # SHA-256 del contenido al momento de firmar
    ip_address   = db.Column(db.String(45), nullable=True)
    signed_at    = db.Column(db.DateTime, nullable=False,
                             default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    user = db.relationship('User', foreign_keys=[user_id])

    def __repr__(self):
        return f'<FirmaElectronica {self.nota_tipo}/{self.nota_id}>'


class CorreccionNota(db.Model):
    """Addendum / corrección a cualquier nota ya firmada."""
    __tablename__ = 'correcciones_notas'

    id         = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    nota_tipo  = db.Column(db.String(50), nullable=False)   # tipo de la nota original
    nota_id    = db.Column(db.String(36), nullable=False)   # id de la nota original
    motivo     = db.Column(db.String(300), nullable=False)
    contenido  = db.Column(db.Text, nullable=False)

    # Firma de la corrección
    firmado        = db.Column(db.Boolean, default=False, nullable=False)
    firmado_at     = db.Column(db.DateTime, nullable=True)
    firmado_por_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    firma_hash     = db.Column(db.String(64), nullable=True)

    created_by = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime,
                           default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    firmado_por = db.relationship('User', foreign_keys=[firmado_por_id])
    creator     = db.relationship('User', foreign_keys=[created_by])

    def __repr__(self):
        return f'<CorreccionNota {self.nota_tipo}/{self.nota_id}>'


class FirmaConsentimiento(db.Model):
    """Firma del paciente sobre el paquete completo de consentimientos."""
    __tablename__ = 'firmas_consentimientos'

    id               = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    expediente_id    = db.Column(db.String(36), db.ForeignKey('expedientes.id'), nullable=False)
    internamiento_id = db.Column(db.String(36), db.ForeignKey('internamientos.id'), nullable=True)

    nombre_firmante  = db.Column(db.String(200), nullable=True)   # puede ser familiar/tutor
    parentesco       = db.Column(db.String(100), nullable=True)   # "Paciente", "Cónyuge", etc.
    firma_imagen     = db.Column(db.Text, nullable=True)          # base64 PNG del trazo
    documentos_json  = db.Column(db.Text, nullable=False)         # JSON: lista de tipos aceptados
    token_acceso     = db.Column(db.String(36), unique=True, nullable=False,
                                 default=lambda: str(uuid.uuid4()))
    expires_at       = db.Column(db.DateTime, nullable=True)  # NULL = sin expiración (registros legacy)
    ip_address       = db.Column(db.String(45), nullable=True)
    signed_at        = db.Column(db.DateTime, nullable=False,
                                 default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    # Firmas adicionales (familiar, testigos)
    familiar_nombre  = db.Column(db.String(200), nullable=True)
    familiar_firma   = db.Column(db.Text, nullable=True)   # base64 PNG
    testigo1_nombre  = db.Column(db.String(200), nullable=True)
    testigo1_firma   = db.Column(db.Text, nullable=True)
    testigo2_nombre  = db.Column(db.String(200), nullable=True)
    testigo2_firma   = db.Column(db.Text, nullable=True)

    # Upload de escaneado físico (opcional)
    escaneado_filename          = db.Column(db.String(255), nullable=True)
    escaneado_original_filename = db.Column(db.String(255), nullable=True)

    expediente    = db.relationship('ExpedienteMedico', backref='firmas_consentimientos')
    internamiento = db.relationship('Internamiento', foreign_keys=[internamiento_id])

    def __repr__(self):
        return f'<FirmaConsentimiento {self.expediente_id}>'


class UserFirmaVersion(db.Model):
    """Historial append-only de las firmas manuscritas de un usuario.

    Cada vez que un usuario cambia su firma se agrega una fila nueva (nunca se
    sobrescribe). El renderizado de documentos históricos resuelve la firma
    *vigente en el momento de firmar* (ver app/utils/firmas.py), de modo que un
    documento firmado antes de un cambio sigue mostrando la firma anterior.

    `users.firma_imagen` se conserva como la firma ACTUAL (= última versión),
    para los displays que muestran la firma vigente.
    """
    __tablename__ = 'user_firma_versiones'

    id           = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id      = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=False, index=True)
    firma_imagen = db.Column(db.Text, nullable=False)          # base64 PNG
    # UTC naive. El backfill estampa la versión inicial en el año 2000 para que
    # todo documento histórico resuelva a la firma actual sin importar el desfase
    # horario UTC/local que existe entre módulos (deuda técnica conocida).
    created_at   = db.Column(db.DateTime, nullable=False, index=True)
    created_by   = db.Column(db.String(36), nullable=True)     # id del actor (audit), sin FK

    user = db.relationship('User', foreign_keys=[user_id],
                           backref=db.backref('firma_versiones',
                                              order_by='UserFirmaVersion.created_at',
                                              lazy='dynamic'))

    def __repr__(self):
        return f'<UserFirmaVersion user={self.user_id} at={self.created_at}>'
