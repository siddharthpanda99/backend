"""
Logs Module Routes
-------------------
API routes for centralized log management including collection, search, analysis, and retention.

Provides endpoints for:
- Log Collection: Configure, start, stop, status
- Log Search: Simple query, DSL, tail, field stats, aggregations
- Log Analysis: Anomaly detection, pattern mining, correlation
- Log Retention: Policy configuration, execution, archival, verification
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Body
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/logs", tags=["Logs"])


# =============================================================================
# Request/Response Models
# =============================================================================


# --- Collection Models ---


class LogSourceConfig(BaseModel):
    name: str
    source_type: str = Field(
        ...,
        description="file, stdin, http, syslog, database, kafka, kubernetes, journald",
    )
    config: Dict[str, Any] = Field(default_factory=dict)
    parser: str = "json"
    parser_config: Dict[str, Any] = Field(default_factory=dict)
    enrichment: List[Dict[str, Any]] = Field(default_factory=list)
    filters: List[Dict[str, Any]] = Field(default_factory=list)
    output_type: str = "elasticsearch"
    output_config: Dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class OutputConfig(BaseModel):
    type: str = Field(..., description="kafka, elasticsearch, file, stdout, callback")
    brokers: List[str] = Field(default_factory=list)
    topic: str = "logs.raw"
    compression: str = "snappy"
    batch_size: int = 1000
    flush_interval: int = 1
    path: Optional[str] = None
    rotation: str = "daily"
    compression: str = "gzip"
    url: Optional[str] = None
    index_pattern: str = "logs-*"
    bulk_size: int = 5000
    bulk_interval: int = 5


class ProcessingConfig(BaseModel):
    enrichment: List[Dict[str, Any]] = Field(default_factory=list)
    filtering: List[Dict[str, Any]] = Field(default_factory=list)
    parsing: List[Dict[str, Any]] = Field(default_factory=list)
    parser_fallback: List[str] = Field(
        default_factory=lambda: ["json", "nginx", "apache", "syslog", "rfc5424"]
    )


class CollectorConfigureRequest(BaseModel):
    sources: List[LogSourceConfig]
    output: OutputConfig
    processing: ProcessingConfig


class CollectorConfigureResponse(BaseModel):
    configured: bool
    source_count: int
    error: Optional[str] = None


class CollectorStatusResponse(BaseModel):
    running: bool
    source_count: int
    active_sources: int
    total_records: int
    total_bytes: int
    sources: List[Dict[str, Any]]


class LogParseRequest(BaseModel):
    raw_log: str
    format: str = "json"
    custom_pattern: Optional[str] = None
    timestamp_format: Optional[str] = None
    timestamp_field: Optional[str] = None


class LogParseResponse(BaseModel):
    parsed: bool
    data: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[str] = None
    format_used: Optional[str] = None


class ParserCreateRequest(BaseModel):
    pattern: str
    timestamp_format: Optional[str] = None
    timestamp_field: Optional[str] = None


class ParserCreateResponse(BaseModel):
    parser_id: str
    pattern: str
    error: Optional[str] = None


# --- Search Models ---


class SearchRequest(BaseModel):
    query: str
    index: Optional[str] = None
    time_range: Optional[Dict[str, str]] = None
    size: int = Field(default=100, ge=1, le=10000)
    sort: Optional[List[Dict[str, Any]]] = None
    filters: Optional[Dict[str, Any]] = None
    aggregations: Optional[Dict[str, Any]] = None


class SearchDSLRequest(BaseModel):
    query: Dict[str, Any]
    index: Optional[str] = None
    size: int = Field(default=50, ge=1, le=10000)
    highlight: Optional[Dict[str, Any]] = None


class TailRequest(BaseModel):
    index: Optional[str] = None
    filter: Optional[Dict[str, Any]] = None
    follow: bool = True
    interval: int = Field(default=2, ge=1, le=60)


class FieldStatsRequest(BaseModel):
    field: str
    index: Optional[str] = None
    time_range: Optional[Dict[str, str]] = None
    size: int = Field(default=100, ge=1, le=1000)


class TermsAggregationRequest(BaseModel):
    field: str
    index: Optional[str] = None
    time_range: Optional[Dict[str, str]] = None
    size: int = Field(default=20, ge=1, le=1000)
    filters: Optional[Dict[str, Any]] = None


class DateHistogramAggregationRequest(BaseModel):
    field: str = "@timestamp"
    interval: str = "1h"
    index: Optional[str] = None
    time_range: Optional[Dict[str, str]] = None
    filters: Optional[Dict[str, Any]] = None
    format: str = "yyyy-MM-dd HH:mm"


class HistogramAggregationRequest(BaseModel):
    field: str
    interval: int = Field(default=100, ge=1)
    index: Optional[str] = None
    time_range: Optional[Dict[str, str]] = None
    filters: Optional[Dict[str, Any]] = None


class StatsAggregationRequest(BaseModel):
    field: str
    index: Optional[str] = None
    time_range: Optional[Dict[str, str]] = None
    filters: Optional[Dict[str, Any]] = None


class CardinalityAggregationRequest(BaseModel):
    field: str
    index: Optional[str] = None
    time_range: Optional[Dict[str, str]] = None
    filters: Optional[Dict[str, Any]] = None
    precision_threshold: int = Field(default=3000, ge=1)


class MultiAggregationRequest(BaseModel):
    aggregations: List[Dict[str, Any]]
    index: Optional[str] = None
    time_range: Optional[Dict[str, str]] = None
    filters: Optional[Dict[str, Any]] = None


class IndexTemplateRequest(BaseModel):
    template_name: str = "logs-template"


class ILMPolicyRequest(BaseModel):
    policy_name: str = "logs-policy"


class RolloverRequest(BaseModel):
    alias: str = "logs-write"
    conditions: Optional[Dict[str, Any]] = None


class IndexStatsRequest(BaseModel):
    index: str = "logs-*"


class IndexDeleteRequest(BaseModel):
    index: str


class DeadLetterReprocessRequest(BaseModel):
    queue_name: str = "logs-dead-letter"
    max_entries: int = Field(default=1000, ge=1, le=10000)


# --- Analysis Models ---


class AnomalyAlgorithmConfig(BaseModel):
    name: str
    type: str = Field(..., description="statistical, isolation_forest")
    metric: str
    threshold: float = 3.0
    window: str = "5m"
    min_samples: int = 10
    group_by: List[str] = Field(default_factory=list)
    contamination: float = 0.01
    n_estimators: int = 100
    features: List[str] = Field(default_factory=list)


class AnomalyDetectionRequest(BaseModel):
    index: str
    time_range: str = "24h"
    algorithms: Optional[List[AnomalyAlgorithmConfig]] = None


class PatternDetectionRequest(BaseModel):
    index: str
    time_range: str = "24h"
    min_occurrences: int = Field(default=10, ge=1)
    algorithms: Optional[List[str]] = None


class CorrelationRequest(BaseModel):
    index: str
    metrics_index: Optional[str] = None
    time_range: str = "1h"
    correlation_method: str = Field(
        default="pearson", pattern="^(pearson|spearman|cross_correlation)$"
    )
    log_filters: Optional[Dict[str, Any]] = None
    metric_filters: Optional[Dict[str, Any]] = None


class FullAnalysisRequest(BaseModel):
    index: str
    time_range: str = "24h"


# --- Retention Models ---


class RetentionPolicyConfig(BaseModel):
    name: str
    index_pattern: str
    condition: str = "age < 7d"
    action: str = Field(default="move", pattern="^(move|delete|archive|read_only)$")
    target_tier: Optional[str] = None
    archive_config: Optional[Dict[str, Any]] = None
    replication: int = 1
    compression: Optional[str] = None
    immutable: bool = False
    legal_hold_field: Optional[str] = None
    enabled: bool = True
    schedule: str = "0 3 * * *"
    timezone: str = "UTC"
    dry_run_default: bool = True


class RetentionConfigureRequest(BaseModel):
    policies: List[RetentionPolicyConfig]


class RetentionExecuteRequest(BaseModel):
    dry_run: bool = True


class ArchiveRequest(BaseModel):
    index_pattern: str
    destination: str = Field(..., description="s3://bucket/path/ or gs://bucket/path/")
    format: str = Field(default="parquet", pattern="^(parquet|jsonl|csv)$")
    compression: str = Field(default="snappy")
    partition_by: str = "year/month/day"
    start_time: Optional[str] = None
    end_time: Optional[str] = None


class VerifyArchiveRequest(BaseModel):
    archive_path: str
    checks: Optional[List[str]] = None


# --- Response Models ---


class SearchResponse(BaseModel):
    hits: List[Dict[str, Any]]
    total: int
    max_score: Optional[float] = None
    aggregations: Dict[str, Any] = Field(default_factory=dict)
    took_ms: int
    timed_out: bool


class AggregationResult(BaseModel):
    field: str
    buckets: List[Dict[str, Any]]
    sum_other_doc_count: Optional[int] = None


class DateHistogramResult(BaseModel):
    interval: str
    buckets: List[Dict[str, Any]]


class HistogramResult(BaseModel):
    field: str
    interval: int
    buckets: List[Dict[str, Any]]


class StatsResult(BaseModel):
    field: str
    count: int
    min: Optional[float] = None
    max: Optional[float] = None
    avg: Optional[float] = None
    sum: Optional[float] = None


class CardinalityResult(BaseModel):
    field: str
    cardinality: int


class MultiAggregationResult(BaseModel):
    aggregations: Dict[str, Any]


class IndexStatsResult(BaseModel):
    indices: List[Dict[str, Any]]


class RetentionExecuteResponse(BaseModel):
    policies_applied: int
    indices_processed: int
    bytes_freed: str
    duration_ms: int
    errors: List[str]
    dry_run: bool


class ArchiveResponse(BaseModel):
    job_id: str
    status: str
    indices_processed: int
    total_documents: int
    total_bytes: int
    files_created: int


class VerifyResult(BaseModel):
    verified: bool
    checks: Dict[str, Any]
    details: Dict[str, Any]


class AnomalyResult(BaseModel):
    algorithm: str
    timestamp: str
    service: Optional[str] = None
    metric: str
    value: float
    expected: float
    severity: str
    description: str


class PatternResult(BaseModel):
    type: str
    pattern: Optional[List[str]] = None
    sequence: Optional[List[str]] = None
    support: float = 0.0
    confidence: float = 0.0
    count: int = 0
    cluster_id: Optional[int] = None
    size: int = 0
    centroid: str = ""
    labels: List[str] = Field(default_factory=list)
    avg_time_between: Optional[str] = None


class CorrelationResult(BaseModel):
    log_field: str
    metric: str
    correlation: float
    lag_seconds: int = 0
    p_value: Optional[float] = None


class AnalysisResponse(BaseModel):
    anomalies: List[AnomalyResult] = Field(default_factory=list)
    patterns: List[PatternResult] = Field(default_factory=list)
    correlations: List[CorrelationResult] = Field(default_factory=list)


# =============================================================================
# Collection Endpoints
# =============================================================================


@router.post("/collection/configure", response_model=CollectorConfigureResponse)
async def configure_collector(request: CollectorConfigureRequest):
    """Configure the log collector with sources, output, and processing pipeline."""
    try:
        from common_lib.modules.observability.logs import LogCollector

        collector = LogCollector()
        result = await collector.configure(
            sources=[s.model_dump() for s in request.sources],
            output=request.output.model_dump(),
            processing=request.processing.model_dump(),
        )
        return CollectorConfigureResponse(**result)
    except Exception as e:
        logger.error(f"Failed to configure collector: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/collection/start", response_model=Dict[str, Any])
async def start_collector():
    """Start log collection from all configured sources."""
    try:
        from common_lib.modules.observability.logs import LogCollector

        collector = LogCollector()
        return await collector.start()
    except Exception as e:
        logger.error(f"Failed to start collector: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/collection/stop", response_model=Dict[str, Any])
async def stop_collector():
    """Stop log collection gracefully."""
    try:
        from common_lib.modules.observability.logs import LogCollector

        collector = LogCollector()
        return await collector.stop()
    except Exception as e:
        logger.error(f"Failed to stop collector: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/collection/status", response_model=CollectorStatusResponse)
async def get_collector_status():
    """Get collector status and per-source statistics."""
    try:
        from common_lib.modules.observability.logs import LogCollector

        collector = LogCollector()
        return await collector.get_status()
    except Exception as e:
        logger.error(f"Failed to get collector status: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/collection/stream-stats")
async def stream_collector_stats():
    """Stream real-time collection statistics."""
    try:
        from common_lib.modules.observability.logs import LogCollector

        collector = LogCollector()
        # Return current stats snapshot (streaming is async generator)
        return await collector.get_status()
    except Exception as e:
        logger.error(f"Failed to stream collector stats: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# =============================================================================
# Parser Endpoints
# =============================================================================


@router.post("/parser/parse", response_model=LogParseResponse)
async def parse_log(request: LogParseRequest):
    """Parse a log line in the specified format."""
    try:
        from common_lib.modules.observability.logs import LogParser

        parser = LogParser()
        result = await parser.parse(
            raw_log=request.raw_log,
            format=request.format,
            custom_pattern=request.custom_pattern,
            timestamp_format=request.timestamp_format,
            timestamp_field=request.timestamp_field,
        )
        return LogParseResponse(**result)
    except Exception as e:
        logger.error(f"Failed to parse log: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/parser/create", response_model=ParserCreateResponse)
async def create_parser(request: ParserCreateRequest):
    """Create a custom regex parser."""
    try:
        from common_lib.modules.observability.logs import LogParser

        parser = LogParser()
        result = await parser.create_parser(
            pattern=request.pattern,
            timestamp_format=request.timestamp_format,
            timestamp_field=request.timestamp_field,
        )
        return ParserCreateResponse(**result)
    except Exception as e:
        logger.error(f"Failed to create parser: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# =============================================================================
# Search Endpoints
# =============================================================================


@router.post("/search", response_model=SearchResponse)
async def search_logs(request: SearchRequest):
    """Simple log search with query string, time range, filters, and aggregations."""
    try:
        from common_lib.modules.observability.logs import LogSearchEngine

        engine = LogSearchEngine()
        return await engine.search(
            query=request.query,
            index=request.index,
            time_range=request.time_range,
            size=request.size,
            sort=request.sort,
            filters=request.filters,
            aggregations=request.aggregations,
        )
    except Exception as e:
        logger.error(f"Search failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/search/dsl", response_model=SearchResponse)
async def search_logs_dsl(request: SearchDSLRequest):
    """Full Elasticsearch DSL query for advanced log search."""
    try:
        from common_lib.modules.observability.logs import LogSearchEngine

        engine = LogSearchEngine()
        return await engine.search_dsl(
            query=request.query,
            index=request.index,
            size=request.size,
            highlight=request.highlight,
        )
    except Exception as e:
        logger.error(f"DSL search failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/search/tail")
async def tail_logs(request: TailRequest):
    """Real-time log tail using search_after pagination."""
    try:
        from common_lib.modules.observability.logs import LogSearchEngine

        engine = LogSearchEngine()
        # Get one batch from the async generator
        async for batch in engine.tail(
            index=request.index,
            filter=request.filter,
            follow=request.follow,
            interval=request.interval,
        ):
            return batch
        return {"logs": [], "has_more": False}
    except Exception as e:
        logger.error(f"Tail failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/search/field-stats", response_model=Dict[str, Any])
async def get_field_stats(request: FieldStatsRequest):
    """Get field cardinality and top values for faceted search."""
    try:
        from common_lib.modules.observability.logs import LogSearchEngine

        engine = LogSearchEngine()
        return await engine.get_field_stats(
            field=request.field,
            index=request.index,
            time_range=request.time_range,
            size=request.size,
        )
    except Exception as e:
        logger.error(f"Field stats failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# =============================================================================
# Aggregation Endpoints
# =============================================================================


@router.post("/search/aggregations/terms", response_model=AggregationResult)
async def terms_aggregation(request: TermsAggregationRequest):
    """Run terms aggregation on a field (e.g., top services, levels, environments)."""
    try:
        from common_lib.modules.observability.logs import LogSearchEngine

        engine = LogSearchEngine()
        return await engine.terms_aggregation(
            field=request.field,
            index=request.index,
            time_range=request.time_range,
            size=request.size,
            filters=request.filters,
        )
    except Exception as e:
        logger.error(f"Terms aggregation failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/search/aggregations/date-histogram", response_model=DateHistogramResult)
async def date_histogram_aggregation(request: DateHistogramAggregationRequest):
    """Run date histogram aggregation for time-series analysis."""
    try:
        from common_lib.modules.observability.logs import LogSearchEngine

        engine = LogSearchEngine()
        return await engine.date_histogram_aggregation(
            field=request.field,
            interval=request.interval,
            index=request.index,
            time_range=request.time_range,
            filters=request.filters,
            format=request.format,
        )
    except Exception as e:
        logger.error(f"Date histogram aggregation failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/search/aggregations/histogram", response_model=HistogramResult)
async def histogram_aggregation(request: HistogramAggregationRequest):
    """Run histogram aggregation for numeric fields (e.g., duration_ms, bytes)."""
    try:
        from common_lib.modules.observability.logs import LogSearchEngine

        engine = LogSearchEngine()
        return await engine.histogram_aggregation(
            field=request.field,
            interval=request.interval,
            index=request.index,
            time_range=request.time_range,
            filters=request.filters,
        )
    except Exception as e:
        logger.error(f"Histogram aggregation failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/search/aggregations/stats", response_model=StatsResult)
async def stats_aggregation(request: StatsAggregationRequest):
    """Run stats aggregation (min, max, avg, sum, count) for numeric fields."""
    try:
        from common_lib.modules.observability.logs import LogSearchEngine

        engine = LogSearchEngine()
        return await engine.stats_aggregation(
            field=request.field,
            index=request.index,
            time_range=request.time_range,
            filters=request.filters,
        )
    except Exception as e:
        logger.error(f"Stats aggregation failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/search/aggregations/cardinality", response_model=CardinalityResult)
async def cardinality_aggregation(request: CardinalityAggregationRequest):
    """Get unique count (cardinality) of a field."""
    try:
        from common_lib.modules.observability.logs import LogSearchEngine

        engine = LogSearchEngine()
        return await engine.cardinality_aggregation(
            field=request.field,
            index=request.index,
            time_range=request.time_range,
            filters=request.filters,
            precision_threshold=request.precision_threshold,
        )
    except Exception as e:
        logger.error(f"Cardinality aggregation failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/search/aggregations/multi", response_model=MultiAggregationResult)
async def multi_aggregation(request: MultiAggregationRequest):
    """Run multiple aggregations in a single request."""
    try:
        from common_lib.modules.observability.logs import LogSearchEngine

        engine = LogSearchEngine()
        return await engine.multi_aggregation(
            aggregations=request.aggregations,
            index=request.index,
            time_range=request.time_range,
            filters=request.filters,
        )
    except Exception as e:
        logger.error(f"Multi-aggregation failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# =============================================================================
# Index Management Endpoints
# =============================================================================


@router.post("/index/template", response_model=Dict[str, Any])
async def setup_index_template(request: IndexTemplateRequest):
    """Create or update the default logs index template with mappings and settings."""
    try:
        from common_lib.modules.observability.logs.search import (
            logs_index_setup_template,
        )

        return await logs_index_setup_template(request.template_name)
    except Exception as e:
        logger.error(f"Index template setup failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/index/ilm", response_model=Dict[str, Any])
async def setup_ilm_policy(request: ILMPolicyRequest):
    """Create or update the ILM policy for log indices (hot/warm/cold/delete phases)."""
    try:
        from common_lib.modules.observability.logs.search import logs_index_setup_ilm

        return await logs_index_setup_ilm(request.policy_name)
    except Exception as e:
        logger.error(f"ILM policy setup failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/index/rollover", response_model=Dict[str, Any])
async def rollover_index(request: RolloverRequest):
    """Manually trigger index rollover for the write alias."""
    try:
        from common_lib.modules.observability.logs.search import logs_index_rollover

        return await logs_index_rollover(request.alias, request.conditions)
    except Exception as e:
        logger.error(f"Index rollover failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/index/stats", response_model=IndexStatsResult)
async def get_index_stats(request: IndexStatsRequest = Query()):
    """Get statistics for log indices (doc count, store size, etc.)."""
    try:
        from common_lib.modules.observability.logs.search import logs_index_stats

        return await logs_index_stats(request.index)
    except Exception as e:
        logger.error(f"Index stats failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/index", response_model=Dict[str, Any])
async def delete_index(request: IndexDeleteRequest = Query()):
    """Delete indices matching a pattern (use with caution!)."""
    try:
        from common_lib.modules.observability.logs.search import logs_index_delete

        return await logs_index_delete(request.index)
    except Exception as e:
        logger.error(f"Index delete failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# =============================================================================
# Dead Letter Queue Endpoints
# =============================================================================


@router.post("/dead-letter/reprocess", response_model=Dict[str, Any])
async def reprocess_dead_letter(request: DeadLetterReprocessRequest):
    """Reprocess failed log entries from dead letter queue."""
    try:
        from common_lib.modules.observability.logs.search import (
            logs_dead_letter_reprocess,
        )

        return await logs_dead_letter_reprocess(request.queue_name, request.max_entries)
    except Exception as e:
        logger.error(f"Dead letter reprocess failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# =============================================================================
# Analysis Endpoints
# =============================================================================


@router.post("/analysis/anomalies", response_model=Dict[str, Any])
async def detect_anomalies(request: AnomalyDetectionRequest):
    """Detect anomalies in log data using statistical and ML algorithms."""
    try:
        from common_lib.modules.observability.logs import LogAnalyzer

        analyzer = LogAnalyzer()
        return await analyzer.anomaly_detector.detect_anomalies(
            index=request.index,
            time_range=request.time_range,
            algorithms=[a.model_dump() for a in request.algorithms]
            if request.algorithms
            else None,
        )
    except Exception as e:
        logger.error(f"Anomaly detection failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/analysis/patterns", response_model=Dict[str, Any])
async def detect_patterns(request: PatternDetectionRequest):
    """Detect patterns in log data (frequent itemsets, sequences, clusters)."""
    try:
        from common_lib.modules.observability.logs import LogAnalyzer

        analyzer = LogAnalyzer()
        return await analyzer.pattern_detector.detect_patterns(
            index=request.index,
            time_range=request.time_range,
            min_occurrences=request.min_occurrences,
            algorithms=request.algorithms,
        )
    except Exception as e:
        logger.error(f"Pattern detection failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/analysis/correlate", response_model=Dict[str, Any])
async def correlate_logs_metrics(request: CorrelationRequest):
    """Correlate log fields with metrics to find leading indicators."""
    try:
        from common_lib.modules.observability.logs import LogAnalyzer

        analyzer = LogAnalyzer()
        return await analyzer.correlation_analyzer.correlate(
            index=request.index,
            metrics_index=request.metrics_index,
            time_range=request.time_range,
            correlation_method=request.correlation_method,
            log_filters=request.log_filters,
            metric_filters=request.metric_filters,
        )
    except Exception as e:
        logger.error(f"Correlation analysis failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/analysis/full", response_model=AnalysisResponse)
async def full_analysis(request: FullAnalysisRequest):
    """Run full log analysis (anomalies, patterns, correlation)."""
    try:
        from common_lib.modules.observability.logs import LogAnalyzer

        analyzer = LogAnalyzer()
        return await analyzer.full_analysis(
            index=request.index,
            time_range=request.time_range,
        )
    except Exception as e:
        logger.error(f"Full analysis failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# =============================================================================
# Retention Endpoints
# =============================================================================


@router.post("/retention/configure", response_model=Dict[str, Any])
async def configure_retention(request: RetentionConfigureRequest):
    """Configure retention policies."""
    try:
        from common_lib.modules.observability.logs import RetentionManager

        manager = RetentionManager()
        return await manager.configure([p.model_dump() for p in request.policies])
    except Exception as e:
        logger.error(f"Retention configure failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/retention/execute", response_model=RetentionExecuteResponse)
async def execute_retention(request: RetentionExecuteRequest):
    """Execute all retention policies."""
    try:
        from common_lib.modules.observability.logs import RetentionManager

        manager = RetentionManager()
        return await manager.execute(request.dry_run)
    except Exception as e:
        logger.error(f"Retention execute failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/retention/archive", response_model=ArchiveResponse)
async def archive_indices(request: ArchiveRequest):
    """Archive indices to object storage (S3/GCS)."""
    try:
        from common_lib.modules.observability.logs import Archiver

        archiver = Archiver()
        return await archiver.archive(
            index_pattern=request.index_pattern,
            destination=request.destination,
            format=request.format,
            compression=request.compression,
            partition_by=request.partition_by,
            start_time=request.start_time,
            end_time=request.end_time,
        )
    except Exception as e:
        logger.error(f"Archive failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/retention/verify", response_model=VerifyResult)
async def verify_archive(request: VerifyArchiveRequest):
    """Verify archive integrity (checksums, row counts, schema)."""
    try:
        from common_lib.modules.observability.logs import Archiver

        archiver = Archiver()
        return await archiver.verify_archive(request.archive_path, request.checks)
    except Exception as e:
        logger.error(f"Archive verification failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# =============================================================================
# Module Exports
# =============================================================================


__all__ = ["router"]
