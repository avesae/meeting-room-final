"""Store the equipment installed in each meeting room."""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE room_equipment (
            resource_id bigint NOT NULL REFERENCES resources(id) ON DELETE CASCADE,
            kind varchar(32) NOT NULL,
            CONSTRAINT room_equipment_pk PRIMARY KEY (resource_id, kind),
            CONSTRAINT room_equipment_kind_check
                CHECK (kind IN ('projector', 'whiteboard', 'video_conference'))
        )
        """
    )
    op.execute("CREATE INDEX room_equipment_kind_idx ON room_equipment (kind, resource_id)")


def downgrade() -> None:
    op.execute("DROP TABLE room_equipment")
