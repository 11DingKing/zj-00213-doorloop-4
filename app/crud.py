import json
from datetime import datetime, date, timedelta
from typing import List, Optional, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import and_, func

from .models import (
    Child, Trip, HandoverRecord, ChildHandoverDetail, Alert, AccountabilityRecord,
    Direction, HandoverStage, AlertType, AlertStatus,
    AccountabilityStatus, DisconnectionType,
    STAGE_ORDER, STAGE_NAME, STAGE_TIMEOUT_MINUTES,
)
from . import schemas


def get_child(db: Session, child_id: int) -> Optional[Child]:
    return db.query(Child).filter(Child.id == child_id).first()


def get_child_by_student_id(db: Session, student_id: str) -> Optional[Child]:
    return db.query(Child).filter(Child.student_id == student_id).first()


def list_children(db: Session, skip: int = 0, limit: int = 100) -> List[Child]:
    return db.query(Child).offset(skip).limit(limit).all()


def create_child(db: Session, obj_in: schemas.ChildCreate) -> Child:
    db_obj = Child(**obj_in.model_dump())
    db.add(db_obj)
    db.commit()
    db.refresh(db_obj)
    return db_obj


def get_trip(db: Session, trip_id: int) -> Optional[Trip]:
    return db.query(Trip).filter(Trip.id == trip_id).first()


def list_trips(
    db: Session,
    trip_date: Optional[date] = None,
    direction: Optional[Direction] = None,
    skip: int = 0,
    limit: int = 100,
) -> List[Trip]:
    _check_all_active_timeouts(db)
    query = db.query(Trip)
    if trip_date:
        query = query.filter(Trip.trip_date == trip_date)
    if direction:
        query = query.filter(Trip.direction == direction)
    return query.order_by(Trip.trip_date.desc(), Trip.created_at.desc()).offset(skip).limit(limit).all()


def create_trip(db: Session, obj_in: schemas.TripCreate) -> Trip:
    db_obj = Trip(**obj_in.model_dump())
    db.add(db_obj)
    db.commit()
    db.refresh(db_obj)
    return db_obj


def get_record_by_trip_and_stage(db: Session, trip_id: int, stage: HandoverStage) -> Optional[HandoverRecord]:
    return (
        db.query(HandoverRecord)
        .filter(and_(HandoverRecord.trip_id == trip_id, HandoverRecord.stage == stage))
        .first()
    )


def list_records_by_trip(db: Session, trip_id: int) -> List[HandoverRecord]:
    return (
        db.query(HandoverRecord)
        .filter(HandoverRecord.trip_id == trip_id)
        .order_by(HandoverRecord.handover_time.asc())
        .all()
    )


def _get_previous_stage(direction: Direction, stage: HandoverStage) -> Optional[HandoverStage]:
    order = STAGE_ORDER[direction]
    try:
        idx = order.index(stage)
        return order[idx - 1] if idx > 0 else None
    except ValueError:
        return None


def _validate_stage_order(db: Session, trip: Trip, stage: HandoverStage) -> Tuple[bool, str]:
    order = STAGE_ORDER[trip.direction]
    if stage not in order:
        return False, f"阶段 {stage} 不属于 {trip.direction.value} 行程"

    current_idx = order.index(stage)
    for i in range(current_idx):
        prev_stage = order[i]
        prev_record = get_record_by_trip_and_stage(db, trip.id, prev_stage)
        if not prev_record:
            return False, f"请先完成【{STAGE_NAME[prev_stage]}】阶段的交接，再进行【{STAGE_NAME[stage]}】"

    existing = get_record_by_trip_and_stage(db, trip.id, stage)
    if existing:
        return False, f"【{STAGE_NAME[stage]}】阶段已完成交接，不可重复提交"

    return True, ""


def _check_stage_consistency(db: Session, trip: Trip, record: HandoverRecord):
    order = STAGE_ORDER[trip.direction]
    current_idx = order.index(record.stage)

    if current_idx > 0:
        prev_stage = order[current_idx - 1]
        prev_record = get_record_by_trip_and_stage(db, trip.id, prev_stage)
        if prev_record:
            _find_missing_children_and_alert(db, trip, prev_stage, prev_record, record)


