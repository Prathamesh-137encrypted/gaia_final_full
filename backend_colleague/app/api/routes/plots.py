"""Plot CRUD routes scoped to authenticated farm memberships."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, require_farm_membership
from app.api.schemas.farms import PlotCreate, PlotOut, PlotUpdate
from app.domain.auth import AuthenticatedUser
from app.infrastructure.database.models import Plot
from app.infrastructure.database.repositories import PlotRepository

router = APIRouter(prefix="/farms/{farm_id}/plots", tags=["plots"])


def _plot_out(p: Plot) -> PlotOut:
    return PlotOut(
        id=p.id,
        farm_id=p.farm_id,
        name=p.name,
        crop_name=p.crop_name,
        area_ha=p.area_ha,
        latitude=p.latitude,
        longitude=p.longitude,
        metadata=dict(p.meta or {}),
        created_at=p.created_at,
        updated_at=p.updated_at,
    )


@router.post("", response_model=PlotOut, status_code=201)
def create_plot(
    farm_id: str,
    body: PlotCreate,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> PlotOut:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="farm_admin")
    plot = PlotRepository(session).create(
        farm_id=farm_id,
        name=body.name,
        crop_name=body.crop_name,
        area_ha=body.area_ha,
        latitude=body.latitude,
        longitude=body.longitude,
        meta=body.metadata,
    )
    session.commit()
    return _plot_out(plot)


@router.get("", response_model=list[PlotOut])
def list_plots(
    farm_id: str,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[PlotOut]:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="viewer")
    return [_plot_out(p) for p in PlotRepository(session).list_for_farm(farm_id)]


@router.get("/{plot_id}", response_model=PlotOut)
def get_plot(
    farm_id: str,
    plot_id: str,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> PlotOut:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="viewer")
    plot = PlotRepository(session).get_for_farm(farm_id, plot_id)
    if plot is None:
        raise HTTPException(404, "Plot not found.")
    return _plot_out(plot)


@router.patch("/{plot_id}", response_model=PlotOut)
def update_plot(
    farm_id: str,
    plot_id: str,
    body: PlotUpdate,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> PlotOut:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="farm_admin")
    plot = PlotRepository(session).get_for_farm(farm_id, plot_id)
    if plot is None:
        raise HTTPException(404, "Plot not found.")
    if body.name is not None:
        plot.name = body.name.strip()
    if body.crop_name is not None:
        plot.crop_name = body.crop_name.strip() or None
    if body.area_ha is not None:
        plot.area_ha = body.area_ha
    if body.latitude is not None:
        plot.latitude = body.latitude
    if body.longitude is not None:
        plot.longitude = body.longitude
    if body.metadata is not None:
        plot.meta = dict(body.metadata)
    session.commit()
    return _plot_out(plot)
