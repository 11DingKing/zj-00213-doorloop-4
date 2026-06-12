import random
from datetime import datetime, date, timedelta
from typing import List
from sqlalchemy.orm import Session

from .models import (
    Child, Trip, HandoverRecord, ChildHandoverDetail, AccountabilityRecord,
    Direction, HandoverStage, AccountabilityStatus,
)
from . import schemas, crud


SCHOOL_NAME = "希望小学"
VILLAGES = ["东塘村", "西洼村", "南岭村", "北坡村", "中堡村"]
ROUTES = ["1号线-东西线", "2号线-南北线", "3号线-环绕线"]
VEHICLES = [("浙A·12345", "张师傅", "李护学"), ("浙A·67890", "王师傅", "赵护学"), ("浙A·11223", "刘师傅", "陈护学")]
GRADES = ["一年级", "二年级", "三年级", "四年级", "五年级", "六年级"]
CHINESE_NAMES = [
    "浩然", "子轩", "雨桐", "梓涵", "一诺", "宇轩", "欣怡", "嘉豪", "思远", "梦瑶",
    "博文", "诗涵", "俊杰", "语汐", "晨阳", "雅琪", "天佑", "若曦", "子墨", "梓萱",
    "睿哲", "梦琪", "浩宇", "思琪", "梓豪", "嘉怡", "奕辰", "诗琪", "子涵", "梓桐",
    "宇航", "雨泽", "思妍", "梓轩", "梦瑶", "浩然", "欣妍", "子豪", "雨欣", "梓睿",
]
SURNAMES = ["王", "李", "张", "刘", "陈", "杨", "赵", "黄", "周", "吴", "徐", "孙", "胡", "朱", "高"]
PARENT_NAMES = ["建国", "桂芳", "志强", "淑芬", "伟民", "秀兰", "建华", "美华", "玉华", "德才"]


def _random_phone() -> str:
    return "138" + "".join(str(random.randint(0, 9)) for _ in range(8))


def _make_child_name() -> str:
    return random.choice(SURNAMES) + random.choice(CHINESE_NAMES)


def _create_children(db: Session, count: int = 40) -> List[Child]:
    children = []
    for i in range(count):
        student_id = f"XW{2024000 + i + 1:06d}"
        existing = crud.get_child_by_student_id(db, student_id)
        if existing:
            children.append(existing)
            continue

        name = _make_child_name()
        grade = random.choice(GRADES)
        cls = f"{random.randint(1, 4)}班"
        village = random.choice(VILLAGES)
        stop = f"{village}村口站"

        child = crud.create_child(db, schemas.ChildCreate(
            name=name,
            student_id=student_id,
            grade=grade,
            class_name=cls,
            school=SCHOOL_NAME,
            parent_name=random.choice(SURNAMES) + random.choice(PARENT_NAMES),
            parent_phone=_random_phone(),
            village=village,
            stop_name=stop,
        ))
        children.append(child)
    return children


def _assign_children_to_trip(children: List[Child], trip_size: int, used_ids: set) -> List[Child]:
    available = [c for c in children if c.id not in used_ids]
    needed = min(trip_size, len(available))
    if needed < trip_size:
        available = children
        needed = trip_size
    selected = random.sample(available, needed)
    return selected


def _handover_payload(
    trip_id: int,
    stage: HandoverStage,
    trip_children: List[Child],
    handover_time: datetime,
    handover_from: str,
    handover_to: str,
    missing_child_id: int = None,
) -> schemas.HandoverRecordCreate:
    details = []
    for c in trip_children:
        is_present = True
        remark = None
        if missing_child_id is not None and c.id == missing_child_id:
            is_present = False
            remark = "未到/家长请假"
        details.append(schemas.ChildHandoverDetailBase(
            child_id=c.id,
            is_present=is_present,
            remark=remark,
        ))

    present_count = sum(1 for d in details if d.is_present)

    return schemas.HandoverRecordCreate(
        trip_id=trip_id,
        stage=stage,
        handover_from=handover_from,
        handover_to=handover_to,
        handover_time=handover_time,
        expected_count=len(trip_children),
        signature_from=f"{handover_from}_签字",
        signature_to=f"{handover_to}_签字",
        remark="交接正常" if missing_child_id is None else "有学生未到，已与家长确认",
        child_details=details,
    )