def _create_accountability_record(
    db: Session,
    trip: Trip,
    from_stage: Optional[HandoverStage],
    to_stage: HandoverStage,
    disconnection_type: DisconnectionType,
    responsible_person: str,
    description: str,
    child_id: Optional[int] = None,
    alert_id: Optional[int] = None,
) -> AccountabilityRecord:
    stop_name = None
    if to_stage in (HandoverStage.PARENT_HANDOVER, HandoverStage.PARENT_PICKUP):
        stop_name = "村口接送站"
    elif to_stage in (HandoverStage.BOARDING_CHECK, HandoverStage.ALIGHTING_CHECK):
        stop_name = "车上点名"
    elif to_stage in (HandoverStage.SCHOOL_HANDOVER, HandoverStage.SCHOOL_PICKUP):
        stop_name = "学校门口"

    record = AccountabilityRecord(
        trip_id=trip.id,
        alert_id=alert_id,
        from_stage=from_stage,
        to_stage=to_stage,
        child_id=child_id,
        disconnection_type=disconnection_type,
        responsible_person=responsible_person,
        stop_name=stop_name,
        route_name=trip.route_name,
        vehicle_no=trip.vehicle_no,
        description=description,
        status=AccountabilityStatus.PENDING_SUBMISSION,
        created_at=datetime.now(),
    )
    db.add(record)
    db.flush()
    return record


def _find_missing_children_and_alert(
    db: Session,
    trip: Trip,
    stage: HandoverStage,
    prev_record: HandoverRecord,
    curr_record: HandoverRecord,
):
    prev_child_ids = set()
    for d in prev_record.details:
        if d.is_present:
            prev_child_ids.add(d.child_id)

    curr_child_ids = set()
    for d in curr_record.details:
        if d.is_present:
            curr_child_ids.add(d.child_id)

    missing_ids = prev_child_ids - curr_child_ids
    for cid in missing_ids:
        child = get_child(db, cid)
        child_name = child.name if child else f"ID{cid}"
        alert = Alert(
            trip_id=trip.id,
            stage=stage,
            child_id=cid,
            alert_type=AlertType.CHILD_MISSING,
            alert_level=3,
            message=f"【脱节预警】孩子【{child_name}】在【{STAGE_NAME[stage]}】→【{STAGE_NAME[curr_record.stage]}】交接过程中失联！上一棒登记在册但本棒未点名到。",
            status=AlertStatus.PENDING,
            triggered_at=datetime.now(),
        )
        db.add(alert)
        db.flush()
        _create_accountability_record(
            db, trip, stage, curr_record.stage,
            DisconnectionType.CHILD_MISSING,
            prev_record.handover_to or prev_record.handover_from or "未知责任人",
            f"孩子【{child_name}】在【{STAGE_NAME[stage]}】→【{STAGE_NAME[curr_record.stage]}】交接中失联，上一棒在册本棒未到",
            child_id=cid,
            alert_id=alert.id,
        )

    extra_ids = curr_child_ids - prev_child_ids
    for cid in extra_ids:
        child = get_child(db, cid)
        child_name = child.name if child else f"ID{cid}"
        alert = Alert(
            trip_id=trip.id,
            stage=curr_record.stage,
            child_id=cid,
            alert_type=AlertType.COUNT_MISMATCH,
            alert_level=1,
            message=f"【人数异常】孩子【{child_name}】在【{STAGE_NAME[curr_record.stage]}】阶段突然出现，但未在【{STAGE_NAME[stage]}】登记！请核实身份。",
            status=AlertStatus.PENDING,
            triggered_at=datetime.now(),
        )
        db.add(alert)
        db.flush()
        _create_accountability_record(
            db, trip, stage, curr_record.stage,
            DisconnectionType.COUNT_MISMATCH,
            curr_record.handover_from or curr_record.handover_to or "未知责任人",
            f"孩子【{child_name}】在【{STAGE_NAME[curr_record.stage]}】阶段突然出现，但上一棒无登记记录",
            child_id=cid,
            alert_id=alert.id,
        )

    if missing_ids or extra_ids:
        existing_timeout = (
            db.query(Alert)
            .filter(and_(
                Alert.trip_id == trip.id,
                Alert.stage == stage,
                Alert.alert_type == AlertType.STAGE_TIMEOUT,
                Alert.status == AlertStatus.PENDING,
            ))
            .first()
        )
        if not existing_timeout:
            alert = Alert(
                trip_id=trip.id,
                stage=curr_record.stage,
                alert_type=AlertType.STAGE_TIMEOUT,
                alert_level=2,
                message=f"【脱节】【{STAGE_NAME[stage]}】→【{STAGE_NAME[curr_record.stage]}】交接超时或人数不一致，缺失{len(missing_ids)}人，多出{len(extra_ids)}人，请立即追查！",
                status=AlertStatus.PENDING,
                triggered_at=datetime.now(),
            )
            db.add(alert)
            db.flush()
            _create_accountability_record(
                db, trip, stage, curr_record.stage,
                DisconnectionType.STAGE_TIMEOUT,
                prev_record.handover_to or prev_record.handover_from or "未知责任人",
                f"【{STAGE_NAME[stage]}】→【{STAGE_NAME[curr_record.stage]}】交接环节异常，缺失{len(missing_ids)}人，多出{len(extra_ids)}人",
                alert_id=alert.id,
            )


