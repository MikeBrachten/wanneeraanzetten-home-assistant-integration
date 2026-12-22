"""Common account device information."""

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, NAME, SETTINGS_URL
from .coordinator import WanneerAanzettenCoordinator


def account_device_info(account_id: str) -> dict:
    """Describe the linked account as a service device."""
    return dict(
        identifiers={(DOMAIN, account_id)},
        name=NAME,
        manufacturer=NAME,
        entry_type=DeviceEntryType.SERVICE,
        configuration_url=SETTINGS_URL,
    )


class WanneerAanzettenEntity(CoordinatorEntity[WanneerAanzettenCoordinator]):
    """An entity associated with the linked account."""

    _attr_has_entity_name = True

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(**account_device_info(self.coordinator.account_id))
