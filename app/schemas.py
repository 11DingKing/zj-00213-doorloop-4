from datetime import datetime, date
from typing import List, Optional
from pydantic import BaseModel, Field
from .models import (
    Direction, HandoverStage, AlertType, AlertStatus, STAGE_NAME,
    AccountabilityStatus, DisconnectionType, ACCOUNTABILITY_STATUS_NAME, DISCONNECTION_TYPE_NAME,
)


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
    ever_disconnection_count: int = 0
    in_progress_count: int = 0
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


class AccountabilityRecordBase(BaseModel):
    trip_id: int
    alert_id: Optional[int] = None
    from_stage: Optional[HandoverStage] = None
    to_stage: HandoverStage
    child_id: Optional[int] = None
    disconnection_type: DisconnectionType
    responsible_person: str
    stop_name: Optional[str] = None
    route_name: Optional[str] = None
    vehicle_no: Optional[str] = None
    description: str


class AccountabilityRecordCreate(AccountabilityRecordBase):
    pass


class AccountabilityRecordSubmit(BaseModel):
    situation_explanation: str
    rectification_measures: str


class AccountabilityRecordReview(BaseModel):
    passed: bool
    reviewer: str
    review_comment: Optional[str] = None


class AccountabilityRecord(AccountabilityRecordBase):
    id: int
    status: AccountabilityStatus
    situation_explanation: Optional[str] = None
    rectification_measures: Optional[str] = None
    submitted_at: Optional[datetime] = None
    reviewer: Optional[str] = None
    review_comment: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    created_at: datetime
    child: Optional[Child] = None

    class Config:
        from_attributes = True


class AccountabilityRecordWithNames(AccountabilityRecord):
    status_name: str = ""
    disconnection_type_name: str = ""
    from_stage_name: str = ""
    to_stage_name: str = ""

    @classmethod
    def from_orm(cls, obj):
        instance = super().model_validate(obj, from_attributes=True)
        instance.status_name = ACCOUNTABILITY_STATUS_NAME.get(obj.status, str(obj.status))
        instance.disconnection_type_name = DISCONNECTION_TYPE_NAME.get(obj.disconnection_type, str(obj.disconnection_type))
        if obj.from_stage:
            instance.from_stage_name = STAGE_NAME.get(obj.from_stage, str(obj.from_stage))
        instance.to_stage_name = STAGE_NAME.get(obj.to_stage, str(obj.to_stage))
        return instance


class PersonStats(BaseModel):
    person_name: str
    total_count: int = 0
    pending_submission: int = 0
    pending_review: int = 0
    closed: int = 0
    rejected: int = 0
    child_missing_count: int = 0
    count_mismatch_count: int = 0
    stage_timeout_count: int = 0


class StopStats(BaseModel):
    stop_name: str
    total_count: int = 0
    child_missing_count: int = 0
    count_mismatch_count: int = 0
    stage_timeout_count: int = 0
    responsible_persons: List[str] = Field(default_factory=list)


class DisconnectionStats(BaseModel):
    start_date: date
    end_date: date
    total_records: int = 0
    pending_submission: int = 0
    pending_review: int = 0
    closed: int = 0
    rejected: int = 0
    by_person: List[PersonStats] = Field(default_factory=list)
    by_stop: List[StopStats] = Field(default_factory=list)
    by_type: dict = Field(default_factory=dict)
