"""Versionado de firmas manuscritas de usuarios.

La firma que se muestra en un documento debe ser la que el firmante tenía en el
momento de firmar, no la actual. Para lograrlo guardamos un historial
append-only (`UserFirmaVersion`) y resolvemos la firma vigente por timestamp.

- `registrar_version_firma(user, img, actor_id)` — write path: agrega una
  versión cuando la firma cambia y actualiza `user.firma_imagen` (la actual).
- `firma_vigente_en(user_id, at)` — read path: la firma activa en el instante
  `at`.
- `firmas_resueltas(registros, usuarios)` — batch para PDFs mensuales de
  bitácora: una firma por usuario, resuelta en su registro firmado más reciente.

Nota de timezone: `firmado_at` viene en UTC-naive en bitácoras y local-naive en
notas (deuda técnica conocida). Las versiones se estampan en UTC-naive y el
backfill usa el año 2000 como centinela, así que todo documento existente
resuelve a la firma actual sin ambigüedad. El único residuo es una ventana de
~6 h alrededor de un cambio de firma para el badge en pantalla de notas (que de
todos modos se firman en papel) — aceptable y documentado.
"""
from datetime import datetime, timezone

from app import db
from app.models.firma import UserFirmaVersion


def _utcnaive_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def registrar_version_firma(user, firma_imagen, actor_id=None):
    """Si `firma_imagen` difiere de la firma actual del usuario, agrega una
    versión nueva al historial y actualiza `user.firma_imagen`.

    Idempotente: no agrega nada si la firma no cambió. No hace commit (lo hace
    el caller). Devuelve True si agregó versión.
    """
    if not firma_imagen:
        return False
    if firma_imagen == (user.firma_imagen or ''):
        return False
    user.firma_imagen = firma_imagen
    db.session.add(UserFirmaVersion(
        user_id=user.id,
        firma_imagen=firma_imagen,
        created_at=_utcnaive_now(),
        created_by=actor_id,
    ))
    return True


def firma_vigente_en(user_id, at):
    """Devuelve el base64 de la firma vigente del usuario `user_id` en el
    instante `at` (datetime), o None si el usuario no tiene firmas registradas.

    Si `at` es anterior a la primera versión (o es None), cae a la versión más
    antigua registrada.
    """
    if not user_id:
        return None
    q = UserFirmaVersion.query.filter_by(user_id=user_id)
    if at is not None:
        v = (q.filter(UserFirmaVersion.created_at <= at)
               .order_by(UserFirmaVersion.created_at.desc())
               .first())
        if v:
            return v.firma_imagen
    v = q.order_by(UserFirmaVersion.created_at.asc()).first()
    return v.firma_imagen if v else None


def firmas_resueltas(registros, usuarios):
    """Para un PDF mensual de bitácora: por cada usuario en `usuarios`, resuelve
    la firma vigente en su registro firmado más reciente dentro de `registros`.
    Si el usuario no tiene registro firmado, cae a su firma actual.

    Devuelve {user_id: base64|None}.
    """
    ultimo_firmado = {}
    for r in registros:
        fa = getattr(r, 'firmado_at', None)
        uid = getattr(r, 'user_id', None)
        if uid and fa:
            if uid not in ultimo_firmado or fa > ultimo_firmado[uid]:
                ultimo_firmado[uid] = fa
    out = {}
    for u in usuarios:
        at = ultimo_firmado.get(u.id)
        out[u.id] = firma_vigente_en(u.id, at) if at is not None else u.firma_imagen
    return out
