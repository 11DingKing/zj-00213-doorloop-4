import enum
from datetime import datetime, date
from sqlalchemy import Column, Integer, String, DateTime, Date, ForeignKey, Enum, Boolean, Text, Float
from sqlalchemy.orm import relationship
from .database import Base


class Direction(str, enum.Enum):
    GO = "go"
    RETURN = "return"


class HandoverStage(str, enum.Enum):
    PARENT_HANDOVER = "parent_handover"
    BOARDING_CHECK = "boarding_check"
    SCHOOL_HANDOVER = "school_handover"
    SCHOOL_PICKUP = "school_pickup"
    ALIGHTING_CHECK = "alighting_check"
    PARENT_PICKUP = "parent_pickup"


STAGE_ORDER = {
    Direction.GO: [
        HandoverStage.PARENT_HANDOVER,
        HandoverStage.BOARDING_CHECK,
        HandoverStage.SCHOOL_HANDOVER,
    ],
    Direction.RETURN: [
        HandoverStage.SCHOOL_PICKUP,
        HandoverStage.ALIGHTING_CHECK,
        HandoverStage.PARENT_PICKUP,
    ],
}

STAGE_NAME = {
    HandoverStage.PARENT_HANDOVER: "家长交娃",
    HandoverStage.BOARDING_CHECK: "上车点名",
    HandoverStage.SCHOOL_HANDOVER: "到校移交",
    HandoverStage.SCHOOL_PICKUP: "校门接娃",
    HandoverStage.ALIGHTING_CHECK: "下车点名",
    HandoverStage.PARENT_PICKUP: "家长接回",
}

STAGE_TIMEOUT_MINUTES = {
    HandoverStage.PARENT_HANDOVER: 45,
    HandoverStage.BOARDING_CHECK: 60,
    HandoverStage.SCHOOL_HANDOVER: 30,
    HandoverStage.SCHOOL_PICKUP: 60,
    HandoverStage.ALIGHTING_CHECK: 30,
    HandoverStage.PARENT_PICKUP: 45,
}


class AlertType(str, enum.Enum):
    STAGE_TIMEOUT = "stage_timeout"
    COUNT_MISMATCH = "count_mismatch"
    CHILD_MISSING = "child_missing"


class AlertStatus(str, enum.Enum):
    PENDING = "pending"
    RESOLVED = "resolved"
    IGNORED = "ignored"


class Child(Base):
    __tablename__ = "children"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(50), nullable=False, index=True)
    student_id = Column(String(50), unique=True, nullable=False, index=True)
    grade = Column(String(20))
    class_name = Column(String(20))
    school = Column(String(100), nullable=False)
    parent_name = Column(String(50))
    parent_phone = Column(String(20))
    village = Column(String(100))
    stop_name = Column(String(100))
    created_at = Column(DateTime, default=datetime.now)


class Trip(Base):
    __tablename__ = "trips"

    id = Column(Integer, primary_key=True, index=True)
    trip_date = Column(Date, nullable=False, index=True)
    direction = Column(Enum(Direction), nullable=False, index=True)
    route_name = Column(String(100))
    vehicle_no = Column(String(50))
    driver_name = Column(String(50))
    escort_name = Column(String(50))
    planned_start_time = Column(DateTime)
    planned_end_time = Column(DateTime)
    expected_children_count = Column(Integer, default=0)
    is_closed = Column(Boolean, default=False)
    closed_at = Column(DateTime)
    created_at = Column(DateTime, default=datetime.now)

    records = relationship("HandoverRecord", back_populates="trip")
    alerts = relationship("Alert", back_populates="trip")


class HandoverRecord(Base):
    __tablename__ = "handover_records"

    id = Column(Integer, primary_key=True, index=True)
    trip_id = Column(Integer, ForeignKey("trips.id"), nullable=False, index=True)
    stage = Column(Enum(HandoverStage), nullable=False, index=True)
    handover_from = Column(String(100))
    handover_to = Column(String(100))
    handover_time = Column(DateTime, nullable=False)
    counted_children = Column(Integer, default=0)
    expected_count = Column(Integer, default=0)
    count_match = Column(Boolean, default=True)
    child_ids_present = Column(Text)
    signature_from = Column(String(200))
    signature_to = Column(String(200))
    remark = Column(Text)
    created_at = Column(DateTime, default=datetime.now)

    trip = relationship("Trip", back_populates="records")
    details = relationship("ChildHandoverDetail", back_populates="record")


class ChildHandoverDetail(Base):
    __tablename__ = "child_handover_details"

    id = Column(Integer, primary_key=True, index=True)
    record_id = Column(Integer, ForeignKey("handover_records.id"), nullable=False, index=True)
    child_id = Column(Integer, ForeignKey("children.id"), nullable=False, index=True)
    stage = Column(Enum(HandoverStage), nullable=False, index=True)
    trip_id = Column(Integer, ForeignKey("trips.id"), nullable=False, index=True)
    is_present = Column(Boolean, default=True)
    handover_time = Column(DateTime)
    remark = Column(String(500))
    created_at = Column(DateTime, default=datetime.now)

    record = relationship("HandoverRecord", back_populates="details")
    child = relationship("Child")


class Alert(Base):
    __tablename__ = "alerts"

    id = Column(Integer, primary_key=True, index=True)
    trip_id = Column(Integer, ForeignKey("trips.id"), nullable=False, index=True)
    stage = Column(Enum(HandoverStage), index=True)
    child_id = Column(Integer, ForeignKey("children.id"), index=True)
    alert_type = Column(Enum(AlertType), nullable=False)
    alert_level = Column(Integer, default=2)
    message = Column(Text, nullable=False)
    status = Column(Enum(AlertStatus), default=AlertStatus.PENDING)
    triggered_at = Column(DateTime, default=datetime.now)
    resolved_at = Column(DateTime)
    resolved_by = Column(String(100))
    resolve_note = Column(Text)
    created_at = Column(DateTime, default=datetime.now)

    trip = relationship("Trip", back_populates="alerts")
    child = relationship("Child")
