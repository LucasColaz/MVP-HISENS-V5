"""Batch de telemetria sobre el esquema existente del prototipo.

Revision ID: 20260914_telemetry_batch
Revises: None (primera revision Alembic del proyecto)
"""
from alembic import op
import sqlalchemy as sa

revision = "20260914_telemetry_batch"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "telemetry_samples",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("device_id", sa.String(), sa.ForeignKey("nodos.id"), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("measured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("device_id", "sequence", name="uq_device_sequence"),
    )
    op.alter_column("lecturas", "sequence", existing_type=sa.Integer(), type_=sa.BigInteger(),
                    existing_nullable=False, postgresql_using="sequence::bigint")
    op.add_column("lecturas", sa.Column("sample_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key("fk_lecturas_sample_id", "lecturas", "telemetry_samples", ["sample_id"], ["id"])
    op.create_index("ix_lecturas_sample_id", "lecturas", ["sample_id"])
    op.alter_column("lecturas", "valor", existing_type=sa.Float(), nullable=True)
    # Se preservan lecturas legacy y su constraint; no se inventan adquisiciones retroactivas.


def downgrade():
    raise RuntimeError("Downgrade no disponible: reducir sequences o borrar samples perderia datos")
