"""Tabla permanente mediciones_historicas con indice compuesto.

Revision ID: 20261204_historical_measurements
Revises: 20260914_telemetry_batch
"""
from alembic import op
import sqlalchemy as sa

revision = "20261204_historical_measurements"
down_revision = "20260914_telemetry_batch"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "mediciones_historicas",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("node_id", sa.String(), sa.ForeignKey("nodos.id"), nullable=False),
        sa.Column("sensor_id", sa.String(), sa.ForeignKey("sensores.id"), nullable=False),
        sa.Column("temperature", sa.Float(), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("min_threshold", sa.Float(), nullable=True),
        sa.Column("max_threshold", sa.Float(), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_mediciones_hist_node_sensor_recorded_at",
        "mediciones_historicas",
        ["node_id", "sensor_id", sa.text("recorded_at DESC")],
    )


def downgrade():
    op.drop_index("ix_mediciones_hist_node_sensor_recorded_at", table_name="mediciones_historicas")
    op.drop_table("mediciones_historicas")