def create_handover_record(db: Session, obj_in: schemas.HandoverRecordCreate) -> HandoverRecord:
    trip = get_trip(db, obj_in.trip_id)
    if not trip:
        raise ValueError(f"行程 ID {obj_in.trip_id} 不存在")

    ok, msg = _validate_stage_order(db, trip, obj_in.stage)
    if not ok:
        raise ValueError(msg)

    present_children = [d for d in obj_in.child_details if d.is_present]
    counted = len(present_children)
    expected = obj_in.expected_count if obj_in.expected_count > 0 else counted

    child_ids_present = json.dumps([d.child_id for d in present_children], ensure_ascii=False)

    record_data = obj_in.model_dump(exclude={"child_details"})
    record_data["counted_children"] = counted
    record_data["expected_count"] = expected
    record_data["count_match"] = counted == expected
    record_data["child_ids_present"] = child_ids_present

    db_record = HandoverRecord(**record_data)
    db.add(db_record)
    db.flush()

    for detail_in in obj_in.child_details:
        detail = ChildHandoverDetail(
            child_id=detail_in.child_id,
            stage=obj_in.stage,
            trip_id=obj_in.trip_id,
            is_present=detail_in.is_present,
            handover_time=obj_in.handover_time,
            remark=detail_in.remark,
        )
        db_record.details.append(detail)

    db.flush()

    _check_stage_consistency(db, trip, db_record)

    order = STAGE_ORDER[trip.direction]
    if db_record.stage == order[-1]:
        _finalize_trip(db, trip)

    db.commit()
    db.refresh(db_record)
    return db_record


def _check_active_timeouts(db: Session, trip: Trip) -> bool:
    order = STAGE_ORDER[trip.direction]
    now = datetime.now()
    timeout_triggered = False

    for i in range(len(order) - 1):
        curr_stage = order[i]
        next_stage = order[i + 1]
        curr_record = get_record_by_trip_and_stage(db, trip.id, curr_stage)
        next_record = get_record_by_trip_and_stage(db, trip.id, next_stage)

        if curr_record and not next_record:
            diff_minutes = (now - curr_record.handover_time).total_seconds() / 60
            timeout_limit = STAGE_TIMEOUT_MINUTES.get(curr_stage, 30)

            if diff_minutes > timeout_limit:
                existing_alert = (
                    db.query(Alert)
                    .filter(and_(
                        Alert.trip_id == trip.id,
                        Alert.stage == curr_stage,
                        Alert.alert_type == AlertType.STAGE_TIMEOUT,
                        Alert.status == AlertStatus.PENDING,
                    ))
                    .first()
                )

                if not existing_alert:
                    alert = Alert(
                        trip_id=trip.id,
                        stage=curr_stage,
                        alert_type=AlertType.STAGE_TIMEOUT,
                        alert_level=2,
                        message=(
                            f"【超时预警】【{STAGE_NAME[curr_stage]}】→【{STAGE_NAME[next_stage]}】"
                            f"交接已超时 {int(diff_minutes - timeout_limit)} 分钟！"
                            f"本棒已完成但下一棒迟迟未交接，请立即确认孩子状态。"
                        ),
                        status=AlertStatus.PENDING,
                        triggered_at=now,
                    )
                    db.add(alert)
                    db.flush()
                    _create_accountability_record(
                        db, trip, curr_stage, next_stage,
                        DisconnectionType.STAGE_TIMEOUT,
                        curr_record.handover_to or curr_record.handover_from or "未知责任人",
                        (
                            f"【{STAGE_NAME[curr_stage]}】→【{STAGE_NAME[next_stage]}】"
                            f"交接超时 {int(diff_minutes)} 分钟未完成，下一棒无人交接"
                        ),
                        alert_id=alert.id,
                    )
                    timeout_triggered = True

    if timeout_triggered:
        db.commit()
    return timeout_triggered


