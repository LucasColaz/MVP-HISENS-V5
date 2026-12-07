"""Desacoplamiento de nodos/hardware, pending_devices y auditoria node_events.

Revision ID: 20261207_node_lifecycle
Revises: 20261204_historical_measurements
"""
from alembic import op
import sqlalchemy as sa

revision = "20261207_node_lifecycle"
down_revision = "20261204_historical_measurements"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("nodos", sa.Column("nombre_equipo", sa.String(), nullable=True))
    op.add_column("nodos", sa.Column("mac_address", sa.String(), nullable=True))
    op.add_column("nodos", sa.Column("hardware_id", sa.String(), nullable=True))
    op.add_column("nodos", sa.Column("min_threshold", sa.Float(), nullable=True))
    op.add_column("nodos", sa.Column("max_threshold", sa.Float(), nullable=True))
    op.add_column(
        "nodos",
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
    )
    op.add_column("nodos", sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True))

    op.create_index("ix_nodos_mac_address", "nodos", ["mac_address"], unique=True)
    op.create_index("ix_nodos_hardware_id", "nodos", ["hardware_id"], unique=True)

    op.execute("UPDATE nodos SET is_active = FALSE WHERE estado IN ('DISABLED', 'RETIRED')")
    op.drop_constraint("ck_nodo_estado", "nodos", type_="check")
    op.create_check_constraint(
        "ck_nodo_estado",
        "nodos",
        "estado IN ('PENDING', 'ACTIVE', 'DISABLED', 'RETIRED')",
    )

    op.create_table(
        "pending_devices",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("mac_address", sa.String(), nullable=False),
        sa.Column("hardware_id", sa.String(), nullable=True),
        sa.Column("ip_address", sa.String(), nullable=True),
        sa.Column("firmware_version", sa.String(), nullable=True),
        sa.Column("last_reading", sa.Text(), nullable=True),
        sa.Column("last_temperature", sa.Float(), nullable=True),
        sa.Column("rssi", sa.Integer(), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_pending_devices_mac_address", "pending_devices", ["mac_address"], unique=True)
    op.create_index("ix_pending_devices_hardware_id", "pending_devices", ["hardware_id"])

    op.create_table(
        "node_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("username", sa.String(), nullable=False),
        sa.Column("node_id", sa.String(), sa.ForeignKey("nodos.id"), nullable=False),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("detail", sa.String(), nullable=False),
        sa.Column("reason", sa.String(), nullable=True),
        sa.Column("old_mac_address", sa.String(), nullable=True),
        sa.Column("new_mac_address", sa.String(), nullable=True),
    )
    op.create_index(
        "ix_node_events_node_id_created_at",
        "node_events",
        ["node_id", sa.text("created_at DESC")],
    )
    op.create_index("ix_node_events_event_type", "node_events", ["event_type"])


def downgrade():
    op.drop_index("ix_node_events_event_type", table_name="node_events")
    op.drop_index("ix_node_events_node_id_created_at", table_name="node_events")
    op.drop_table("node_events")

    op.drop_index("ix_pending_devices_hardware_id", table_name="pending_devices")
    op.drop_index("ix_pending_devices_mac_address", table_name="pending_devices")
    op.drop_table("pending_devices")

    op.drop_constraint("ck_nodo_estado", "nodos", type_="check")
    op.execute("UPDATE nodos SET estado = 'DISABLED' WHERE estado = 'RETIRED'")
    op.create_check_constraint(
        "ck_nodo_estado",
        "nodos",
        "estado IN ('PENDING', 'ACTIVE', 'DISABLED')",
    )

    op.drop_index("ix_nodos_hardware_id", table_name="nodos")
    op.drop_index("ix_nodos_mac_address", table_name="nodos")
    op.drop_column("nodos", "retired_at")
    op.drop_column("nodos", "is_active")
    op.drop_column("nodos", "max_threshold")
    op.drop_column("nodos", "min_threshold")
    op.drop_column("nodos", "hardware_id")
    op.drop_column("nodos", "mac_address")
    op.drop_column("nodos", "nombre_equipo")
