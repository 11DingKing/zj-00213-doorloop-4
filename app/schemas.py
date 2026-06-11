from datetime import datetime, date
from typing import List, Optional
from pydantic import BaseModel, Field
from .models import Direction, HandoverStage, AlertType, AlertStatus, STAGE_NAME


class ChildBase(BaseModel):
    name: str
    student_id: str
    grade: Optional[str] = None
    class_name: Optional[str] = None
    school: str
    parent_name: Optional[str] = None
    parent_phone: Optional[str] = None
    village: Optional[str] = None
    stop_name: Optional[str] = None


class ChildCreate(ChildBase):
    pass


class Child(ChildBase):
    id: int
    created_at: datetime

    class Config:
        from_attributes = True


class TripBase(BaseModel):
    trip_date: date
    direction: Direction
    route_name: Optional[str] = None
    vehicle_no: Optional[str] = None
    driver_name: Optional[str] = None
    escort_name: Optional[str] = None
    planned_start_time: Optional[datetime] = None
    planned_end_time: Optional[datetime] = None
    expected_children_count: int = 0


class TripCreate(TripBase):
    pass


class Trip(TripBase):
    id: int
    is_closed: bool = False
    closed_at: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True


class ChildHandoverDetailBase(BaseModel):
    child_id: int
    is_present: bool = True
    remark: Optional[str] = None


class HandoverRecordBase(BaseModel):
    trip_id: int
    stage: HandoverStage
    handover_from: Optional[str] = None
    handover_to: Optional[str] = None
    handover_time: datetime
    expected_count: int = 0
    signature_from: Optional[str] = None
    signature_to: Optional[str] = None
    remark: Optional[str] = None
    child_details: List[ChildHandoverDetailBase] = Field(default_factory=list)


class HandoverRecordCreate(HandoverRecordBase):
    pass


class ChildHandoverDetail(ChildHandoverDetailBase):
    id: int
    record_id: int
    stage: HandoverStage
    trip_id: int
    handover_time: Optional[datetime] = None
    created_at: datetime
    child: Optional[Child] = None

    class Config:
        from_attributes = True


class HandoverRecord(HandoverRecordBase):
    id: int
    counted_children: int = 0
    count_match: bool = True
    child_ids_present: Optional[str] = None
    created_at: datetime
    details: List[ChildHandoverDetail] = Field(default_factory=list)

    class Config:
        from_attributes = True


class HandoverRecordWithStageName(HandoverRecord):
    stage_name: str = ""

    @classmethod
    def from_orm(cls, obj):
        instance = super().model_validate(obj, from_attributes=True)
        instance.stage_name = STAGE_NAME.get(obj.stage, str(obj.stage))
        return instance


class AlertBase(BaseModel):
    trip_id: int
    stage: Optional[HandoverStage] = None
    child_id: Optional[int] = None
    alert_type: AlertType
    alert_level: int = 2
    message: str
    status: AlertStatus = AlertStatus.PENDING


class AlertCreate(AlertBase):
    pass


class AlertUpdate(BaseModel):
    status: AlertStatus
    resolved_by: Optional[str] = None
    resolve_note: Optional[str] = None


class Alert(AlertBase):
    id: int
    triggered_at: datetime
    resolved_at: Optional[datetime] = None
    created_at: datetime
    child: Optional[Child] = None

    class Config:
        from_attributes = True


class TripDetail(Trip):
    records: List[HandoverRecord] = Field(default_factory=list)
    alerts: List[Alert] = Field(default_factory=list)
    stage_completion: dict = Field(default_factory=dict)
    has_disconnection: bool = False


class DailyStats(BaseModel):
    stat_date: date
    total_trips: int = 0
    completed_trips: int = 0
    disconnection_count: int = 0
    completion_rate: float = 0.0
    go_trips: int = 0
    return_trips: int = 0
    alert_count: int = 0


class ChildTracePoint(BaseModel):
    trip_id: int
    trip_date: date
    direction: Direction
    stage: HandoverStage
    stage_name: str
    handover_time: Optional[datetime] = None
    is_present: bool = False
    handover_from: Optional[str] = None
    handover_to: Optional[str] = None
    remark: Optional[str] = None


class ChildTrace(BaseModel):
    child_id: int
    child_name: str
    trace_date: date
    go_trace: List[ChildTracePoint] = Field(default_factory=list)
    return_trace: List[ChildTracePoint] = Field(default_factory=list)
    go_complete: bool = False
    return_complete: bool = False
    missing_stages: List[str] = Field(default_factory=list)


class StageProgress(BaseModel):
    stage: HandoverStage
    stage_name: str
    done: bool = False
    timeout: bool = False
    record_id: Optional[int] = None
