"""Dashboard REST API endpoints (Phase 5).

Provides CRUD operations for dashboards, panels, and folders.
Supports Grafana-compatible JSON import/export.
"""

from datetime import datetime, timezone
from typing import Any, Optional, List
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel

router = APIRouter(prefix="/dashboards", tags=["Monitoring Dashboards"])


# =============================================================================
# Request/Response Models
# =============================================================================


class PanelTargetRequest(BaseModel):
    expr: str
    legend_format: Optional[str] = None
    interval: Optional[str] = None
    step: Optional[int] = None
    ref_id: str = "A"


class PanelOptionsRequest(BaseModel):
    lines: bool = True
    fill: float = 0.1
    linewidth: int = 1
    points: bool = False
    pointradius: int = 2
    thresholds: list = []
    colors: list = []
    reduce: str = "last"
    color_mode: str = "value"
    graph_mode: str = "none"
    justify_mode: str = "auto"
    orientation: str = "auto"
    legend: dict = {}
    tooltip: dict = {}


class GridPosRequest(BaseModel):
    x: int = 0
    y: int = 0
    w: int = 6
    h: int = 4


class PanelRequest(BaseModel):
    title: str
    description: str = ""
    type: str = "graph"
    targets: list = []
    options: dict = {}
    grid_pos: GridPosRequest = GridPosRequest()
    datasource: Optional[str] = "prometheus"
    interval: Optional[str] = None
    max_data_points: int = 1000
    transparent: bool = False
    repeat: Optional[str] = None
    repeat_direction: str = "h"


class PanelResponse(BaseModel):
    id: str
    dashboard_id: str
    title: str
    description: str
    type: str
    targets: list
    options: dict
    grid_pos: dict
    datasource: Optional[str]
    interval: Optional[str]
    max_data_points: int
    transparent: bool
    repeat: Optional[str]
    repeat_direction: str
    created_at: datetime
    updated_at: datetime
    created_by: Optional[str] = None


class PanelCreateRequest(BaseModel):
    dashboard_id: UUID
    title: str
    description: str = ""
    type: str = "graph"
    targets: list = []
    options: dict = {}
    grid_pos: GridPosRequest = GridPosRequest()
    datasource: Optional[str] = "prometheus"
    interval: Optional[str] = None
    max_data_points: int = 1000


class DashboardRequest(BaseModel):
    uid: str
    title: str
    description: str = ""
    tags: list = []
    timezone: str = "utc"
    refresh: str = "10s"
    time_from: str = "now-1h"
    time_to: str = "now"
    panels: list = []
    folder_uid: Optional[str] = None
    folder_title: Optional[str] = None


class DashboardResponse(BaseModel):
    id: str
    uid: str
    title: str
    description: str
    tags: list
    timezone: str
    refresh: str
    time_from: str
    time_to: str
    panels: list
    version: int
    folder_uid: Optional[str]
    folder_title: Optional[str]
    created_at: datetime
    updated_at: datetime
    created_by: Optional[str] = None
    updated_by: Optional[str] = None


class DashboardListResponse(BaseModel):
    dashboards: list[DashboardResponse]
    total: int
    page: int
    per_page: int


class DashboardCreateRequest(BaseModel):
    uid: str
    title: str
    description: str = ""
    tags: list = []
    timezone: str = "utc"
    refresh: str = "10s"
    time_from: str = "now-1h"
    time_to: str = "now"
    panels: list = []
    folder_uid: Optional[str] = None
    folder_title: Optional[str] = None


class DashboardUpdateRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[list] = None
    timezone: Optional[str] = None
    refresh: Optional[str] = None
    time_from: Optional[str] = None
    time_to: Optional[str] = None
    panels: Optional[list] = None
    folder_uid: Optional[str] = None
    folder_title: Optional[str] = None


class FolderRequest(BaseModel):
    uid: str
    title: str
    description: str = ""
    parent_uid: Optional[str] = None


