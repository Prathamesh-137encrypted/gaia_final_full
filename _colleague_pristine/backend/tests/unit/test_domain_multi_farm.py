"""Domain & RBAC unit tests: multi-farmer, multi-farm, multi-plot, multi-rover, and auth isolation."""

from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError

from app.config import Settings
from app.domain.auth import AuthenticatedUser, AuthorizationError, AuthorizationService
from app.infrastructure.database.models import Device, FarmMembership
from app.infrastructure.database.repositories import (
    DeviceRepository,
    FarmRepository,
    PlotRepository,
    UserRepository,
)


def test_multi_farmer_multi_farm_multi_plot_and_rover_movement(test_container) -> None:
    with test_container.session_factory() as s:
        users = UserRepository(s)
        farms = FarmRepository(s)
        plots = PlotRepository(s)

        farmer_a = users.create(email="a@farm.local", display_name="Farmer A")
        farmer_b = users.create(email="b@farm.local", display_name="Farmer B")

        farm_1, _ = farms.create_with_owner(owner_user_id=farmer_a.id, name="Farm North")
        farm_2, _ = farms.create_with_owner(owner_user_id=farmer_a.id, name="Farm South")

        plot_1 = plots.create(farm_id=farm_1.id, name="Cotton Block", crop_name="Cotton")
        plot_2 = plots.create(farm_id=farm_1.id, name="Tomato Block", crop_name="Tomato")

        rover_1 = Device(
            farm_id=farm_1.id,
            default_plot_id=plot_1.id,
            external_device_id="rover_001",
            device_type="rover",
            name="Rover One",
        )
        rover_2 = Device(
            farm_id=farm_1.id,
            default_plot_id=plot_2.id,
            external_device_id="rover_002",
            device_type="rover",
            name="Rover Two",
        )
        s.add_all([rover_1, rover_2])
        s.commit()

        assert len(farms.list_for_user(farmer_a.id)) == 2
        assert len(plots.list_for_farm(farm_1.id)) == 2
        assert len(DeviceRepository(s).list_for_farm(farm_1.id)) == 2

        # Rover can be reassigned across plots cleanly
        rover_1.default_plot_id = plot_2.id
        s.commit()
        assert s.get(Device, rover_1.id).default_plot_id == plot_2.id

        # Unique membership enforcement on (user_id, farm_id)
        s.add(FarmMembership(user_id=farmer_a.id, farm_id=farm_1.id, role="viewer"))
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()

        # Cross-farm unauthorized access blocked by AuthorizationService
        authz = AuthorizationService(s)
        auth_b = AuthenticatedUser(farmer_b.id, farmer_b.email, farmer_b.display_name, "test")
        with pytest.raises(AuthorizationError):
            authz.require_farm_access(user=auth_b, farm_id=farm_1.id, min_role="viewer")

        # Grant viewer membership to Farmer B; viewer cannot run operator actions
        farms.add_membership(user_id=farmer_b.id, farm_id=farm_1.id, role="viewer")
        s.commit()
        authz.require_farm_access(user=auth_b, farm_id=farm_1.id, min_role="viewer")
        with pytest.raises(AuthorizationError):
            authz.require_farm_access(user=auth_b, farm_id=farm_1.id, min_role="operator")


def test_dev_auth_forcibly_disabled_outside_development() -> None:
    prod_settings = Settings(gaia_env="production", dev_auth_enabled=True)
    assert prod_settings.dev_auth_enabled is False
    assert prod_settings.is_dev_auth_active is False