def _check_all_active_timeouts(db: Session):
    open_trips = db.query(Trip).filter(Trip.is_closed == False).all()
    for trip in open_trips:
        _check_active_timeouts(db, trip)


def _finalize_trip(db: Session, trip: Trip):
    order = STAGE_ORDER[trip.direction]
    all_done = all(get_record_by_trip_and_stage(db, trip.id, s) for s in order)

    if not all_done:
        return

    pending_alerts = (
        db.query(Alert)
        .filter(and_(
            Alert.trip_id == trip.id,
            Alert.status == AlertStatus.PENDING,
            Alert.alert_type.in_([AlertType.CHILD_MISSING, AlertType.COUNT_MISMATCH, AlertType.STAGE_TIMEOUT]),
        ))
        .all()
    )

    if not pending_alerts:
        trip.is_closed = True
        trip.closed_at = datetime.now()


def list_alerts(
    db: Session,
    status: Optional[AlertStatus] = None,
    trip_date: Optional[date] = None,
    skip: int = 0,
    limit: int = 100,
) -> List[Alert]:
    _check_all_active_timeouts(db)
    query = db.query(Alert).join(Trip, Alert.trip_id == Trip.id)
    if status:
        query = query.filter(Alert.status == status)
    if trip_date:
        query = query.filter(Trip.trip_date == trip_date)
    return query.order_by(Alert.triggered_at.desc()).offset(skip).limit(limit).all()


def get_alert(db: Session, alert_id: int) -> Optional[Alert]:
    return db.query(Alert).filter(Alert.id == alert_id).first()


def update_alert(db: Session, alert_id: int, obj_in: schemas.AlertUpdate) -> Optional[Alert]:
    alert = get_alert(db, alert_id)
    if not alert:
        return None
    update_data = obj_in.model_dump(exclude_unset=True)
    if obj_in.status in (AlertStatus.RESOLVED, AlertStatus.IGNORED):
        update_data["resolved_at"] = datetime.now()
    for k, v in update_data.items():
        setattr(alert, k, v)
    db.commit()
    db.refresh(alert)

    trip = get_trip(db, alert.trip_id)
    if trip and not trip.is_closed:
        _finalize_trip(db, trip)
        db.commit()

    return alert


def _trip_has_disconnection(db: Session, trip_id: int) -> bool:
    alerts = (
        db.query(Alert)
        .filter(and_(
            Alert.trip_id == trip_id,
            Alert.alert_type.in_([AlertType.CHILD_MISSING, AlertType.COUNT_MISMATCH, AlertType.STAGE_TIMEOUT]),
            Alert.status == AlertStatus.PENDING,
        ))
        .all()
    )
    return len(alerts) > 0


def _trip_ever_had_disconnection(db: Session, trip_id: int) -> bool:
    alerts = (
        db.query(Alert)
        .filter(and_(
            Alert.trip_id == trip_id,
            Alert.alert_type.in_([AlertType.CHILD_MISSING, AlertType.COUNT_MISMATCH, AlertType.STAGE_TIMEOUT]),
        ))
        .all()
    )
    return len(alerts) > 0


