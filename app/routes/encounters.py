from datetime import datetime, timezone
from flask import Blueprint, render_template, redirect, url_for, flash, request, abort
from app import TZ_LOCAL
from flask_login import login_required, current_user
from flask_wtf import FlaskForm
from wtforms import StringField, SelectField, TextAreaField, IntegerField, FloatField, DateTimeLocalField
from wtforms.validators import DataRequired, Optional, NumberRange

from app import db
from app.models.encounter import Encounter
from app.models.patient import Patient
from app.models.user import User
from app.models.audit import AuditLog
from app.utils.decorators import permission_required

encounters_bp = Blueprint('encounters', __name__, url_prefix='/encuentros')

TIPOS = [
    ('consulta', 'Consulta'),
    ('seguimiento', 'Seguimiento'),
    ('urgencia', 'Urgencia'),
    ('revision', 'Revisión'),
]


class EncounterForm(FlaskForm):
    tipo = SelectField('Tipo', choices=TIPOS, validators=[DataRequired()])
    fecha = DateTimeLocalField('Fecha y hora', format='%Y-%m-%dT%H:%M', validators=[DataRequired()])
    medico_id = SelectField('Médico que atiende', validators=[Optional()])
    motivo_consulta = TextAreaField('Motivo de consulta', validators=[Optional()])

    # Signos vitales
    ta_sistolica = IntegerField('T.A. sistólica (mmHg)', validators=[Optional(), NumberRange(min=50, max=300)])
    ta_diastolica = IntegerField('T.A. diastólica (mmHg)', validators=[Optional(), NumberRange(min=30, max=200)])
    temperatura = FloatField('Temperatura (°C)', validators=[Optional(), NumberRange(min=30.0, max=45.0)])
    frecuencia_cardiaca = IntegerField('Frec. cardíaca (lpm)', validators=[Optional(), NumberRange(min=20, max=300)])
    frecuencia_respiratoria = IntegerField('Frec. respiratoria (rpm)', validators=[Optional(), NumberRange(min=5, max=60)])
    saturacion_o2 = IntegerField('Sat. O₂ (%)', validators=[Optional(), NumberRange(min=50, max=100)])
    peso = FloatField('Peso (kg)', validators=[Optional(), NumberRange(min=0.5, max=500)])
    talla = FloatField('Talla (cm)', validators=[Optional(), NumberRange(min=30, max=250)])

    # Notas clínicas
    exploracion_fisica = TextAreaField('Exploración física', validators=[Optional()])
    diagnostico = TextAreaField('Diagnóstico', validators=[Optional()])
    plan_tratamiento = TextAreaField('Plan de tratamiento', validators=[Optional()])
    notas = TextAreaField('Notas adicionales', validators=[Optional()])

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        medicos = User.query.join(User.role).filter(
            User.is_active == True
        ).order_by(User.nombre_completo).all()
        self.medico_id.choices = [('', 'Seleccionar')] + [(u.id, u.nombre_completo) for u in medicos]


@encounters_bp.route('/')
@login_required
@permission_required('view_encounter')
def list_encounters():
    q = request.args.get('q', '').strip()
    page = request.args.get('page', 1, type=int)

    query = Encounter.query.join(Encounter.patient)

    if q:
        like = f'%{q}%'
        query = query.filter(
            db.or_(
                Patient.nombre.ilike(like),
                Patient.apellido_paterno.ilike(like),
                Patient.apellido_materno.ilike(like),
            )
        )

    encounters = query.order_by(Encounter.fecha.desc()).paginate(
        page=page, per_page=25, error_out=False
    )
    return render_template('encounters/list.html', encounters=encounters, q=q)


