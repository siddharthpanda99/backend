"""Logs API endpoints."""
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime, timedelta

router = APIRouter(prefix="/logs", tags=["Monitoring Logs"])


class LogEntryResponse(BaseModel):
    """Response model for log entries."""
    id: str
    timestamp: datetime
    service_name: str
    level: str
    message: str
    labels_json: str
    trace_id: Optional[str] = None
    span_id: Optional[str] = None
    source: str
    parser: str


class LogSearchRequest(BaseModel):
    """Request model for log search."""
    query: Optional[str] = None
    service_name: Optional[str] = None
    level: Optional[str] = None
    trace_id: Optional[str] = None
    span_id: Optional[str] = None
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    limit: int = Query(100, ge=1, le=1000)
    offset: int = Query(0, ge=0)


class LogStatsResponse(BaseModel):
    """Response model for log statistics."""
    total_logs: int
    levels_distribution: dict
    services: List[str]
    time_range: dict


class LogTailRequest(BaseModel):
    """Request model for log tailing."""
    service_name: Optional[str] = None
    level: Optional[str] = None
    since: str = "5m"
    limit: int = Query(100, ge=1, le=1000)


class PatternDetectionRequest(BaseModel):
    """Request model for pattern detection."""
    query: Optional[str] = None
    service_name: Optional[str] = None
    time_range: str = "24h"
    min_occurrences: int = 10


class PatternResponse(BaseModel):
    """Response model for detected patterns."""
    pattern: str
    count: int
    example: str


class AnomalyDetectionRequest(BaseModel):
    """Request model for anomaly detection."""
    query: Optional[str] = None
    service_name: Optional[str] = None
    time_range: str = "1h"
    algorithm: str = "isolation_forest"
    contamination: float = 0.01


class AnomalyResponse(BaseModel):
    """Response model for detected anomalies."""
    log: dict
    anomaly_score: float
    timestamp: str


class LogMetricsRequest(BaseModel):
    """Request model for log-based metrics extraction."""
    query: Optional[str] = None
    service_name: Optional[str] = None
    patterns: List[dict] = []
    interval: str = "1m"


class LogMetricsResponse(BaseModel):
    """Response model for log-based metrics."""
    timestamp: str
    # Dynamic fields based on patterns


@router.post("/search", summary="Search logs", response_model=List[LogEntryResponse])
async def search_logs(request: LogSearchRequest):
    """Search logs with multiple filters."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_log_search_service
    from common_lib.modules.observability.storage import get_log_storage

    if not is_enabled("observability.logs_enabled"):
        raise HTTPException(status_code=404, detail="Logs not enabled")

    storage = await get_log_storage()
    search_service = await get_log_search_service(storage)

    entries = await search_service.search(
        query=request.query,
        service_name=request.service_name,
        level=request.level,
        trace_id=request.trace_id,
        span_id=request.span_id,
        start_time=request.start_time,
        end_time=request.end_time,
        limit=request.limit,
        offset=request.offset,
    )

    return [
        LogEntryResponse(
            id=entry.id,
            timestamp=entry.timestamp,
            service_name=entry.service_name,
            level=entry.level,
            message=entry.message,
            labels_json=entry.labels_json,
            trace_id=entry.trace_id,
            span_id=entry.span_id,
            source=entry.source,
            parser=entry.parser,
        )
        for entry in entries
    ]


@router.post("/tail", summary="Tail recent logs", response_model=List[LogEntryResponse])
async def tail_logs(request: LogTailRequest):
    """Tail recent logs (similar to tail -f)."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_log_search_service
    from common_lib.modules.observability.storage import get_log_storage

    if not is_enabled("observability.logs_enabled"):
        raise HTTPException(status_code=404, detail="Logs not enabled")

    storage = await get_log_storage()
    search_service = await get_log_search_service(storage)

    entries = await search_service.tail_logs(
        service_name=request.service_name,
        level=request.level,
        since=request.since,
        limit=request.limit,
    )

    return [
        LogEntryResponse(
            id=entry.id,
            timestamp=entry.timestamp,
            service_name=entry.service_name,
            level=entry.level,
            message=entry.message,
            labels_json=entry.labels_json,
            trace_id=entry.trace_id,
            span_id=entry.span_id,
            source=entry.source,
            parser=entry.parser,
        )
        for entry in entries
    )