def get_trip_detail(db: Session, trip_id: int) -> Optional[dict]:
    trip = get_trip(db, trip_id)
    if not trip:
        return None

    _check_active_timeouts(db, trip)

    records = list_records_by_trip(db, trip_id)
    alerts = db.query(Alert).filter(Alert.trip_id == trip_id, Alert.status == AlertStatus.PENDING).all()

    order = STAGE_ORDER[trip.direction]
    stage_completion = {}

    for i, stage in enumerate(order):
        record = get_record_by_trip_and_stage(db, trip_id, stage)
        done = record is not None
        timeout = False

        if done and i > 0:
            prev_stage = order[i - 1]
            prev_record = get_record_by_trip_and_stage(db, trip_id, prev_stage)
            if prev_record and record:
                diff = (record.handover_time - prev_record.handover_time).total_seconds() / 60
                if diff > STAGE_TIMEOUT_MINUTES.get(prev_stage, 30):
                    timeout = True

        if not done and i > 0:
            prev_stage = order[i - 1]
            prev_record = get_record_by_trip_and_stage(db, trip_id, prev_stage)
            if prev_record:
                diff = (datetime.now() - prev_record.handover_time).total_seconds() / 60
                if diff > STAGE_TIMEOUT_MINUTES.get(prev_stage, 30):
                    timeout = True

        stage_completion[stage.value] = {
            "stage_name": STAGE_NAME[stage],
            "done": done,
            "timeout": timeout,
            "record_id": record.id if record else None,
        }

    has_disconnection = _trip_has_disconnection(db, trip_id)

    return {
        "trip": trip,
        "records": records,
        "alerts": alerts,
        "stage_completion": stage_completion,
        "has_disconnection": has_disconnection,
    }


def compute_daily_stats(db: Session, stat_date: date) -> schemas.DailyStats:
    trips = db.query(Trip).filter(Trip.trip_date == stat_date).all()

    _check_all_active_timeouts(db)

    for trip in trips:
        if not trip.is_closed:
            _finalize_trip(db, trip)
    db.commit()

    total = len(trips)
    go_trips = sum(1 for t in trips if t.direction == Direction.GO)
    return_trips = sum(1 for t in trips if t.direction == Direction.RETURN)

    completed = 0
    disconnection_count = 0
    ever_disconnection_count = 0
    in_progress_count = 0

    for trip in trips:
        has_disconnection = _trip_has_disconnection(db, trip.id)
        ever_had = _trip_ever_had_disconnection(db, trip.id)

        if has_disconnection:
            disconnection_count += 1
        elif trip.is_closed:
            completed += 1
        else:
            in_progress_count += 1

        if ever_had:
            ever_disconnection_count += 1

    completion_rate = (completed / total * 100) if total > 0 else 0.0

    alert_count = (
        db.query(Alert)
        .join(Trip, Alert.trip_id == Trip.id)
        .filter(Trip.trip_date == stat_date)
        .count()
    )

    return schemas.DailyStats(
        stat_date=stat_date,
        total_trips=total,
        completed_trips=completed,
        disconnection_count=disconnection_count,
        ever_disconnection_count=ever_disconnection_count,
        in_progress_count=in_progress_count,
        completion_rate=round(completion_rate, 2),
        go_trips=go_trips,
        return_trips=return_trips,
        alert_count=alert_count,
    )


def _find_child_trips_on_date(db: Session, child_id: int, trace_date: date) -> List[Trip]:
    go_first_stage = STAGE_ORDER[Direction.GO][0]
    ret_first_stage = STAGE_ORDER[Direction.RETURN][0]

    present_trip_ids = set()
    rows = (
        db.query(ChildHandoverDetail.trip_id)
        .join(Trip, ChildHandoverDetail.trip_id == Trip.id)
        .filter(and_(
            ChildHandoverDetail.child_id == child_id,
            ChildHandoverDetail.is_present == True,
            Trip.trip_date == trace_date,
            ChildHandoverDetail.stage.in_([go_first_stage, ret_first_stage]),
        ))
        .all()
    )
    for r in rows:
        present_trip_ids.add(r[0])

    if not present_trip_ids:
        all_rows = (
            db.query(ChildHandoverDetail.trip_id)
            .join(Trip, ChildHandoverDetail.trip_id == Trip.id)
            .filter(and_(
                ChildHandoverDetail.child_id == child_id,
                Trip.trip_date == trace_date,
            ))
            .distinct()
            .all()
        )
        for r in all_rows:
            present_trip_ids.add(r[0])

    if not present_trip_ids:
        return []

    trips = (
        db.query(Trip)
        .filter(and_(Trip.id.in_(list(present_trip_ids)), Trip.trip_date == trace_date))
        .order_by(Trip.direction.asc(), Trip.created_at.asc())
        .all()
    )
    return trips


