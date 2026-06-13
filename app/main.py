from datetime import date, datetime
from typing import List, Optional
from fastapi import FastAPI, Depends, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from .database import engine, Base, get_db
from .models import (
    Direction, HandoverStage, AlertStatus,
    AccountabilityStatus, DisconnectionType,
)
from . import schemas, crud

Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="通学专线交接闭环系统",
    description="家门→车门→校门 手递手双向闭环交接管理",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", tags=["系统"])
def root():
    return {
        "name": "通学专线交接闭环系统",
        "version": "1.0.0",
        "docs": "/docs",
        "go_stages": ["家长交娃", "上车点名", "到校移交"],
        "return_stages": ["校门接娃", "下车点名", "家长接回"],
    }


@app.post("/api/children", response_model=schemas.Child, tags=["孩子管理"])
def create_child(obj_in: schemas.ChildCreate, db: Session = Depends(get_db)):
    existing = crud.get_child_by_student_id(db, obj_in.student_id)
    if existing:
        raise HTTPException(status_code=400, detail=f"学号 {obj_in.student_id} 已存在")
    return crud.create_child(db, obj_in)


@app.get("/api/children", response_model=List[schemas.Child], tags=["孩子管理"])
def list_children(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    return crud.list_children(db, skip=skip, limit=limit)


@app.get("/api/children/{child_id}", response_model=schemas.Child, tags=["孩子管理"])
def get_child(child_id: int, db: Session = Depends(get_db)):
    obj = crud.get_child(db, child_id)
    if not obj:
        raise HTTPException(status_code=404, detail="孩子不存在")
    return obj


@app.get("/api/children/{child_id}/trace", response_model=schemas.ChildTrace, tags=["孩子管理"])
def get_child_trace(
    child_id: int,
    trace_date: date = Query(..., description="查询日期 YYYY-MM-DD"),
    db: Session = Depends(get_db),
):
    obj = crud.get_child_trace(db, child_id, trace_date)
    if not obj:
        raise HTTPException(status_code=404, detail="孩子或数据不存在")
    return obj


@app.post("/api/trips", response_model=schemas.Trip, tags=["行程管理"])
def create_trip(obj_in: schemas.TripCreate, db: Session = Depends(get_db)):
    return crud.create_trip(db, obj_in)


@app.get("/api/trips", response_model=List[schemas.Trip], tags=["行程管理"])
def list_trips(
    trip_date: Optional[date] = Query(None, description="按日期筛选"),
    direction: Optional[Direction] = Query(None, description="按方向筛选"),
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
):
    return crud.list_trips(db, trip_date=trip_date, direction=direction, skip=skip, limit=limit)


@app.get("/api/trips/{trip_id}", tags=["行程管理"])
def get_trip_detail(trip_id: int, db: Session = Depends(get_db)):
    detail = crud.get_trip_detail(db, trip_id)
    if not detail:
        raise HTTPException(status_code=404, detail="行程不存在")
    return detail


@app.post("/api/handover", response_model=schemas.HandoverRecord, tags=["交接管理"])
def create_handover(obj_in: schemas.HandoverRecordCreate, db: Session = Depends(get_db)):
    try:
        return crud.create_handover_record(db, obj_in)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/trips/{trip_id}/records", response_model=List[schemas.HandoverRecord], tags=["交接管理"])
def list_trip_records(trip_id: int, db: Session = Depends(get_db)):
    if not crud.get_trip(db, trip_id):
        raise HTTPException(status_code=404, detail="行程不存在")
    return crud.list_records_by_trip(db, trip_id)


@app.get("/api/alerts", response_model=List[schemas.Alert], tags=["预警管理"])
def list_alerts(
    status: Optional[AlertStatus] = Query(None),
    trip_date: Optional[date] = Query(None),
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
):
    return crud.list_alerts(db, status=status, trip_date=trip_date, skip=skip, limit=limit)


@app.patch("/api/alerts/{alert_id}", response_model=schemas.Alert, tags=["预警管理"])
def resolve_alert(alert_id: int, obj_in: schemas.AlertUpdate, db: Session = Depends(get_db)):
    obj = crud.update_alert(db, alert_id, obj_in)
    if not obj:
        raise HTTPException(status_code=404, detail="预警不存在")
    return obj


@app.get("/api/stats/daily", response_model=schemas.DailyStats, tags=["统计分析"])
def get_daily_stats(
    stat_date: date = Query(..., description="统计日期 YYYY-MM-DD"),
    db: Session = Depends(get_db),
):
    return crud.compute_daily_stats(db, stat_date)


@app.get("/api/stats/dates", response_model=List[date], tags=["统计分析"])
def list_available_dates(db: Session = Depends(get_db)):
    return crud.list_dates_with_data(db)


@app.get("/api/stats/range", tags=["统计分析"])
def get_stats_range(
    start_date: date = Query(...),
    end_date: date = Query(...),
    db: Session = Depends(get_db),
):
    from datetime import timedelta
    result = []
    d = start_date
    while d <= end_date:
        result.append(crud.compute_daily_stats(db, d))
        d += timedelta(days=1)
    total_trips = sum(s.total_trips for s in result)
    total_completed = sum(s.completed_trips for s in result)
    total_disconnect = sum(s.disconnection_count for s in result)
    total_ever_disconnect = sum(s.ever_disconnection_count for s in result)
    total_in_progress = sum(s.in_progress_count for s in result)
    overall_rate = (total_completed / total_trips * 100) if total_trips > 0 else 0.0
    return {
        "daily": result,
        "summary": {
            "start_date": start_date,
            "end_date": end_date,
            "days": len(result),
            "total_trips": total_trips,
            "total_completed": total_completed,
            "total_disconnection": total_disconnect,
            "total_ever_disconnection": total_ever_disconnect,
            "total_in_progress": total_in_progress,
            "overall_completion_rate": round(overall_rate, 2),
        },
    }


@app.get("/api/accountability", tags=["追责管理"])
def list_accountability(
    status: Optional[AccountabilityStatus] = Query(None, description="按状态筛选"),
    responsible_person: Optional[str] = Query(None, description="按责任人筛选"),
    stop_name: Optional[str] = Query(None, description="按站点筛选"),
    disconnection_type: Optional[DisconnectionType] = Query(None, description="按脱节类型筛选"),
    trip_date: Optional[date] = Query(None, description="按行程日期筛选"),
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
):
    records = crud.list_accountability_records(
        db,
        status=status,
        responsible_person=responsible_person,
        stop_name=stop_name,
        disconnection_type=disconnection_type,
        trip_date=trip_date,
        skip=skip,
        limit=limit,
    )
    return [schemas.AccountabilityRecordWithNames.from_orm(r) for r in records]


@app.get("/api/accountability/{record_id}", tags=["追责管理"])
def get_accountability(record_id: int, db: Session = Depends(get_db)):
    obj = crud.get_accountability(db, record_id)
    if not obj:
        raise HTTPException(status_code=404, detail="追责记录不存在")
    return schemas.AccountabilityRecordWithNames.from_orm(obj)


@app.post("/api/accountability", response_model=schemas.AccountabilityRecord, tags=["追责管理"])
def create_accountability(
    obj_in: schemas.AccountabilityRecordCreate, db: Session = Depends(get_db)
):
    return crud.create_accountability_record(db, obj_in)


@app.put("/api/accountability/{record_id}/submit", tags=["追责管理"])
def submit_accountability(
    record_id: int,
    obj_in: schemas.AccountabilityRecordSubmit,
    db: Session = Depends(get_db),
):
    try:
        obj = crud.submit_accountability(db, record_id, obj_in)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not obj:
        raise HTTPException(status_code=404, detail="追责记录不存在")
    return schemas.AccountabilityRecordWithNames.from_orm(obj)


@app.put("/api/accountability/{record_id}/review", tags=["追责管理"])
def review_accountability(
    record_id: int,
    obj_in: schemas.AccountabilityRecordReview,
    db: Session = Depends(get_db),
):
    try:
        obj = crud.review_accountability(db, record_id, obj_in)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not obj:
        raise HTTPException(status_code=404, detail="追责记录不存在")
    return schemas.AccountabilityRecordWithNames.from_orm(obj)


@app.get("/api/stats/disconnection", response_model=schemas.DisconnectionStats, tags=["统计分析"])
def get_disconnection_stats(
    start_date: date = Query(..., description="开始日期 YYYY-MM-DD"),
    end_date: date = Query(..., description="结束日期 YYYY-MM-DD"),
    db: Session = Depends(get_db),
):
    return crud.compute_disconnection_stats(db, start_date, end_date)


@app.post("/api/seed", tags=["系统"])
def seed_demo_data(db: Session = Depends(get_db)):
    from .seed import run_seed
    stats = run_seed(db)
    return {"message": "种子数据生成成功", "stats": stats}
