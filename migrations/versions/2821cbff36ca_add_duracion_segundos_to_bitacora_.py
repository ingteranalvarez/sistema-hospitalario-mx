"""add duracion_segundos to bitacora_registros and bitacora_hab_registros

Revision ID: 2821cbff36ca
Revises: 801e2f6507d1
Create Date: 2026-05-04 15:14:02.429200

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '2821cbff36ca'
down_revision = '801e2f6507d1'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('bitacora_hab_registros', schema=None) as batch_op:
        batch_op.add_column(sa.Column('duracion_segundos', sa.Integer(), nullable=True))

    with op.batch_alter_table('bitacora_registros', schema=None) as batch_op:
        batch_op.add_column(sa.Column('duracion_segundos', sa.Integer(), nullable=True))


def downgrade():
    with op.batch_alter_table('bitacora_registros', schema=None) as batch_op:
        batch_op.drop_column('duracion_segundos')

    with op.batch_alter_table('bitacora_hab_registros', schema=None) as batch_op:
        batch_op.drop_column('duracion_segundos')
