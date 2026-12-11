"""Infrastructure Monitoring API endpoints.

Provides REST API for host, container, and cloud infrastructure monitoring.
"""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime, timedelta

router = APIRouter(prefix="/infrastructure", tags=["Infrastructure Monitoring"])


# =============================================================================
# Response Models
# =============================================================================


class HostResponse(BaseModel):
    """Response model for host information."""

    host_id: str
    name: str
    ip: Optional[str] = None
    labels: dict = {}
    status: str
    last_seen: Optional[datetime] = None
    created_at: datetime


class HostMetricResponse(BaseModel):
    """Response model for host metric values."""

    host_id: str
    metric_name: str
    value: float
    labels: dict = {}
    timestamp: datetime


class HostListResponse(BaseModel):
    """Response model for host list."""

    hosts: List[HostResponse]


class ContainerResponse(BaseModel):
    """Response model for container information."""

    container_id: str
    name: str
    pod_name: Optional[str] = None
    namespace: Optional[str] = None
    image: Optional[str] = None
    labels: dict = {}
    status: str
    created_at: datetime


class ContainerMetricResponse(BaseModel):
    """Response model for container metric values."""

    container_id: str
    metric_name: str
    value: float
    labels: dict = {}
    timestamp: datetime


class CloudResourceResponse(BaseModel):
    """Response model for cloud resources."""

    id: str
    name: str
    type: str
    region: Optional[str] = None
    status: Optional[str] = None
    tags: dict = {}


class CloudMetricResponse(BaseModel):
    """Response model for cloud metric values."""

    resource_id: str
    metric_name: str
    value: float
    unit: Optional[str] = None
    timestamp: datetime
    labels: dict = {}


# =============================================================================
# Host Monitoring Endpoints
# =============================================================================


@router.get(
    "/hosts", summary="List all monitored hosts", response_model=HostListResponse
)
async def list_hosts(
    status: Optional[str] = Query(None, description="Filter by host status"),
):
    """List all registered hosts for monitoring."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.infrastructure import create_host_collector
    from common_lib.modules.observability.storage import get_observability_storage
    from common_lib.modules.observability.flags import is_enabled

    if not is_enabled("observability.infrastructure_enabled") or not is_enabled(
        "observability.infrastructure.hosts_enabled"
    ):
        raise HTTPException(status_code=404, detail="Host monitoring not enabled")

    storage = await get_observability_storage()
    collector = create_host_collector(storage)

    hosts = []
    for host_id, config in collector._hosts.items():
        if status and config.get("status") != status:
            continue
        hosts.append(
            HostResponse(
                host_id=config["host_id"],
                name=config["name"],
                ip=config.get("ip"),
                labels=config.get("labels", {}),
                status=config.get("status", "unknown"),
                last_seen=config.get("last_scrape"),
                created_at=datetime.now(timezone.utc),  # Placeholder
            )
        )

    return HostListResponse(hosts=hosts)


@router.get("/hosts/{host_id}", summary="Get host details", response_model=HostResponse)
async def get_host(host_id: str):
    """Get details for a specific monitored host."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.infrastructure import create_host_collector
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.infrastructure_enabled") or not is_enabled(
        "observability.infrastructure.hosts_enabled"
    ):
        raise HTTPException(status_code=404, detail="Host monitoring not enabled")

    storage = await get_observability_storage()
    collector = create_host_collector(storage)

    config = collector._hosts.get(host_id)
    if not config:
        raise HTTPException(status_code=404, detail=f"Host {host_id} not found")

    return HostResponse(
        host_id=config["host_id"],
        name=config["name"],
        ip=config.get("ip"),
        labels=config.get("labels", {}),
        status=config.get("status", "unknown"),
        last_seen=config.get("last_scrape"),
        created_at=datetime.now(timezone.utc),
    )


@router.get("/hosts/{host_id}/metrics", summary="Get host metrics")
async def get_host_metrics(
    host_id: str,
    metric_name: Optional[str] = Query(None, description="Specific metric name"),
    start_time: Optional[datetime] = Query(None),
    end_time: Optional[datetime] = Query(None),
    limit: int = Query(100, ge=1, le=1000),
):
    """Get metrics for a specific host."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.infrastructure_enabled") or not is_enabled(
        "observability.infrastructure.hosts_enabled"
    ):
        raise HTTPException(status_code=404, detail="Host monitoring not enabled")

    storage = await get_observability_storage()

    metrics = await storage.query_host_metrics(
        host_id=host_id,
        metric_name=metric_name,
        start_time=start_time,
        end_time=end_time,
        limit=limit,
    )

    return [
        HostMetricResponse(
            host_id=m.host_id,
            metric_name=m.metric_name,
            value=m.value,
            labels=m.labels_json,
            timestamp=m.timestamp,
        )
        for m in metrics
    ]


@router.get("/hosts/{host_id}/status", summary="Get host health status")
async def get_host_status(host_id: str):
    """Get current health status of a monitored host."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.infrastructure import create_host_collector
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.infrastructure_enabled") or not is_enabled(
        "observability.infrastructure.hosts_enabled"
    ):
        raise HTTPException(status_code=404, detail="Host monitoring not enabled")

    storage = await get_observability_storage()
    collector = create_host_collector(storage)

    config = collector._hosts.get(host_id)
    if not config:
        raise HTTPException(status_code=404, detail=f"Host {host_id} not found")

    return {
        "host_id": host_id,
        "name": config["name"],
        "status": config.get("status", "unknown"),
        "last_scrape": config.get("last_scrape"),
        "url": config.get("url"),
    }