class FolderResponse(BaseModel):
    id: str
    uid: str
    title: str
    description: str
    parent_uid: Optional[str]
    created_at: datetime
    updated_at: datetime
    created_by: Optional[str] = None


# =============================================================================
# Dashboard Endpoints
# =============================================================================


@router.get("", summary="List all dashboards", response_model=DashboardListResponse)
async def list_dashboards(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    folder_uid: Optional[str] = Query(None),
    tag: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
):
    """List all dashboards with pagination and filters."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.dashboards_enabled"):
        raise HTTPException(status_code=404, detail="Dashboards not enabled")

    storage = await get_observability_storage()

    # TODO: Implement pagination and filtering in storage
    dashboards = await storage.list_dashboards(
        folder_uid=folder_uid,
        tag=tag,
        search=search,
        limit=per_page,
        offset=(page - 1) * per_page,
    )

    total = await storage.count_dashboards(
        folder_uid=folder_uid, tag=tag, search=search
    )

    return DashboardListResponse(
        dashboards=[
            DashboardResponse(
                id=str(d.id),
                uid=d.uid,
                title=d.title,
                description=d.description,
                tags=d.tags,
                timezone=d.timezone,
                refresh=d.refresh,
                time_from=d.time_from,
                time_to=d.time_to,
                panels=d.panels,
                version=d.version,
                folder_uid=d.folder_uid,
                folder_title=d.folder_title,
                created_at=d.created_at,
                updated_at=d.updated_at,
                created_by=d.created_by,
                updated_by=d.updated_by,
            )
            for d in dashboards
        ],
        total=total,
        page=page,
        per_page=per_page,
    )


@router.post(
    "",
    summary="Create a new dashboard",
    response_model=DashboardResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_dashboard(request: DashboardCreateRequest):
    """Create a new dashboard."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.dashboards_enabled"):
        raise HTTPException(status_code=404, detail="Dashboards not enabled")

    storage = await get_observability_storage()

    # Check if UID already exists
    existing = await storage.get_dashboard_by_uid(request.uid)
    if existing:
        raise HTTPException(
            status_code=400, detail=f"Dashboard with UID {request.uid} already exists"
        )

    # Create dashboard
    dashboard_data = request.model_dump()
    dashboard = await storage.create_dashboard(dashboard_data)

    return DashboardResponse(
        id=str(dashboard.id),
        uid=dashboard.uid,
        title=dashboard.title,
        description=dashboard.description,
        tags=dashboard.tags,
        timezone=dashboard.timezone,
        refresh=dashboard.refresh,
        time_from=dashboard.time_from,
        time_to=dashboard.time_to,
        panels=dashboard.panels,
        version=dashboard.version,
        folder_uid=dashboard.folder_uid,
        folder_title=dashboard.folder_title,
        created_at=dashboard.created_at,
        updated_at=dashboard.updated_at,
        created_by=dashboard.created_by,
        updated_by=dashboard.updated_by,
    )