@router.get("/stream", summary="Stream logs in real-time")
async def stream_logs(
    service_name: Optional[str] = Query(None),
    level: Optional[str] = Query(None),
    since: str = Query("5m"),
    poll_interval: float = Query(1.0, ge=0.1, le=60.0),
):
    """Stream logs in real-time (Server-Sent Events)."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_log_search_service
    from common_lib.modules.observability.storage import get_log_storage
    from fastapi.responses import StreamingResponse

    if not is_enabled("observability.logs_enabled"):
        raise HTTPException(status_code=404, detail="Logs not enabled")

    storage = await get_log_storage()
    search_service = await get_log_search_service(storage)

    async def event_generator():
        async for entry in search_service.get_log_stream(
            service_name=service_name,
            level=level,
            since=since,
            poll_interval=poll_interval,
        ):
            yield f"data: {LogEntryResponse(\n                id=entry.id,\n                timestamp=entry.timestamp,\n                service_name=entry.service_name,\n                level=entry.level,\n                message=entry.message,\n                labels_json=entry.labels_json,\n                trace_id=entry.trace_id,\n                span_id=entry.span_id,\n                source=entry.source,\n                parser=entry.parser,\n            ).model_dump_json()}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        }
    )


@router.get("/stats", summary="Get log statistics", response_model=LogStatsResponse)
async def get_log_stats(
    service_name: Optional[str] = Query(None),
    start_time: Optional[datetime] = Query(None),
    end_time: Optional[datetime] = Query(None),
):
    """Get log statistics for a time range."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_log_search_service
    from common_lib.modules.observability.storage import get_log_storage

    if not is_enabled("observability.logs_enabled"):
        raise HTTPException(status_code=404, detail="Logs not enabled")

    storage = await get_log_storage()
    search_service = await get_log_search_service(storage)

    stats = await search_service.get_log_stats(
        service_name=service_name,
        start_time=start_time,
        end_time=end_time,
    )

    return LogStatsResponse(**stats)


@router.post("/patterns", summary="Detect log patterns", response_model=List[PatternResponse])
async def detect_patterns(request: PatternDetectionRequest):
    """Detect recurring log patterns."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_pattern_detector
    from common_lib.modules.observability.storage import get_log_storage

    if not is_enabled("observability.logs_enabled"):
        raise HTTPException(status_code=404, detail="Logs not enabled")

    storage = await get_log_storage()
    detector = await get_pattern_detector(storage)

    patterns = await detector.detect_patterns(
        query=request.query,
        service_name=request.service_name,
        time_range=request.time_range,
        min_occurrences=request.min_occurrences,
    )

    return [PatternResponse(**p) for p in patterns]


@router.post("/anomalies", summary="Detect log anomalies", response_model=List[AnomalyResponse])
async def detect_anomalies(request: AnomalyDetectionRequest):
    """Detect anomalous log entries."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_anomaly_detector
    from common_lib.modules.observability.storage import get_log_storage

    if not is_enabled("observability.logs_enabled"):
        raise HTTPException(status_code=404, detail="Logs not enabled")

    storage = await get_log_storage()
    detector = await get_anomaly_detector(storage)

    anomalies = await detector.detect_anomalies(
        query=request.query,
        service_name=request.service_name,
        time_range=request.time_range,
        algorithm=request.algorithm,
        contamination=request.contamination,
    )

    return [AnomalyResponse(**a) for a in anomalies]


@router.post("/metrics", summary="Extract metrics from logs", response_model=List[LogMetricsResponse])
async def extract_metrics(request: LogMetricsRequest):
    """Extract metrics from log patterns over time intervals."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_metrics_extractor
    from common_lib.modules.observability.storage import get_log_storage

    if not is_enabled("observability.logs_enabled"):
        raise HTTPException(status_code=404, detail="Logs not enabled")

    storage = await get_log_storage()
    extractor = await get_metrics_extractor(storage)

    metrics = await extractor.extract_metrics(
        query=request.query,
        service_name=request.service_name,
        patterns=request.patterns,
        interval=request.interval,
    )

    return [LogMetricsResponse(**m) for m in metrics]


@router.get("/services", summary="List services with logs")
async def list_services_with_logs(
    start_time: Optional[datetime] = Query(None),
    end_time: Optional[datetime] = Query(None),
):
    """Get list of services that have logs in the time range."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_log_storage

    if not is_enabled("observability.logs_enabled"):
        raise HTTPException(status_code=404, detail="Logs not enabled")

    storage = await get_log_storage()
    services = await storage.get_services_with_logs(
        start_time=start_time,
        end_time=end_time,
    )

    return {"services": services}


@router.get("/levels", summary="Get log level distribution")
async def get_level_distribution(
    service_name: Optional[str] = Query(None),
    start_time: Optional[datetime] = Query(None),
    end_time: Optional[datetime] = Query(None),
):
    """Get count of logs per level."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_log_storage

    if not is_enabled("observability.logs_enabled"):
        raise HTTPException(status_code=404, detail="Logs not enabled")

    storage = await get_log_storage()
    levels = await storage.get_log_levels_distribution(
        service_name=service_name,
        start_time=start_time,
        end_time=end_time,
    )

    return {"levels": levels}