# =============================================================================
# Container Monitoring Endpoints
# =============================================================================


@router.get("/containers", summary="List all monitored containers")
async def list_containers(
    status: Optional[str] = Query(None, description="Filter by container status"),
    namespace: Optional[str] = Query(None, description="Filter by namespace"),
):
    """List all monitored containers."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.infrastructure import (
        create_container_collector,
    )
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.infrastructure_enabled") or not is_enabled(
        "observability.infrastructure.containers_enabled"
    ):
        raise HTTPException(status_code=404, detail="Container monitoring not enabled")

    storage = await get_observability_storage()
    collector = create_container_collector(storage)

    # Get containers from storage
    containers = await storage.list_containers(
        status=status,
        namespace=namespace,
    )

    return [
        ContainerResponse(
            container_id=c.container_id,
            name=c.name,
            pod_name=c.pod_name,
            namespace=c.namespace,
            image=c.image,
            labels=c.labels_json,
            status=c.status,
            created_at=c.created_at,
        )
        for c in containers
    ]


@router.get("/containers/{container_id}", summary="Get container details")
async def get_container(container_id: str):
    """Get details for a specific monitored container."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.infrastructure_enabled") or not is_enabled(
        "observability.infrastructure.containers_enabled"
    ):
        raise HTTPException(status_code=404, detail="Container monitoring not enabled")

    storage = await get_observability_storage()
    container = await storage.get_container(container_id)
    if not container:
        raise HTTPException(
            status_code=404, detail=f"Container {container_id} not found"
        )

    return ContainerResponse(
        container_id=container.container_id,
        name=container.name,
        pod_name=container.pod_name,
        namespace=container.namespace,
        image=container.image,
        labels=container.labels_json,
        status=container.status,
        created_at=container.created_at,
    )


@router.get("/containers/{container_id}/metrics", summary="Get container metrics")
async def get_container_metrics(
    container_id: str,
    metric_name: Optional[str] = Query(None),
    start_time: Optional[datetime] = Query(None),
    end_time: Optional[datetime] = Query(None),
    limit: int = Query(100, ge=1, le=1000),
):
    """Get metrics for a specific container."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.infrastructure_enabled") or not is_enabled(
        "observability.infrastructure.containers_enabled"
    ):
        raise HTTPException(status_code=404, detail="Container monitoring not enabled")

    storage = await get_observability_storage()

    metrics = await storage.query_container_metrics(
        container_id=container_id,
        metric_name=metric_name,
        start_time=start_time,
        end_time=end_time,
        limit=limit,
    )

    return [
        ContainerMetricResponse(
            container_id=m.container_id,
            metric_name=m.metric_name,
            value=m.value,
            labels=m.labels_json,
            timestamp=m.timestamp,
        )
        for m in metrics
    ]


# =============================================================================
# Cloud Provider Metrics Endpoints
# =============================================================================


@router.get("/cloud/providers", summary="List configured cloud providers")
async def list_cloud_providers():
    """List all configured cloud providers."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.infrastructure import create_cloud_manager
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.infrastructure_enabled") or not is_enabled(
        "observability.cloud_enabled"
    ):
        raise HTTPException(status_code=404, detail="Cloud monitoring not enabled")

    storage = await get_observability_storage()
    manager = create_cloud_manager(
        storage=storage,
        aws_config={"region": "us-east-1"},
        gcp_config={"project_id": "my-project"},
        azure_config={"subscription_id": "my-subscription"},
    )

    return {
        "providers": manager.list_providers(),
    }


