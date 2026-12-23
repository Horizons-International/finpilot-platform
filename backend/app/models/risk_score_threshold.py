import uuid
from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Enum,
    Index,
    Integer,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.utils.enums import CustomerRiskLevel


class RiskScoreThreshold(Base):
    __tablename__ = "risk_score_thresholds"

    # Thresholds are "tenant-or-global": global defaults live in rows with
    # tenant_id IS NULL, tenant overrides in rows with tenant_id = tenant.
    # Opt out of the automatic tenant filter so both sets are readable.
    # The service layer filters explicitly.
    __tenant_filter_exempt__ = True

    __table_args__ = (
        Index(
            "uq_risk_score_thresholds_global_level",
            "risk_level",
            unique=True,
            postgresql_where=text("tenant_id IS NULL"),
        ),
        Index(
            "uq_risk_score_thresholds_tenant_level",
            "tenant_id",
            "risk_level",
            unique=True,
            postgresql_where=text("tenant_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    tenant_id = Column(
        PostgreSQLUUID(as_uuid=True),
        nullable=True,
        index=True,
    )

    risk_level: Mapped[CustomerRiskLevel] = mapped_column(
        Enum(
            CustomerRiskLevel,
            name="customer_risk_level",
            create_type=False,
        ),
        nullable=False,
        index=True,
    )

    min_score: Mapped[int] = mapped_column(Integer, nullable=False)
    max_score: Mapped[int] = mapped_column(Integer, nullable=False)

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
