"""baseline_inicial

Baseline stamp — DB ya existente al 2026-04-26.
Esta migración está VACÍA intencionalmente. El esquema fue construido
con db.create_all() + ALTER TABLE manuales en __init__.py.
A partir de aquí todos los cambios van por flask db migrate.

Tablas existentes en DB al momento del stamp: 61
Drift documentado (ignorado intencionalmente):
  - tabla 'encounters' en DB pero sin modelo activo (datos legacy)
  - columnas mant_bitacora_temperatura.lecturas_json, .fecha (deprecadas)
  - columna medicos.whatsapp (deprecada)

Revision ID: b744f34155a4
Revises:
Create Date: 2026-04-25 19:34:04.460210

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b744f34155a4'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    pass  # Baseline stamp — DB construida con db.create_all() + ALTER TABLE manuales.


def _noop():
    # Código generado por autogenerate — NO ejecutar. Solo como documentación del drift.
    op.drop_table('encounters')
    with op.batch_alter_table('agenda_cirugias', schema=None) as batch_op:
        batch_op.alter_column('id',
               existing_type=sa.VARCHAR(length=36),
               nullable=False)

    with op.batch_alter_table('cuentas', schema=None) as batch_op:
        batch_op.create_foreign_key(None, 'users', ['cobrado_por_id'], ['id'])

    with op.batch_alter_table('historias_clinicas', schema=None) as batch_op:
        batch_op.alter_column('ago_resultado_citologia',
               existing_type=sa.TEXT(),
               type_=sa.String(length=200),
               existing_nullable=True)
        batch_op.alter_column('familiar_responsable_nombre',
               existing_type=sa.TEXT(),
               type_=sa.String(length=200),
               existing_nullable=True)
        batch_op.alter_column('familiar_responsable_telefono',
               existing_type=sa.TEXT(),
               type_=sa.String(length=30),
               existing_nullable=True)
        batch_op.alter_column('firmado',
               existing_type=sa.BOOLEAN(),
               nullable=False,
               existing_server_default=sa.text('0'))
        batch_op.create_foreign_key(None, 'users', ['firmado_por_id'], ['id'])

    with op.batch_alter_table('internamientos', schema=None) as batch_op:
        batch_op.drop_constraint(None, type_='foreignkey')
        batch_op.create_foreign_key(None, 'medicos', ['medico_id'], ['id'])

    with op.batch_alter_table('mant_bitacora_calibracion', schema=None) as batch_op:
        batch_op.create_foreign_key(None, 'users', ['aprobacion_jefe_id'], ['id'])

    with op.batch_alter_table('mant_bitacora_plagas', schema=None) as batch_op:
        batch_op.create_foreign_key(None, 'users', ['aprobacion_jefe_id'], ['id'])
        batch_op.create_foreign_key(None, 'users', ['aprobacion_rs_id'], ['id'])

    with op.batch_alter_table('mant_bitacora_temperatura', schema=None) as batch_op:
        batch_op.create_foreign_key(None, 'users', ['aprobacion_rs_id'], ['id'])
        batch_op.create_foreign_key(None, 'users', ['aprobacion_jefe_id'], ['id'])
        batch_op.drop_column('lecturas_json')
        batch_op.drop_column('fecha')

    with op.batch_alter_table('mant_cloracion', schema=None) as batch_op:
        batch_op.alter_column('s1_algibe1',
               existing_type=sa.FLOAT(),
               type_=sa.Integer(),
               existing_nullable=True)
        batch_op.alter_column('s2_algibe2',
               existing_type=sa.FLOAT(),
               type_=sa.Integer(),
               existing_nullable=True)

    with op.batch_alter_table('mant_planes', schema=None) as batch_op:
        batch_op.alter_column('tipo',
               existing_type=sa.VARCHAR(length=20),
               nullable=False,
               existing_server_default=sa.text("'preventivo'"))

    with op.batch_alter_table('medicos', schema=None) as batch_op:
        batch_op.create_unique_constraint(None, ['user_id'])
        batch_op.drop_column('whatsapp')

    with op.batch_alter_table('notas_egreso', schema=None) as batch_op:
        batch_op.alter_column('firmado',
               existing_type=sa.BOOLEAN(),
               nullable=False,
               existing_server_default=sa.text('0'))
        batch_op.create_foreign_key(None, 'users', ['firmado_por_id'], ['id'])

    with op.batch_alter_table('notas_evolucion', schema=None) as batch_op:
        batch_op.alter_column('firmado',
               existing_type=sa.BOOLEAN(),
               nullable=False,
               existing_server_default=sa.text('0'))
        batch_op.create_foreign_key(None, 'users', ['firmado_por_id'], ['id'])

    with op.batch_alter_table('notas_ingreso', schema=None) as batch_op:
        batch_op.alter_column('firmado',
               existing_type=sa.BOOLEAN(),
               nullable=False,
               existing_server_default=sa.text('0'))
        batch_op.create_foreign_key(None, 'users', ['firmado_por_id'], ['id'])

    with op.batch_alter_table('notas_postquirurgicas', schema=None) as batch_op:
        batch_op.alter_column('diuresis',
               existing_type=sa.TEXT(),
               type_=sa.String(length=50),
               existing_nullable=True)
        batch_op.alter_column('transfusiones',
               existing_type=sa.TEXT(),
               type_=sa.String(length=200),
               existing_nullable=True)
        batch_op.alter_column('reporte_gasas',
               existing_type=sa.TEXT(),
               type_=sa.String(length=200),
               existing_nullable=True)
        batch_op.alter_column('nombre_circulante',
               existing_type=sa.TEXT(),
               type_=sa.String(length=200),
               existing_nullable=True)
        batch_op.alter_column('pronostico',
               existing_type=sa.TEXT(),
               type_=sa.String(length=200),
               existing_nullable=True)
        batch_op.alter_column('firmado',
               existing_type=sa.BOOLEAN(),
               nullable=False,
               existing_server_default=sa.text('0'))
        batch_op.create_foreign_key(None, 'users', ['firmado_por_id'], ['id'])

    with op.batch_alter_table('notas_preanestesicas', schema=None) as batch_op:
        batch_op.alter_column('anp_tabaquismo',
               existing_type=sa.TEXT(),
               type_=sa.String(length=3),
               existing_nullable=True)
        batch_op.alter_column('anp_alcoholismo',
               existing_type=sa.TEXT(),
               type_=sa.String(length=3),
               existing_nullable=True)
        batch_op.alter_column('anp_farmacodependencia',
               existing_type=sa.TEXT(),
               type_=sa.String(length=3),
               existing_nullable=True)
        batch_op.alter_column('anp_transfusiones',
               existing_type=sa.TEXT(),
               type_=sa.String(length=3),
               existing_nullable=True)
        batch_op.alter_column('app_cardiopatia',
               existing_type=sa.TEXT(),
               type_=sa.String(length=3),
               existing_nullable=True)
        batch_op.alter_column('app_cardiopatia_cual',
               existing_type=sa.TEXT(),
               type_=sa.String(length=200),
               existing_nullable=True)
        batch_op.alter_column('app_diabetes',
               existing_type=sa.TEXT(),
               type_=sa.String(length=3),
               existing_nullable=True)
        batch_op.alter_column('app_diabetes_cual',
               existing_type=sa.TEXT(),
               type_=sa.String(length=200),
               existing_nullable=True)
        batch_op.alter_column('app_hepatopatia',
               existing_type=sa.TEXT(),
               type_=sa.String(length=3),
               existing_nullable=True)
        batch_op.alter_column('app_hepatopatia_cual',
               existing_type=sa.TEXT(),
               type_=sa.String(length=200),
               existing_nullable=True)
        batch_op.alter_column('app_has',
               existing_type=sa.TEXT(),
               type_=sa.String(length=3),
               existing_nullable=True)
        batch_op.alter_column('app_has_cual',
               existing_type=sa.TEXT(),
               type_=sa.String(length=200),
               existing_nullable=True)
        batch_op.alter_column('app_convulsiones',
               existing_type=sa.TEXT(),
               type_=sa.String(length=3),
               existing_nullable=True)
        batch_op.alter_column('app_convulsiones_cual',
               existing_type=sa.TEXT(),
               type_=sa.String(length=200),
               existing_nullable=True)
        batch_op.alter_column('app_asma',
               existing_type=sa.TEXT(),
               type_=sa.String(length=3),
               existing_nullable=True)
        batch_op.alter_column('app_asma_cual',
               existing_type=sa.TEXT(),
               type_=sa.String(length=200),
               existing_nullable=True)
        batch_op.alter_column('app_paralisis',
               existing_type=sa.TEXT(),
               type_=sa.String(length=3),
               existing_nullable=True)
        batch_op.alter_column('app_paralisis_cual',
               existing_type=sa.TEXT(),
               type_=sa.String(length=200),
               existing_nullable=True)
        batch_op.alter_column('cirugia_previa',
               existing_type=sa.TEXT(),
               type_=sa.String(length=3),
               existing_nullable=True)
        batch_op.alter_column('cirugia_previa_fecha',
               existing_type=sa.TEXT(),
               type_=sa.String(length=20),
               existing_nullable=True)
        batch_op.alter_column('cirugia_previa_comp',
               existing_type=sa.TEXT(),
               type_=sa.String(length=200),
               existing_nullable=True)
        batch_op.alter_column('marcapasos',
               existing_type=sa.TEXT(),
               type_=sa.String(length=3),
               existing_nullable=True)
        batch_op.alter_column('lentes_contacto',
               existing_type=sa.TEXT(),
               type_=sa.String(length=3),
               existing_nullable=True)
        batch_op.alter_column('conciencia',
               existing_type=sa.TEXT(),
               type_=sa.String(length=100),
               existing_nullable=True)
        batch_op.alter_column('ef_cuello',
               existing_type=sa.TEXT(),
               type_=sa.String(length=200),
               existing_nullable=True)
        batch_op.alter_column('ef_torax_pa',
               existing_type=sa.TEXT(),
               type_=sa.String(length=200),
               existing_nullable=True)
        batch_op.alter_column('ef_abdomen',
               existing_type=sa.TEXT(),
               type_=sa.String(length=200),
               existing_nullable=True)
        batch_op.alter_column('ef_extremidades',
               existing_type=sa.TEXT(),
               type_=sa.String(length=200),
               existing_nullable=True)
        batch_op.alter_column('firmado',
               existing_type=sa.BOOLEAN(),
               nullable=False,
               existing_server_default=sa.text('0'))
        batch_op.create_foreign_key(None, 'users', ['firmado_por_id'], ['id'])

    with op.batch_alter_table('notas_prequirurgicas', schema=None) as batch_op:
        batch_op.alter_column('fecha_cirugia',
               existing_type=sa.TEXT(),
               type_=sa.String(length=20),
               existing_nullable=True)
        batch_op.alter_column('firmado',
               existing_type=sa.BOOLEAN(),
               nullable=False,
               existing_server_default=sa.text('0'))
        batch_op.create_foreign_key(None, 'users', ['firmado_por_id'], ['id'])

    with op.batch_alter_table('ordenes_medicas', schema=None) as batch_op:
        batch_op.alter_column('firmado',
               existing_type=sa.BOOLEAN(),
               nullable=False,
               existing_server_default=sa.text('0'))
        batch_op.create_foreign_key(None, 'users', ['firmado_por_id'], ['id'])

    with op.batch_alter_table('solicitudes_medicamento', schema=None) as batch_op:
        batch_op.create_foreign_key(None, 'productos', ['producto_id'], ['id'])

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.alter_column('email',
               existing_type=sa.VARCHAR(length=120),
               nullable=True)
        batch_op.alter_column('cedula_profesional',
               existing_type=sa.VARCHAR(length=30),
               type_=sa.String(length=50),
               existing_nullable=True)

    # ### end Alembic commands ###


def downgrade():
    pass  # No hay downgrade para el baseline.


def _noop_down():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.alter_column('cedula_profesional',
               existing_type=sa.String(length=50),
               type_=sa.VARCHAR(length=30),
               existing_nullable=True)
        batch_op.alter_column('email',
               existing_type=sa.VARCHAR(length=120),
               nullable=False)

    with op.batch_alter_table('solicitudes_medicamento', schema=None) as batch_op:
        batch_op.drop_constraint(None, type_='foreignkey')

    with op.batch_alter_table('ordenes_medicas', schema=None) as batch_op:
        batch_op.drop_constraint(None, type_='foreignkey')
        batch_op.alter_column('firmado',
               existing_type=sa.BOOLEAN(),
               nullable=True,
               existing_server_default=sa.text('0'))

    with op.batch_alter_table('notas_prequirurgicas', schema=None) as batch_op:
        batch_op.drop_constraint(None, type_='foreignkey')
        batch_op.alter_column('firmado',
               existing_type=sa.BOOLEAN(),
               nullable=True,
               existing_server_default=sa.text('0'))
        batch_op.alter_column('fecha_cirugia',
               existing_type=sa.String(length=20),
               type_=sa.TEXT(),
               existing_nullable=True)

    with op.batch_alter_table('notas_preanestesicas', schema=None) as batch_op:
        batch_op.drop_constraint(None, type_='foreignkey')
        batch_op.alter_column('firmado',
               existing_type=sa.BOOLEAN(),
               nullable=True,
               existing_server_default=sa.text('0'))
        batch_op.alter_column('ef_extremidades',
               existing_type=sa.String(length=200),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('ef_abdomen',
               existing_type=sa.String(length=200),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('ef_torax_pa',
               existing_type=sa.String(length=200),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('ef_cuello',
               existing_type=sa.String(length=200),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('conciencia',
               existing_type=sa.String(length=100),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('lentes_contacto',
               existing_type=sa.String(length=3),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('marcapasos',
               existing_type=sa.String(length=3),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('cirugia_previa_comp',
               existing_type=sa.String(length=200),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('cirugia_previa_fecha',
               existing_type=sa.String(length=20),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('cirugia_previa',
               existing_type=sa.String(length=3),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('app_paralisis_cual',
               existing_type=sa.String(length=200),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('app_paralisis',
               existing_type=sa.String(length=3),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('app_asma_cual',
               existing_type=sa.String(length=200),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('app_asma',
               existing_type=sa.String(length=3),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('app_convulsiones_cual',
               existing_type=sa.String(length=200),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('app_convulsiones',
               existing_type=sa.String(length=3),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('app_has_cual',
               existing_type=sa.String(length=200),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('app_has',
               existing_type=sa.String(length=3),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('app_hepatopatia_cual',
               existing_type=sa.String(length=200),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('app_hepatopatia',
               existing_type=sa.String(length=3),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('app_diabetes_cual',
               existing_type=sa.String(length=200),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('app_diabetes',
               existing_type=sa.String(length=3),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('app_cardiopatia_cual',
               existing_type=sa.String(length=200),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('app_cardiopatia',
               existing_type=sa.String(length=3),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('anp_transfusiones',
               existing_type=sa.String(length=3),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('anp_farmacodependencia',
               existing_type=sa.String(length=3),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('anp_alcoholismo',
               existing_type=sa.String(length=3),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('anp_tabaquismo',
               existing_type=sa.String(length=3),
               type_=sa.TEXT(),
               existing_nullable=True)

    with op.batch_alter_table('notas_postquirurgicas', schema=None) as batch_op:
        batch_op.drop_constraint(None, type_='foreignkey')
        batch_op.alter_column('firmado',
               existing_type=sa.BOOLEAN(),
               nullable=True,
               existing_server_default=sa.text('0'))
        batch_op.alter_column('pronostico',
               existing_type=sa.String(length=200),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('nombre_circulante',
               existing_type=sa.String(length=200),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('reporte_gasas',
               existing_type=sa.String(length=200),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('transfusiones',
               existing_type=sa.String(length=200),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('diuresis',
               existing_type=sa.String(length=50),
               type_=sa.TEXT(),
               existing_nullable=True)

    with op.batch_alter_table('notas_ingreso', schema=None) as batch_op:
        batch_op.drop_constraint(None, type_='foreignkey')
        batch_op.alter_column('firmado',
               existing_type=sa.BOOLEAN(),
               nullable=True,
               existing_server_default=sa.text('0'))

    with op.batch_alter_table('notas_evolucion', schema=None) as batch_op:
        batch_op.drop_constraint(None, type_='foreignkey')
        batch_op.alter_column('firmado',
               existing_type=sa.BOOLEAN(),
               nullable=True,
               existing_server_default=sa.text('0'))

    with op.batch_alter_table('notas_egreso', schema=None) as batch_op:
        batch_op.drop_constraint(None, type_='foreignkey')
        batch_op.alter_column('firmado',
               existing_type=sa.BOOLEAN(),
               nullable=True,
               existing_server_default=sa.text('0'))

    with op.batch_alter_table('medicos', schema=None) as batch_op:
        batch_op.add_column(sa.Column('whatsapp', sa.VARCHAR(length=20), nullable=True))
        batch_op.drop_constraint(None, type_='unique')

    with op.batch_alter_table('mant_planes', schema=None) as batch_op:
        batch_op.alter_column('tipo',
               existing_type=sa.VARCHAR(length=20),
               nullable=True,
               existing_server_default=sa.text("'preventivo'"))

    with op.batch_alter_table('mant_cloracion', schema=None) as batch_op:
        batch_op.alter_column('s2_algibe2',
               existing_type=sa.Integer(),
               type_=sa.FLOAT(),
               existing_nullable=True)
        batch_op.alter_column('s1_algibe1',
               existing_type=sa.Integer(),
               type_=sa.FLOAT(),
               existing_nullable=True)

    with op.batch_alter_table('mant_bitacora_temperatura', schema=None) as batch_op:
        batch_op.add_column(sa.Column('fecha', sa.DATE(), nullable=False))
        batch_op.add_column(sa.Column('lecturas_json', sa.TEXT(), nullable=True))
        batch_op.drop_constraint(None, type_='foreignkey')
        batch_op.drop_constraint(None, type_='foreignkey')

    with op.batch_alter_table('mant_bitacora_plagas', schema=None) as batch_op:
        batch_op.drop_constraint(None, type_='foreignkey')
        batch_op.drop_constraint(None, type_='foreignkey')

    with op.batch_alter_table('mant_bitacora_calibracion', schema=None) as batch_op:
        batch_op.drop_constraint(None, type_='foreignkey')

    with op.batch_alter_table('internamientos', schema=None) as batch_op:
        batch_op.drop_constraint(None, type_='foreignkey')
        batch_op.create_foreign_key(None, 'users', ['medico_id'], ['id'])

    with op.batch_alter_table('historias_clinicas', schema=None) as batch_op:
        batch_op.drop_constraint(None, type_='foreignkey')
        batch_op.alter_column('firmado',
               existing_type=sa.BOOLEAN(),
               nullable=True,
               existing_server_default=sa.text('0'))
        batch_op.alter_column('familiar_responsable_telefono',
               existing_type=sa.String(length=30),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('familiar_responsable_nombre',
               existing_type=sa.String(length=200),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('ago_resultado_citologia',
               existing_type=sa.String(length=200),
               type_=sa.TEXT(),
               existing_nullable=True)

    with op.batch_alter_table('cuentas', schema=None) as batch_op:
        batch_op.drop_constraint(None, type_='foreignkey')

    with op.batch_alter_table('agenda_cirugias', schema=None) as batch_op:
        batch_op.alter_column('id',
               existing_type=sa.VARCHAR(length=36),
               nullable=True)

    op.create_table('encounters',
    sa.Column('id', sa.VARCHAR(length=36), nullable=False),
    sa.Column('patient_id', sa.VARCHAR(length=36), nullable=False),
    sa.Column('medico_id', sa.VARCHAR(length=36), nullable=True),
    sa.Column('fecha', sa.DATETIME(), nullable=False),
    sa.Column('tipo', sa.VARCHAR(length=20), nullable=False),
    sa.Column('motivo_consulta', sa.TEXT(), nullable=True),
    sa.Column('ta_sistolica', sa.INTEGER(), nullable=True),
    sa.Column('ta_diastolica', sa.INTEGER(), nullable=True),
    sa.Column('temperatura', sa.FLOAT(), nullable=True),
    sa.Column('frecuencia_cardiaca', sa.INTEGER(), nullable=True),
    sa.Column('frecuencia_respiratoria', sa.INTEGER(), nullable=True),
    sa.Column('saturacion_o2', sa.INTEGER(), nullable=True),
    sa.Column('peso', sa.FLOAT(), nullable=True),
    sa.Column('talla', sa.FLOAT(), nullable=True),
    sa.Column('exploracion_fisica', sa.TEXT(), nullable=True),
    sa.Column('diagnostico', sa.TEXT(), nullable=True),
    sa.Column('plan_tratamiento', sa.TEXT(), nullable=True),
    sa.Column('notas', sa.TEXT(), nullable=True),
    sa.Column('estado', sa.VARCHAR(length=10), nullable=False),
    sa.Column('created_by', sa.VARCHAR(length=36), nullable=True),
    sa.Column('created_at', sa.DATETIME(), nullable=True),
    sa.Column('updated_at', sa.DATETIME(), nullable=True),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
    sa.ForeignKeyConstraint(['medico_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    # ### end Alembic commands ###
