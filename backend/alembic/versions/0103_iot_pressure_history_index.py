"""Index bounded physical pressure history queries."""

from alembic import op

revision = "0103"
down_revision = "0102"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX ix_iot_pressure_history ON iot_wheel_measurement "
        "(tenant_id, site_id, sensor_id, measured_at DESC, measurement_id) "
        "WHERE source_kind = 'PHYSICAL' AND pressure_kpa IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX ix_iot_pressure_history")