@router.get(
    "/{dashboard_uid}",
    summary="Get a dashboard by UID",
    response_model=DashboardResponse,
)
async def get_dashboard(dashboard_uid: str):
    """Get a dashboard by UID."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.dashboards_enabled"):
        raise HTTPException(status_code=404, detail="Dashboards not enabled")

    storage = await get_observability_storage()
    dashboard = await storage.get_dashboard_by_uid(dashboard_uid)
    if not dashboard:
        raise HTTPException(status_code=404, detail="Dashboard not found")

    return DashboardResponse(
        id=str(dashboard.id),
        uid=dashboard.uid,
        title=dashboard.title,
        description=dashboard.description,
        tags=dashboard.tags,
        timezone=dashboard.timezone,
        refresh=dashboard.refresh,
        time_from=dashboard.time_from,
        time_to=dashboard.time_to,
        panels=dashboard.panels,
        version=dashboard.version,
        folder_uid=dashboard.folder_uid,
        folder_title=dashboard.folder_title,
        created_at=dashboard.created_at,
        updated_at=dashboard.updated_at,
        created_by=dashboard.created_by,
        updated_by=dashboard.updated_by,
    )


@router.patch(
    "/{dashboard_uid}", summary="Update a dashboard", response_model=DashboardResponse
)
async def update_dashboard(dashboard_uid: str, request: DashboardUpdateRequest):
    """Update a dashboard."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.dashboards_enabled"):
        raise HTTPException(status_code=404, detail="Dashboards not enabled")

    storage = await get_observability_storage()
    dashboard = await storage.get_dashboard_by_uid(dashboard_uid)
    if not dashboard:
        raise HTTPException(status_code=404, detail="Dashboard not found")

    update_data = request.model_dump(exclude_unset=True)
    updated = await storage.update_dashboard(dashboard.id, update_data)

    return DashboardResponse(
        id=str(updated.id),
        uid=updated.uid,
        title=updated.title,
        description=updated.description,
        tags=updated.tags,
        timezone=updated.timezone,
        refresh=updated.refresh,
        time_from=updated.time_from,
        time_to=updated.time_to,
        panels=updated.panels,
        version=updated.version,
        folder_uid=updated.folder_uid,
        folder_title=updated.folder_title,
        created_at=updated.created_at,
        updated_at=updated.updated_at,
        created_by=updated.created_by,
        updated_by=updated.updated_by,
    )


@router.delete(
    "/{dashboard_uid}",
    summary="Delete a dashboard",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_dashboard(dashboard_uid: str):
    """Delete a dashboard."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.dashboards_enabled"):
        raise HTTPException(status_code=404, detail="Dashboards not enabled")

    storage = await get_observability_storage()
    deleted = await storage.delete_dashboard_by_uid(dashboard_uid)
    if not deleted:
        raise HTTPException(status_code=404, detail="Dashboard not found")


# =============================================================================
# Panel Endpoints
# =============================================================================


@router.post(
    "/{dashboard_uid}/panels",
    summary="Add a panel to a dashboard",
    response_model=PanelResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_panel(dashboard_uid: str, request: PanelCreateRequest):
    """Add a new panel to a dashboard."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.dashboards_enabled"):
        raise HTTPException(status_code=404, detail="Dashboards not enabled")

    storage = await get_observability_storage()
    dashboard = await storage.get_dashboard_by_uid(dashboard_uid)
    if not dashboard:
        raise HTTPException(status_code=404, detail="Dashboard not found")

    panel_data = request.model_dump()
    panel_data["dashboard_id"] = dashboard.id
    panel = await storage.create_panel(panel_data)

    return PanelResponse(
        id=str(panel.id),
        dashboard_id=str(panel.dashboard_id),
        title=panel.title,
        description=panel.description,
        type=panel.type,
        targets=panel.targets,
        options=panel.options,
        grid_pos=panel.grid_pos,
        datasource=panel.datasource,
        interval=panel.interval,
        max_data_points=panel.max_data_points,
        transparent=panel.transparent,
        repeat=panel.repeat,
        repeat_direction=panel.repeat_direction,
        created_at=panel.created_at,
        updated_at=panel.updated_at,
        created_by=panel.created_by,
    )