def _create_trip_and_handovers(
    db: Session,
    trip_date: date,
    direction: Direction,
    children: List[Child],
    vehicle_idx: int,
    route_idx: int,
    used_child_ids: set,
    force_timeout: bool = False,
    force_missing_stage: HandoverStage = None,
    force_missing_child: bool = False,
) -> dict:
    trip_size = random.randint(10, 16)
    trip_children = _assign_children_to_trip(children, trip_size, used_child_ids)
    for c in trip_children:
        used_child_ids.add(c.id)

    route = ROUTES[route_idx % len(ROUTES)]
    vehicle, driver, escort = VEHICLES[vehicle_idx % len(VEHICLES)]

    if direction == Direction.GO:
        base_hour = 6
        start_dt = datetime.combine(trip_date, datetime.min.time()) + timedelta(hours=base_hour, minutes=30)
        end_dt = start_dt + timedelta(hours=1, minutes=30)
    else:
        base_hour = 16
        start_dt = datetime.combine(trip_date, datetime.min.time()) + timedelta(hours=base_hour, minutes=0)
        end_dt = start_dt + timedelta(hours=1, minutes=30)

    trip = crud.create_trip(db, schemas.TripCreate(
        trip_date=trip_date,
        direction=direction,
        route_name=route,
        vehicle_no=vehicle,
        driver_name=driver,
        escort_name=escort,
        planned_start_time=start_dt,
        planned_end_time=end_dt,
        expected_children_count=len(trip_children),
    ))

    missing_child_id = None
    if force_missing_child:
        missing_child_id = random.choice(trip_children).id

    if direction == Direction.GO:
        stages = [
            (HandoverStage.PARENT_HANDOVER, start_dt, "村干部/家长代表", escort),
            (HandoverStage.BOARDING_CHECK, start_dt + timedelta(minutes=12), escort, escort),
            (HandoverStage.SCHOOL_HANDOVER, start_dt + timedelta(minutes=65 if not force_timeout else 100), escort, "值周老师"),
        ]
    else:
        stages = [
            (HandoverStage.SCHOOL_PICKUP, start_dt, "班主任老师", escort),
            (HandoverStage.ALIGHTING_CHECK, start_dt + timedelta(minutes=55 if not force_timeout else 85), escort, escort),
            (HandoverStage.PARENT_PICKUP, start_dt + timedelta(minutes=70), escort, "接站家长"),
        ]

    if force_missing_stage:
        stages = [s for s in stages if s[0] != force_missing_stage]

    records = []
    for idx, (stage, h_time, h_from, h_to) in enumerate(stages):
        miss_id = missing_child_id if (idx == 0 and missing_child_id) else None
        payload = _handover_payload(trip.id, stage, trip_children, h_time, h_from, h_to, missing_child_id=miss_id)
        try:
            rec = crud.create_handover_record(db, payload)
            records.append(rec)
        except ValueError:
            pass

    return {
        "trip": trip,
        "children": trip_children,
        "records_count": len(records),
    }


def run_seed(db: Session, days: int = 5, children_count: int = 40) -> dict:
    today = date.today()
    seed_dates = [today - timedelta(days=i + 1) for i in range(days)]
    seed_dates.reverse()

    children = _create_children(db, children_count)

    total_trips = 0
    total_records = 0
    trips_per_day = []

    for d in seed_dates:
        used_go = set()
        used_ret = set()
        day_trips = 0

        for v_idx in range(3):
            result = _create_trip_and_handovers(
                db, d, Direction.GO, children,
                vehicle_idx=v_idx,
                route_idx=v_idx,
                used_child_ids=used_go,
                force_timeout=(v_idx == 1 and d == seed_dates[1]),
                force_missing_child=(v_idx == 2 and d == seed_dates[2]),
            )
            total_trips += 1
            total_records += result["records_count"]
            day_trips += 1

            go_children_ids = set(c.id for c in result["children"])
            result2 = _create_trip_and_handovers(
                db, d, Direction.RETURN, children,
                vehicle_idx=v_idx,
                route_idx=v_idx,
                used_child_ids=go_children_ids,
                force_timeout=(v_idx == 0 and d == seed_dates[3]),
                force_missing_stage=(HandoverStage.PARENT_PICKUP if (v_idx == 2 and d == seed_dates[0]) else None),
            )
            total_trips += 1
            total_records += result2["records_count"]
            day_trips += 1

        trips_per_day.append({"date": str(d), "trips": day_trips})

    handover_count = db.query(HandoverRecord).count()
    detail_count = db.query(ChildHandoverDetail).count()

    all_accountability = db.query(AccountabilityRecord).all()
    for idx, rec in enumerate(all_accountability):
        flow = idx % 4
        if flow == 0:
            continue
        elif flow == 1:
            rec.situation_explanation = "当时路口拥堵，家长晚到，已电话沟通确认孩子安全。"
            rec.rectification_measures = "后续提前15分钟提醒家长，增加路口志愿者引导。"
            rec.submitted_at = rec.created_at + timedelta(hours=1)
            rec.status = AccountabilityStatus.PENDING_REVIEW
        elif flow == 2:
            rec.situation_explanation = "车辆中途临时故障，临时换车导致交接延迟。"
            rec.rectification_measures = "已安排车辆定期保养，备用车辆随时待命，建立应急调度机制。"
            rec.submitted_at = rec.created_at + timedelta(minutes=40)
            rec.status = AccountabilityStatus.CLOSED
            rec.reviewer = "张主任"
            rec.review_comment = "情况属实，整改措施到位，予以闭环。"
            rec.reviewed_at = rec.submitted_at + timedelta(hours=2)
        elif flow == 3:
            rec.situation_explanation = "学生自行请假，但未在系统登记。"
            rec.rectification_measures = "后续加强请假流程培训，要求必须提前在系统报备。"
            rec.submitted_at = rec.created_at + timedelta(hours=2)
            rec.status = AccountabilityStatus.REJECTED
            rec.reviewer = "李校长"
            rec.review_comment = "整改措施不够具体，请重新提交更详细的改进方案。"
            rec.reviewed_at = rec.submitted_at + timedelta(hours=3)
    db.commit()

    accountability_total = len(all_accountability)
    accountability_pending_submission = sum(1 for r in all_accountability if r.status == AccountabilityStatus.PENDING_SUBMISSION)
    accountability_pending_review = sum(1 for r in all_accountability if r.status == AccountabilityStatus.PENDING_REVIEW)
    accountability_closed = sum(1 for r in all_accountability if r.status == AccountabilityStatus.CLOSED)
    accountability_rejected = sum(1 for r in all_accountability if r.status == AccountabilityStatus.REJECTED)

    return {
        "dates": [str(d) for d in seed_dates],
        "children_count": len(children),
        "total_trips": total_trips,
        "total_records": total_records,
        "handover_count": handover_count,
        "detail_count": detail_count,
        "trips_per_day": trips_per_day,
        "accountability": {
            "total": accountability_total,
            "pending_submission": accountability_pending_submission,
            "pending_review": accountability_pending_review,
            "closed": accountability_closed,
            "rejected": accountability_rejected,
        },
    }
