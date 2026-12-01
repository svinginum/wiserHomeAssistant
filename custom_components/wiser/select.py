""" select.py """
import logging
import asyncio
from .const import (
    DATA,
    DOMAIN,
    HOT_WATER,
    MANUFACTURER,
)

from .helpers import get_device_name, get_unique_id, get_identifier, hub_error_handler, flatten_device_list, get_single_device, get_room_device_info
from .schedules import WiserScheduleEntity

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, config_entry, async_add_entities):
    """Set up Wiser climate device."""
    data = hass.data[DOMAIN][config_entry.entry_id][DATA]
    wiser_selects = []

    if data.wiserhub.hotwater and not data.enable_hw_climate:
        _LOGGER.debug("Setting up Hot Water mode select")
        wiser_selects.extend([WiserHotWaterModeSelect(data)])

    # Add SmartPlugs (if any)
    if data.wiserhub.devices.smartplugs.count > 0:
        _LOGGER.debug("Setting up Smartplug mode select")
        for plug in data.wiserhub.devices.smartplugs.all:
            wiser_selects.extend([WiserSmartPlugModeSelect(data, plug.id)])
            if plug.is_led_indicator_supported:
                wiser_selects.extend([WiserSmartPlugLedIndicatorSelect(data, plug.id, device=plug)])

    if data.wiserhub.devices.lights.count > 0:
        _LOGGER.debug("Setting up Light mode select")
        for light in flatten_device_list(data.wiserhub.devices.lights.all):
            try:
                _LOGGER.debug(f"Processing light select: ID={light.id}, Name={light.name}")
                wiser_selects.extend([WiserLightModeSelect(data, light.id, device=light)])
                if light.is_led_indicator_supported:
                    wiser_selects.extend([WiserLightLedIndicatorSelect(data, light.id, device=light)])
                if light.is_output_mode_supported:
                    wiser_selects.extend([WiserLightOutputModeSelect(data, light.id, device=light)])

                if light.is_dimmable:
                    if light.is_power_on_behaviour_supported:
                        wiser_selects.extend(
                            [WiserLightPowerOnBehaviourSelect(data, light.id, device=light)]
                        )
            except Exception as e:
                _LOGGER.error(f"Error setting up light select for {light.id if hasattr(light, 'id') else 'unknown'}: {e}")

    if data.wiserhub.devices.shutters.count > 0:
        _LOGGER.debug("Setting up Shutter mode select")
        for shutter in data.wiserhub.devices.shutters.all:
            wiser_selects.extend([WiserShutterModeSelect(data, shutter.id)])

    # Add PTCs
    if data.wiserhub.devices.power_tags_c.count > 0:
        for ptc in data.wiserhub.devices.power_tags_c.all:
            wiser_selects.extend([WiserPowerTagCModeSelect(data, ptc.id)])

    async_add_entities(wiser_selects)