@router.get(
    "/cloud/providers/{provider_name}/resources", summary="List cloud resources"
)
async def list_cloud_resources(
    provider_name: str,
    resource_type: str = Query(
        ..., description="Type of resource (ec2, rds, lambda, etc.)"
    ),
):
    """List resources for a cloud provider."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.infrastructure import create_cloud_manager
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.infrastructure_enabled") or not is_enabled(
        "observability.cloud_enabled"
    ):
        raise HTTPException(status_code=404, detail="Cloud monitoring not enabled")

    storage = await get_observability_storage()
    manager = create_cloud_manager(
        storage=storage,
        aws_config={"region": "us-east-1"},
        gcp_config={"project_id": "my-project"},
        azure_config={"subscription_id": "my-subscription"},
    )

    provider = manager.get_provider(provider_name)
    if not provider:
        raise HTTPException(
            status_code=404, detail=f"Provider {provider_name} not found"
        )

    resources = await provider.list_resources(resource_type)

    return {
        "provider": provider_name,
        "resource_type": resource_type,
        "resources": resources,
    }


@router.get(
    "/cloud/providers/{provider_name}/metrics", summary="Get cloud provider metrics"
)
async def get_cloud_metrics(
    provider_name: str,
    resource_ids: Optional[List[str]] = Query(None),
    metric_names: Optional[List[str]] = Query(None),
    period: int = Query(300, ge=60, description="Aggregation period in seconds"),
):
    """Get metrics from a cloud provider."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.infrastructure import create_cloud_manager
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.infrastructure_enabled") or not is_enabled(
        "observability.cloud_enabled"
    ):
        raise HTTPException(status_code=404, detail="Cloud monitoring not enabled")

    storage = await get_observability_storage()
    manager = create_cloud_manager(
        storage=storage,
        aws_config={"region": "us-east-1"},
        gcp_config={"project_id": "my-project"},
        azure_config={"subscription_id": "my-subscription"},
    )

    provider = manager.get_provider(provider_name)
    if not provider:
        raise HTTPException(
            status_code=404, detail=f"Provider {provider_name} not found"
        )

    metrics = await provider.collect_metrics(
        resource_ids=resource_ids,
        metric_names=metric_names,
        period=period,
    )

    return [
        CloudMetricResponse(
            resource_id=m.host_id,
            metric_name=m.metric_name,
            value=m.value,
            unit=m.labels_json.get("unit", ""),
            timestamp=m.timestamp,
            labels=m.labels_json,
        )
        for m in metrics
    ]


@router.post(
    "/cloud/providers/{provider_name}/collect", summary="Trigger metrics collection"
)
async def trigger_cloud_collection(
    provider_name: str,
    resource_ids: Optional[List[str]] = None,
    metric_names: Optional[List[str]] = None,
    period: int = Query(300, ge=60, description="Aggregation period in seconds"),
):
    """Trigger metrics collection from a cloud provider."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.infrastructure import create_cloud_manager
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.infrastructure_enabled") or not is_enabled(
        "observability.cloud_enabled"
    ):
        raise HTTPException(status_code=404, detail="Cloud monitoring not enabled")

    storage = await get_observability_storage()
    manager = create_cloud_manager(
        storage=storage,
        aws_config={"region": "us-east-1"},
        gcp_config={"project_id": "my-project"},
        azure_config={"subscription_id": "my-subscription"},
    )

    count = await manager.collect_from_provider(
        provider_name=provider_name,
        resource_ids=resource_ids,
        metric_names=metric_names,
        period=period,
    )

    return {"provider": provider_name, "metrics_collected": count}


# =============================================================================
# Infrastructure Health & Status
# =============================================================================


@router.get("/health", summary="Infrastructure monitoring health status")
async def infrastructure_health():
    """Check if infrastructure monitoring is healthy and enabled."""
    from common_lib.modules.observability.flags import is_enabled

    infrastructure_enabled = is_enabled("observability.infrastructure_enabled")
    hosts_enabled = is_enabled("observability.infrastructure.hosts_enabled")
    containers_enabled = is_enabled("observability.infrastructure.containers_enabled")
    cloud_enabled = is_enabled("observability.cloud_enabled")
    aws_enabled = is_enabled("observability.aws_enabled")
    gcp_enabled = is_enabled("observability.gcp_enabled")
    azure_enabled = is_enabled("observability.azure_enabled")

    return {
        "status": "healthy" if infrastructure_enabled else "disabled",
        "infrastructure": {
            "enabled": infrastructure_enabled,
            "hosts": hosts_enabled,
            "containers": containers_enabled,
            "cloud": {
                "enabled": cloud_enabled,
                "aws": aws_enabled,
                "gcp": gcp_enabled,
                "azure": azure_enabled,
            },
        },
    }


@router.get("/health/ready", summary="Infrastructure monitoring readiness check")
async def infrastructure_ready():
    """Check if infrastructure monitoring is ready to serve requests."""
    from common_lib.modules.observability.flags import is_enabled

    if not is_enabled("observability.infrastructure_enabled"):
        raise HTTPException(
            status_code=503, detail="Infrastructure monitoring not ready: disabled"
        )

    if not is_enabled("observability.metrics_enabled"):
        raise HTTPException(
            status_code=503, detail="Infrastructure not ready: metrics disabled"
        )

    return {"ready": True}