@router.get(
    "/{dashboard_uid}/panels",
    summary="List panels for a dashboard",
    response_model=list[PanelResponse],
)
async def list_panels(dashboard_uid: str):
    """List all panels in a dashboard."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.dashboards_enabled"):
        raise HTTPException(status_code=404, detail="Dashboards not enabled")

    storage = await get_observability_storage()
    dashboard = await storage.get_dashboard_by_uid(dashboard_uid)
    if not dashboard:
        raise HTTPException(status_code=404, detail="Dashboard not found")

    panels = await storage.get_panels_by_dashboard(dashboard.id)
    return [
        PanelResponse(
            id=str(p.id),
            dashboard_id=str(p.dashboard_id),
            title=p.title,
            description=p.description,
            type=p.type,
            targets=p.targets,
            options=p.options,
            grid_pos=p.grid_pos,
            datasource=p.datasource,
            interval=p.interval,
            max_data_points=p.max_data_points,
            transparent=p.transparent,
            repeat=p.repeat,
            repeat_direction=p.repeat_direction,
            created_at=p.created_at,
            updated_at=p.updated_at,
            created_by=p.created_by,
        )
        for p in panels
    ]


@router.get(
    "/{dashboard_uid}/panels/{panel_id}",
    summary="Get a specific panel",
    response_model=PanelResponse,
)
async def get_panel(dashboard_uid: str, panel_id: UUID):
    """Get a specific panel by ID."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.dashboards_enabled"):
        raise HTTPException(status_code=404, detail="Dashboards not enabled")

    storage = await get_observability_storage()
    panel = await storage.get_panel(panel_id)
    if not panel or panel.dashboard_id != dashboard_uid:
        raise HTTPException(status_code=404, detail="Panel not found")

    return PanelResponse(
        id=str(panel.id),
        dashboard_id=str(panel.dashboard_id),
        title=panel.title,
        description=panel.description,
        type=panel.type,
        targets=panel.targets,
        options=panel.options,
        grid_pos=panel.grid_pos,
        datasource=panel.datasource,
        interval=panel.interval,
        max_data_points=panel.max_data_points,
        transparent=panel.transparent,
        repeat=panel.repeat,
        repeat_direction=panel.repeat_direction,
        created_at=panel.created_at,
        updated_at=panel.updated_at,
        created_by=panel.created_by,
    )


@router.patch(
    "/{dashboard_uid}/panels/{panel_id}",
    summary="Update a panel",
    response_model=PanelResponse,
)
async def update_panel(dashboard_uid: str, panel_id: UUID, request: PanelCreateRequest):
    """Update a panel."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.dashboards_enabled"):
        raise HTTPException(status_code=404, detail="Dashboards not enabled")

    storage = await get_observability_storage()
    panel = await storage.get_panel(panel_id)
    if not panel or panel.dashboard_id != dashboard_uid:
        raise HTTPException(status_code=404, detail="Panel not found")

    update_data = request.model_dump(exclude_unset=True)
    updated = await storage.update_panel(panel_id, update_data)

    return PanelResponse(
        id=str(updated.id),
        dashboard_id=str(updated.dashboard_id),
        title=updated.title,
        description=updated.description,
        type=updated.type,
        targets=updated.targets,
        options=updated.options,
        grid_pos=updated.grid_pos,
        datasource=updated.datasource,
        interval=updated.interval,
        max_data_points=updated.max_data_points,
        transparent=updated.transparent,
        repeat=updated.repeat,
        repeat_direction=updated.repeat_direction,
        created_at=updated.created_at,
        updated_at=updated.updated_at,
        created_by=updated.created_by,
    )


@router.delete(
    "/{dashboard_uid}/panels/{panel_id}",
    summary="Delete a panel",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_panel(dashboard_uid: str, panel_id: UUID):
    """Delete a panel from a dashboard."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.dashboards_enabled"):
        raise HTTPException(status_code=404, detail="Dashboards not enabled")

    storage = await get_observability_storage()
    panel = await storage.get_panel(panel_id)
    if not panel or panel.dashboard_id != dashboard_uid:
        raise HTTPException(status_code=404, detail="Panel not found")

    await storage.delete_panel(panel_id)


# =============================================================================
# Folder Endpoints
# =============================================================================