class WiserSelectEntity(CoordinatorEntity, SelectEntity):
    def __init__(self, coordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._data = coordinator
        _LOGGER.debug(f"{self._data.wiserhub.system.name} {self.name} initalise")

    async def async_force_update(self, delay: int = 0):
        _LOGGER.debug(f"Hub update initiated by {self.name}")
        if delay:
            asyncio.sleep(delay)
        await self._data.async_refresh()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        _LOGGER.debug(f"{self.name} updating")

    @property
    def name(self):
        """Return Name of device."""
        return f"{get_device_name(self._data, self._device_id)} Mode"

    @property
    def options(self) -> list[str]:
        return self._options

    @property
    def current_option(self) -> str:
        return self._device.mode

    @hub_error_handler
    async def async_select_option(self, option: str) -> None:
        _LOGGER.debug(f"Setting {self.name} to {option}")
        if option in self._options:
            await self.async_set_mode(option)
            await self.async_force_update()
        else:
            _LOGGER.error(
                f"{option} is not a valid {self.name}.  Please choose from {self._options}"
            )

    async def async_set_mode(self, option: str) -> None:
        _LOGGER.debug(f"Setting {self.name} mode to {option}")
        await self._device.set_mode(option)

    @property
    def unique_id(self):
        """Return unique ID of device"""
        endpoint = getattr(self._device, 'endpoint', None) if self._device else None
        return get_unique_id(
            self._data, self._device.product_type, "mode-select", self._device_id, endpoint=endpoint
        )

    @property
    def device_info(self):
        """Return device specific attributes."""
        if self._device and hasattr(self._device, 'room_id'):
            room_info = get_room_device_info(self._data, self._device.room_id)
            if room_info:
                return room_info
        return {
            "name": get_device_name(self._data, self._device_id),
            "identifiers": {(DOMAIN, get_identifier(self._data, self._device_id))},
            "manufacturer": MANUFACTURER,
            "model": self._device.product_type,
            "sw_version": self._device.firmware_version,
            "via_device": (DOMAIN, self._data.wiserhub.system.name),
        }


class WiserHotWaterModeSelect(WiserSelectEntity, WiserScheduleEntity):
    def __init__(self, data) -> None:
        """Initialize the sensor."""
        super().__init__(data)
        self._hotwater = self._data.wiserhub.hotwater
        self._device_id = self._hotwater.id
        self._options = self._hotwater.available_modes
        self._schedule = self._hotwater.schedule
        self._state = self._hotwater.mode

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fetch new state data for the sensor."""
        super()._handle_coordinator_update()
        self._hotwater = self._data.wiserhub.hotwater
        self._schedule = self._hotwater.schedule
        self.async_write_ha_state()

    @property
    def name(self):
        """Return Name of device."""
        return f"{get_device_name(self._data, 0, 'Hot Water')} Mode"

    @property
    def current_option(self) -> str:
        return self._hotwater.mode

    async def async_set_mode(self, option: str) -> None:
        _LOGGER.debug(f"Setting {self.name} mode to {option}")
        if self._hotwater.is_override:
            await self._hotwater.cancel_overrides()
        await self._hotwater.set_mode(option)

    @property
    def unique_id(self):
        """Return unique Id."""
        return get_unique_id(self._data, "hotwater", "mode-select", 0)

    @property
    def device_info(self):
        """Return device specific attributes."""
        return {
            "name": get_device_name(
                self._data, self._data.wiserhub.hotwater.id, "Hot Water"
            ),
            "identifiers": {
                (
                    DOMAIN,
                    get_identifier(
                        self._data, self._data.wiserhub.hotwater.id, "hot_water"
                    ),
                )
            },
            "manufacturer": MANUFACTURER,
            "model": HOT_WATER.title(),
            "via_device": (DOMAIN, self._data.wiserhub.system.name),
        }


class WiserSmartPlugModeSelect(WiserSelectEntity, WiserScheduleEntity):
    def __init__(self, data, smartplug_id) -> None:
        """Initialize the sensor."""
        self._device_id = smartplug_id
        super().__init__(data)
        self._device = self._data.wiserhub.devices.smartplugs.get_by_id(self._device_id)
        self._options = self._device.available_modes
        self._schedule = self._device.schedule

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fetch new state data for the sensor."""
        super()._handle_coordinator_update()
        self._device = self._data.wiserhub.devices.smartplugs.get_by_id(self._device_id)
        self._schedule = self._device.schedule
        self.async_write_ha_state()


class WiserPowerTagCModeSelect(WiserSelectEntity, WiserScheduleEntity):
    def __init__(self, data, powertag_c_id) -> None:
        """Initialize the sensor."""
        self._device_id = powertag_c_id
        super().__init__(data)
        self._device = self._data.wiserhub.devices.power_tags_c.get_by_id(
            self._device_id
        )
        self._options = self._device.available_modes
        self._schedule = self._device.schedule

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fetch new state data for the sensor."""
        super()._handle_coordinator_update()
        self._device = self._data.wiserhub.devices.power_tags_c.get_by_id(
            self._device_id
        )
        self._schedule = self._device.schedule
        self.async_write_ha_state()


class WiserLightModeSelect(WiserSelectEntity, WiserScheduleEntity):
    def __init__(self, data, light_id, device=None) -> None:
        """Initialize the sensor."""
        self._device_id = light_id
        super().__init__(data)
        if device is not None:
            self._device = device
        else:
            self._device = get_single_device(self._data.wiserhub.devices.lights.get_by_id(self._device_id))
        if self._device is None:
            _LOGGER.error(f"No light device found for ID {self._device_id}")
            return
        self._endpoint = getattr(self._device, 'endpoint', None)
        self._options = self._device.available_modes
        self._schedule = self._device.schedule

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fetch new state data for the sensor."""
        super()._handle_coordinator_update()
        device_result = self._data.wiserhub.devices.lights.get_by_id(self._device_id)
        if isinstance(device_result, list) and self._endpoint:
            for dev in device_result:
                if getattr(dev, 'endpoint', None) == self._endpoint:
                    self._device = dev
                    break
        else:
            self._device = get_single_device(device_result)
        if self._device:
            self._schedule = self._device.schedule
        self.async_write_ha_state()


class WiserShutterModeSelect(WiserSelectEntity, WiserScheduleEntity):
    def __init__(self, data, shutter_id) -> None:
        """Initialize the sensor."""
        self._device_id = shutter_id
        super().__init__(data)
        self._device = self._data.wiserhub.devices.shutters.get_by_id(self._device_id)
        self._options = self._device.available_modes
        self._schedule = self._device.schedule

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fetch new state data for the sensor."""
        super()._handle_coordinator_update()
        self._device = self._data.wiserhub.devices.shutters.get_by_id(self._device_id)
        self._schedule = self._device.schedule
        self.async_write_ha_state()


class WiserLightPowerOnBehaviourSelect(WiserSelectEntity):
    def __init__(self, data, light_id, device=None) -> None:
        """Initialize the sensor."""
        self._device_id = light_id
        super().__init__(data)
        if device is not None:
            self._device = device
        else:
            self._device = get_single_device(self._data.wiserhub.devices.lights.get_by_id(self._device_id))
        self._endpoint = getattr(self._device, 'endpoint', None) if self._device else None
        self._options = self._device.available_power_on_behaviour

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fetch new state data for the sensor."""
        super()._handle_coordinator_update()
        device_result = self._data.wiserhub.devices.lights.get_by_id(self._device_id)
        if isinstance(device_result, list) and self._endpoint:
            for dev in device_result:
                if getattr(dev, 'endpoint', None) == self._endpoint:
                    self._device = dev
                    break
        else:
            self._device = get_single_device(device_result)
        if self._device:
            self._options = self._device.available_power_on_behaviour
        self.async_write_ha_state()

    @property
    def unique_id(self):
        """Return unique ID of device."""
        endpoint = getattr(self._device, 'endpoint', None) if self._device else None
        return get_unique_id(
            self._data,
            self._device.product_type,
            "power_on_behaviour_select",
            self._device_id,
            endpoint=endpoint,
        )

    @property
    def name(self):
        """Return Name of device."""
        return f"{get_device_name(self._data, self._device_id)} Power On Behaviour"

    @property
    def current_option(self) -> str:
        return self._device.power_on_behaviour

    @hub_error_handler
    async def async_select_option(self, option: str) -> None:
        _LOGGER.debug(f"Setting {self.name} to {option}")
        if option in self._options:
            await self._device.set_power_on_behaviour(option)
            await self.async_force_update()
        else:
            _LOGGER.error(
                f"{option} is not a valid {self.name}.  Please choose from {self._options}"
            )


class WiserSmartPlugLedIndicatorSelect(WiserSelectEntity):
    """LED indicator mode for a smart plug (only where the hub supports it)."""

    def __init__(self, data, smartplug_id, device=None) -> None:
        """Initialise the LED indicator select."""
        self._device_id = smartplug_id
        super().__init__(data)
        if device is not None:
            self._device = device
        else:
            self._device = self._data.wiserhub.devices.smartplugs.get_by_id(self._device_id)
        self._options = self._device.available_led_indicator

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fetch new state data for the select."""
        super()._handle_coordinator_update()
        self._device = self._data.wiserhub.devices.smartplugs.get_by_id(self._device_id)
        self._options = self._device.available_led_indicator
        self.async_write_ha_state()

    @property
    def unique_id(self):
        """Return unique ID of device."""
        return get_unique_id(
            self._data,
            self._device.product_type,
            "led-indicator",
            self._device_id,
        )

    @property
    def name(self):
        """Return name of the select."""
        return f"{get_device_name(self._data, self._device_id)} Led Indicator"

    @property
    def current_option(self) -> str:
        return self._device.led_indicator

    @hub_error_handler
    async def async_select_option(self, option: str) -> None:
        _LOGGER.debug(f"Setting {self.name} to {option}")
        if option in self._options:
            await self._device.set_led_indicator(option)
            await self.async_force_update()
        else:
            _LOGGER.error(
                f"{option} is not a valid {self.name}.  Please choose from {self._options}"
            )


class WiserLightOutputModeSelect(WiserSelectEntity):
    """Output mode for dimmable and on/off lights that support it."""

    def __init__(self, data, light_id, device=None) -> None:
        """Initialise the output mode select."""
        self._device_id = light_id
        super().__init__(data)
        if device is not None:
            self._device = device
        else:
            self._device = get_single_device(self._data.wiserhub.devices.lights.get_by_id(self._device_id))
        self._endpoint = getattr(self._device, 'endpoint', None) if self._device else None
        self._options = self._device.available_output_mode

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fetch new state data for the select."""
        super()._handle_coordinator_update()
        device_result = self._data.wiserhub.devices.lights.get_by_id(self._device_id)
        if isinstance(device_result, list) and self._endpoint:
            for dev in device_result:
                if getattr(dev, 'endpoint', None) == self._endpoint:
                    self._device = dev
                    break
        else:
            self._device = get_single_device(device_result)
        if self._device:
            self._options = self._device.available_output_mode
        self.async_write_ha_state()

    @property
    def unique_id(self):
        """Return unique ID of device."""
        endpoint = getattr(self._device, 'endpoint', None) if self._device else None
        return get_unique_id(
            self._data,
            self._device.product_type,
            "output-mode",
            self._device_id,
            endpoint=endpoint,
        )

    @property
    def name(self):
        """Return name of the select."""
        return f"{get_device_name(self._data, self._device_id)} Output Mode"

    @property
    def current_option(self) -> str:
        return self._device.output_mode

    @hub_error_handler
    async def async_select_option(self, option: str) -> None:
        _LOGGER.debug(f"Setting {self.name} to {option}")
        if option in self._options:
            await self._device.set_output_mode(option)
            await self.async_force_update()
        else:
            _LOGGER.error(
                f"{option} is not a valid {self.name}.  Please choose from {self._options}"
            )


class WiserLightLedIndicatorSelect(WiserSelectEntity):
    def __init__(self, data, light_id, device=None) -> None:
        """Initialize the sensor."""
        self._device_id = light_id
        super().__init__(data)
        if device is not None:
            self._device = device
        else:
            self._device = get_single_device(self._data.wiserhub.devices.lights.get_by_id(self._device_id))
        self._endpoint = getattr(self._device, 'endpoint', None) if self._device else None
        self._options = self._device.available_led_indicator

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fetch new state data for the sensor."""
        super()._handle_coordinator_update()
        device_result = self._data.wiserhub.devices.lights.get_by_id(self._device_id)
        if isinstance(device_result, list) and self._endpoint:
            for dev in device_result:
                if getattr(dev, 'endpoint', None) == self._endpoint:
                    self._device = dev
                    break
        else:
            self._device = get_single_device(device_result)
        if self._device:
            self._options = self._device.available_led_indicator
        self.async_write_ha_state()

    @property
    def unique_id(self):
        """Return unique ID of device."""
        endpoint = getattr(self._device, 'endpoint', None) if self._device else None
        return get_unique_id(
            self._data,
            self._device.product_type,
            "led-indicator",
            self._device_id,
            endpoint=endpoint,
        )

    @property
    def name(self):
        """Return Name of device."""
        return f"{get_device_name(self._data, self._device_id)} Led Indicator"

    @property
    def current_option(self) -> str:
        return self._device.led_indicator

    @hub_error_handler
    async def async_select_option(self, option: str) -> None:
        _LOGGER.debug(f"Setting {self.name} to {option}")
        if option in self._options:
            await self._device.set_led_indicator(option)
            await self.async_force_update()
        else:
            _LOGGER.error(
                f"{option} is not a valid {self.name}.  Please choose from {self._options}"
            )