def get_child_trace(db: Session, child_id: int, trace_date: date) -> Optional[schemas.ChildTrace]:
    child = get_child(db, child_id)
    if not child:
        return None

    trips = _find_child_trips_on_date(db, child_id, trace_date)

    go_trace: List[schemas.ChildTracePoint] = []
    return_trace: List[schemas.ChildTracePoint] = []
    missing_stages: List[str] = []

    for trip in trips:
        order = STAGE_ORDER[trip.direction]
        bucket = go_trace if trip.direction == Direction.GO else return_trace
        trip_missing = []

        for stage in order:
            detail = (
                db.query(ChildHandoverDetail)
                .filter(and_(
                    ChildHandoverDetail.trip_id == trip.id,
                    ChildHandoverDetail.stage == stage,
                    ChildHandoverDetail.child_id == child_id,
                ))
                .first()
            )
            record = get_record_by_trip_and_stage(db, trip.id, stage)

            is_present = detail.is_present if detail else False
            handover_time = None
            if detail and detail.handover_time:
                handover_time = detail.handover_time
            elif record:
                handover_time = record.handover_time

            bucket.append(schemas.ChildTracePoint(
                trip_id=trip.id,
                trip_date=trace_date,
                direction=trip.direction,
                stage=stage,
                stage_name=STAGE_NAME[stage],
                handover_time=handover_time,
                is_present=is_present,
                handover_from=record.handover_from if record else None,
                handover_to=record.handover_to if record else None,
                remark=detail.remark if detail else None,
            ))

            if not detail or not detail.is_present:
                direction_label = "去程" if trip.direction == Direction.GO else "返程"
                trip_missing.append(f"{direction_label}-{STAGE_NAME[stage]}")

        missing_stages.extend(trip_missing)

    go_complete = len(go_trace) > 0 and all(p.is_present for p in go_trace) and len(go_trace) == len(STAGE_ORDER[Direction.GO])
    return_complete = len(return_trace) > 0 and all(p.is_present for p in return_trace) and len(return_trace) == len(STAGE_ORDER[Direction.RETURN])

    return schemas.ChildTrace(
        child_id=child_id,
        child_name=child.name,
        trace_date=trace_date,
        go_trace=go_trace,
        return_trace=return_trace,
        go_complete=go_complete,
        return_complete=return_complete,
        missing_stages=missing_stages,
    )


def list_dates_with_data(db: Session) -> List[date]:
    rows = (
        db.query(Trip.trip_date)
        .distinct()
        .order_by(Trip.trip_date.desc())
        .all()
    )
    return [r[0] for r in rows]


def get_accountability(db: Session, record_id: int) -> Optional[AccountabilityRecord]:
    return db.query(AccountabilityRecord).filter(AccountabilityRecord.id == record_id).first()


def list_accountability_records(
    db: Session,
    status: Optional[AccountabilityStatus] = None,
    responsible_person: Optional[str] = None,
    stop_name: Optional[str] = None,
    disconnection_type: Optional[DisconnectionType] = None,
    trip_date: Optional[date] = None,
    skip: int = 0,
    limit: int = 100,
) -> List[AccountabilityRecord]:
    query = db.query(AccountabilityRecord).join(Trip, AccountabilityRecord.trip_id == Trip.id)
    if status:
        query = query.filter(AccountabilityRecord.status == status)
    if responsible_person:
        query = query.filter(AccountabilityRecord.responsible_person == responsible_person)
    if stop_name:
        query = query.filter(AccountabilityRecord.stop_name == stop_name)
    if disconnection_type:
        query = query.filter(AccountabilityRecord.disconnection_type == disconnection_type)
    if trip_date:
        query = query.filter(Trip.trip_date == trip_date)
    return query.order_by(AccountabilityRecord.created_at.desc()).offset(skip).limit(limit).all()


def create_accountability_record(
    db: Session, obj_in: schemas.AccountabilityRecordCreate
) -> AccountabilityRecord:
    db_obj = AccountabilityRecord(
        **obj_in.model_dump(),
        status=AccountabilityStatus.PENDING_SUBMISSION,
        created_at=datetime.now(),
    )
    db.add(db_obj)
    db.commit()
    db.refresh(db_obj)
    return db_obj


def submit_accountability(
    db: Session, record_id: int, obj_in: schemas.AccountabilityRecordSubmit
) -> Optional[AccountabilityRecord]:
    record = get_accountability(db, record_id)
    if not record:
        return None
    if record.status not in (
        AccountabilityStatus.PENDING_SUBMISSION,
        AccountabilityStatus.REJECTED,
    ):
        raise ValueError("当前状态不可提交，仅待回填或已驳回状态可提交")
    record.situation_explanation = obj_in.situation_explanation
    record.rectification_measures = obj_in.rectification_measures
    record.submitted_at = datetime.now()
    record.status = AccountabilityStatus.PENDING_REVIEW
    db.commit()
    db.refresh(record)
    return record