@router.get("/folders", summary="List all dashboard folders")
async def list_folders():
    """List all dashboard folders."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.dashboards_enabled"):
        raise HTTPException(status_code=404, detail="Dashboards not enabled")

    storage = await get_observability_storage()
    folders = await storage.list_folders()

    return [
        FolderResponse(
            id=str(f.id),
            uid=f.uid,
            title=f.title,
            description=f.description,
            parent_uid=f.parent_uid,
            created_at=f.created_at,
            updated_at=f.updated_at,
            created_by=f.created_by,
        )
        for f in folders
    ]


@router.post(
    "/folders",
    summary="Create a new folder",
    response_model=FolderResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_folder(request: FolderRequest):
    """Create a new dashboard folder."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.dashboards_enabled"):
        raise HTTPException(status_code=404, detail="Dashboards not enabled")

    storage = await get_observability_storage()
    folder = await storage.create_folder(request.model_dump())
    return FolderResponse(
        id=str(folder.id),
        uid=folder.uid,
        title=folder.title,
        description=folder.description,
        parent_uid=folder.parent_uid,
        created_at=folder.created_at,
        updated_at=folder.updated_at,
        created_by=folder.created_by,
    )


@router.get(
    "/folders/{folder_uid}", summary="Get a folder", response_model=FolderResponse
)
async def get_folder(folder_uid: str):
    """Get a folder by UID."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.dashboards_enabled"):
        raise HTTPException(status_code=404, detail="Dashboards not enabled")

    storage = await get_observability_storage()
    folder = await storage.get_folder_by_uid(folder_uid)
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found")

    return FolderResponse(
        id=str(folder.id),
        uid=folder.uid,
        title=folder.title,
        description=folder.description,
        parent_uid=folder.parent_uid,
        created_at=folder.created_at,
        updated_at=folder.updated_at,
        created_by=folder.created_by,
    )


# =============================================================================
# Grafana Import/Export
# =============================================================================


@router.post("/import/grafana", summary="Import dashboard from Grafana JSON")
async def import_grafana_dashboard(
    grafana_json: dict,
    folder_uid: Optional[str] = None,
    overwrite: bool = False,
):
    """Import a dashboard from Grafana JSON format."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.dashboards import grafana_import

    if not is_enabled("observability.dashboards_enabled"):
        raise HTTPException(status_code=404, detail="Dashboards not enabled")

    result = await grafana_import.import_dashboard(grafana_json, folder_uid, overwrite)
    return {"imported": True, "dashboard_uid": result.uid}


@router.get(
    "/{dashboard_uid}/export/grafana", summary="Export dashboard to Grafana JSON"
)
async def export_grafana_dashboard(dashboard_uid: str):
    """Export a dashboard to Grafana JSON format."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.dashboards import grafana_export
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.dashboards_enabled"):
        raise HTTPException(status_code=404, detail="Dashboards not enabled")

    storage = await get_observability_storage()
    dashboard = await storage.get_dashboard_by_uid(dashboard_uid)
    if not dashboard:
        raise HTTPException(status_code=404, detail="Dashboard not found")

    grafana_json = await grafana_export.export_dashboard(dashboard)
    return grafana_json


@router.get("/{dashboard_uid}/versions", summary="List dashboard versions")
async def list_dashboard_versions(dashboard_uid: str):
    """List all saved versions of a dashboard."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.dashboards_enabled"):
        raise HTTPException(status_code=404, detail="Dashboards not enabled")

    storage = await get_observability_storage()
    dashboard = await storage.get_dashboard_by_uid(dashboard_uid)
    if not dashboard:
        raise HTTPException(status_code=404, detail="Dashboard not found")

    snapshots = await storage.get_dashboard_snapshots(dashboard.id)
    return [
        {
            "version": s.version,
            "created_at": s.created_at,
            "created_by": s.created_by,
            "message": s.message,
        }
        for s in snapshots
    ]


@router.post(
    "/{dashboard_uid}/restore/{version}",
    summary="Restore dashboard to a previous version",
)
async def restore_dashboard_version(dashboard_uid: str, version: int):
    """Restore a dashboard to a previous version."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.storage import get_observability_storage

    if not is_enabled("observability.dashboards_enabled"):
        raise HTTPException(status_code=404, detail="Dashboards not enabled")

    storage = await get_observability_storage()
    restored = await storage.restore_dashboard_version(dashboard_uid, version)
    return {"restored": True, "version": version}


__all__ = [
    "router",
]