@encounters_bp.route('/nuevo', methods=['GET', 'POST'])
@login_required
@permission_required('create_encounter')
def new_encounter():
    patient_id = request.args.get('paciente') or request.form.get('patient_id')
    patient = Patient.query.get_or_404(patient_id) if patient_id else None
    if not patient or not patient.activo:
        abort(404)

    form = EncounterForm()
    if not form.fecha.data:
        form.fecha.data = datetime.now(TZ_LOCAL).replace(tzinfo=None)

    if form.validate_on_submit():
        encounter = Encounter(
            patient_id=patient.id,
            medico_id=form.medico_id.data or None,
            fecha=form.fecha.data,
            tipo=form.tipo.data,
            motivo_consulta=form.motivo_consulta.data or None,
            ta_sistolica=form.ta_sistolica.data,
            ta_diastolica=form.ta_diastolica.data,
            temperatura=form.temperatura.data,
            frecuencia_cardiaca=form.frecuencia_cardiaca.data,
            frecuencia_respiratoria=form.frecuencia_respiratoria.data,
            saturacion_o2=form.saturacion_o2.data,
            peso=form.peso.data,
            talla=form.talla.data,
            exploracion_fisica=form.exploracion_fisica.data or None,
            diagnostico=form.diagnostico.data or None,
            plan_tratamiento=form.plan_tratamiento.data or None,
            notas=form.notas.data or None,
            created_by=current_user.id,
        )
        db.session.add(encounter)
        db.session.flush()

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='CREATE',
            table_name='encounters',
            record_id=encounter.id,
            new_values={'patient': patient.nombre_completo, 'tipo': encounter.tipo},
            ip_address=request.remote_addr,
        ))
        db.session.commit()

        flash('Encuentro registrado correctamente.', 'success')
        return redirect(url_for('encounters.encounter_detail', encounter_id=encounter.id))

    return render_template('encounters/form.html', form=form, patient=patient, title='Nuevo encuentro')


@encounters_bp.route('/<encounter_id>')
@login_required
@permission_required('view_encounter')
def encounter_detail(encounter_id):
    encounter = Encounter.query.get_or_404(encounter_id)
    return render_template('encounters/detail.html', encounter=encounter)


@encounters_bp.route('/<encounter_id>/editar', methods=['GET', 'POST'])
@login_required
@permission_required('edit_encounter')
def edit_encounter(encounter_id):
    encounter = Encounter.query.get_or_404(encounter_id)
    if encounter.estado == 'cerrado':
        flash('No se puede editar un encuentro cerrado.', 'warning')
        return redirect(url_for('encounters.encounter_detail', encounter_id=encounter.id))

    form = EncounterForm(obj=encounter)

    if form.validate_on_submit():
        encounter.medico_id = form.medico_id.data or None
        encounter.fecha = form.fecha.data
        encounter.tipo = form.tipo.data
        encounter.motivo_consulta = form.motivo_consulta.data or None
        encounter.ta_sistolica = form.ta_sistolica.data
        encounter.ta_diastolica = form.ta_diastolica.data
        encounter.temperatura = form.temperatura.data
        encounter.frecuencia_cardiaca = form.frecuencia_cardiaca.data
        encounter.frecuencia_respiratoria = form.frecuencia_respiratoria.data
        encounter.saturacion_o2 = form.saturacion_o2.data
        encounter.peso = form.peso.data
        encounter.talla = form.talla.data
        encounter.exploracion_fisica = form.exploracion_fisica.data or None
        encounter.diagnostico = form.diagnostico.data or None
        encounter.plan_tratamiento = form.plan_tratamiento.data or None
        encounter.notas = form.notas.data or None
        encounter.updated_at = datetime.now(timezone.utc)

        db.session.add(AuditLog(
            user_id=current_user.id,
            action='UPDATE',
            table_name='encounters',
            record_id=encounter.id,
            new_values={'tipo': encounter.tipo, 'estado': encounter.estado},
            ip_address=request.remote_addr,
        ))
        db.session.commit()

        flash('Encuentro actualizado correctamente.', 'success')
        return redirect(url_for('encounters.encounter_detail', encounter_id=encounter.id))

    return render_template('encounters/form.html', form=form, patient=encounter.patient,
                           encounter=encounter, title='Editar encuentro')


@encounters_bp.route('/<encounter_id>/cerrar', methods=['POST'])
@login_required
@permission_required('edit_encounter')
def close_encounter(encounter_id):
    encounter = Encounter.query.get_or_404(encounter_id)
    encounter.estado = 'cerrado'
    encounter.updated_at = datetime.now(timezone.utc)

    db.session.add(AuditLog(
        user_id=current_user.id,
        action='UPDATE',
        table_name='encounters',
        record_id=encounter.id,
        new_values={'estado': 'cerrado'},
        ip_address=request.remote_addr,
    ))
    db.session.commit()

    flash('Encuentro cerrado.', 'success')
    return redirect(url_for('encounters.encounter_detail', encounter_id=encounter.id))