def review_accountability(
    db: Session, record_id: int, obj_in: schemas.AccountabilityRecordReview
) -> Optional[AccountabilityRecord]:
    record = get_accountability(db, record_id)
    if not record:
        return None
    if record.status != AccountabilityStatus.PENDING_REVIEW:
        raise ValueError("当前状态不可审核，仅待核实状态可审核")
    record.reviewer = obj_in.reviewer
    record.review_comment = obj_in.review_comment
    record.reviewed_at = datetime.now()
    record.status = AccountabilityStatus.CLOSED if obj_in.passed else AccountabilityStatus.REJECTED
    db.commit()
    db.refresh(record)
    return record


def compute_disconnection_stats(
    db: Session, start_date: date, end_date: date
) -> schemas.DisconnectionStats:
    query = (
        db.query(AccountabilityRecord)
        .join(Trip, AccountabilityRecord.trip_id == Trip.id)
        .filter(and_(Trip.trip_date >= start_date, Trip.trip_date <= end_date))
    )
    records = query.all()

    total = len(records)
    pending_submission = sum(1 for r in records if r.status == AccountabilityStatus.PENDING_SUBMISSION)
    pending_review = sum(1 for r in records if r.status == AccountabilityStatus.PENDING_REVIEW)
    closed = sum(1 for r in records if r.status == AccountabilityStatus.CLOSED)
    rejected = sum(1 for r in records if r.status == AccountabilityStatus.REJECTED)

    by_type = {
        "child_missing": sum(1 for r in records if r.disconnection_type == DisconnectionType.CHILD_MISSING),
        "count_mismatch": sum(1 for r in records if r.disconnection_type == DisconnectionType.COUNT_MISMATCH),
        "stage_timeout": sum(1 for r in records if r.disconnection_type == DisconnectionType.STAGE_TIMEOUT),
    }

    person_map = {}
    for r in records:
        name = r.responsible_person or "未知"
        if name not in person_map:
            person_map[name] = schemas.PersonStats(person_name=name)
        ps = person_map[name]
        ps.total_count += 1
        if r.status == AccountabilityStatus.PENDING_SUBMISSION:
            ps.pending_submission += 1
        elif r.status == AccountabilityStatus.PENDING_REVIEW:
            ps.pending_review += 1
        elif r.status == AccountabilityStatus.CLOSED:
            ps.closed += 1
        elif r.status == AccountabilityStatus.REJECTED:
            ps.rejected += 1
        if r.disconnection_type == DisconnectionType.CHILD_MISSING:
            ps.child_missing_count += 1
        elif r.disconnection_type == DisconnectionType.COUNT_MISMATCH:
            ps.count_mismatch_count += 1
        elif r.disconnection_type == DisconnectionType.STAGE_TIMEOUT:
            ps.stage_timeout_count += 1

    by_person = sorted(person_map.values(), key=lambda x: x.total_count, reverse=True)

    stop_map = {}
    for r in records:
        sn = r.stop_name or "未知站点"
        if sn not in stop_map:
            stop_map[sn] = schemas.StopStats(stop_name=sn)
        ss = stop_map[sn]
        ss.total_count += 1
        if r.disconnection_type == DisconnectionType.CHILD_MISSING:
            ss.child_missing_count += 1
        elif r.disconnection_type == DisconnectionType.COUNT_MISMATCH:
            ss.count_mismatch_count += 1
        elif r.disconnection_type == DisconnectionType.STAGE_TIMEOUT:
            ss.stage_timeout_count += 1
        if r.responsible_person and r.responsible_person not in ss.responsible_persons:
            ss.responsible_persons.append(r.responsible_person)

    by_stop = sorted(stop_map.values(), key=lambda x: x.total_count, reverse=True)

    return schemas.DisconnectionStats(
        start_date=start_date,
        end_date=end_date,
        total_records=total,
        pending_submission=pending_submission,
        pending_review=pending_review,
        closed=closed,
        rejected=rejected,
        by_person=by_person,
        by_stop=by_stop,
        by_type=by_type,
    )
