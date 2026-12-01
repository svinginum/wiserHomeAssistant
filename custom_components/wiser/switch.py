""" switch.py
Switch  Platform Device for Wiser Rooms.

https://github.com/asantaga/wiserHomeAssistantPlatform
Angelosantagata@gmail.com
"""

import asyncio
import datetime as dt
import logging
import voluptuous as vol

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.helpers import config_validation as cv
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DATA, DOMAIN, HOT_WATER, MANUFACTURER
from .helpers import (
    get_device_name,
    get_identifier,
    get_room_name,
    get_unique_id,
    hub_error_handler,
    flatten_device_list,
    get_single_device,
    get_room_device_info,
)
from custom_components.wiser.schedules import WiserScheduleEntity

_LOGGER = logging.getLogger(__name__)

ATTR_PLUG_MODE = "plug_mode"
ATTR_HOTWATER_MODE = "hotwater_mode"

SET_PLUG_MODE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_id,
        vol.Required(ATTR_PLUG_MODE, default="Auto"): vol.Coerce(str),
    }
)

WISER_SWITCHES = [
    {
        "name": "Valve Protection",
        "key": "valve_protection_enabled",
        "icon": "mdi:snowflake-alert",
        "type": "system",
    },
    {
        "name": "Eco Mode",
        "key": "eco_mode_enabled",
        "icon": "mdi:leaf",
        "type": "system",
    },
    {
        "name": "Away Mode Affects Hot Water",
        "key": "away_mode_affects_hotwater",
        "icon": "mdi:water",
        "type": "system",
    },
    {
        "name": "Comfort Mode",
        "key": "comfort_mode_enabled",
        "icon": "mdi:sofa",
        "type": "system",
    },
    {
        "name": "Away Mode",
        "key": "away_mode_enabled",
        "icon": "mdi:beach",
        "type": "system",
    },
    {
        "name": "Daylight Saving",
        "key": "automatic_daylight_saving_enabled",
        "icon": "mdi:clock-time-one",
        "type": "system",
    },
    {
        "name": "Summer Comfort Enabled",
        "key": "summer_comfort_enabled",
        "icon": "mdi:sofa",
        "type": "system",
    },
    {
        "name": "Window Detection",
        "key": "window_detection_active",
        "icon": "mdi:window-closed",
        "type": "room",
    },
    {
        "name": "Include In Summer Comfort",
        "key": "include_in_summer_comfort",
        "icon": "mdi:sofa",
        "type": "room",
    },
    {
        "name": "Device Lock",
        "key": "device_lock_enabled",
        "icon": "mdi:lock",
        "type": "device",
    },
    {
        "name": "Identify",
        "key": "identify",
        "icon": "mdi:alarm-light",
        "type": "device",
    },
]


async def async_setup_entry(hass: HomeAssistant, config_entry, async_add_entities):
    """Add the Wiser System Switch entities."""
    data = hass.data[DOMAIN][config_entry.entry_id][DATA]  # Get Handler

    # Add Defined Switches
    wiser_switches = []
    for switch in WISER_SWITCHES:
        if switch["type"] == "room":
            if not data.enable_heating_entities:
                continue
            for room in [
                room for room in data.wiserhub.rooms.all if len(room.devices) > 0
            ]:
                if getattr(room, switch["key"]) is not None:
                    wiser_switches.append(
                        WiserRoomSwitch(
                            data, switch["name"], switch["key"], switch["icon"], room.id
                        )
                    )
        elif (
            switch["type"] == "system"
            and getattr(data.wiserhub.system, switch["key"]) is not None
        ):
            wiser_switches.append(
                WiserSystemSwitch(data, switch["name"], switch["key"], switch["icon"])
            )

        elif switch["type"] == "device":
            for device in [
                device
                for device in data.wiserhub.devices.all
                if hasattr(device, switch["key"])
            ]:
                wiser_switches.append(
                    WiserDeviceSwitch(
                        data, switch["name"], switch["key"], switch["icon"], device.id, device=device
                    )
                )

    # Add Lights (if any)
    for light in flatten_device_list(data.wiserhub.devices.lights.all):
        try:
            wiser_switches.extend(
                [WiserLightAwayActionSwitch(data, light.id, f"Wiser {light.name}", device=light)]
            )
        except Exception as e:
            _LOGGER.error(f"Error setting up light switch for {light.id}: {e}")

    # Add Shutters (if any)
    for shutter in data.wiserhub.devices.shutters.all:
        wiser_switches.extend(
            [WiserShutterAwayActionSwitch(data, shutter.id, f"Wiser {shutter.name}")]
        )
        if data.hub_version == 2:
            wiser_switches.append(
                WiserShutterSummerComfortSwitch(
                    data, shutter.id, f"Wiser {shutter.name}"
                )
            )

    # Add SmartPlugs (if any)
    for plug in data.wiserhub.devices.smartplugs.all:
        wiser_switches.extend(
            [
                WiserSmartPlugSwitch(data, plug.id, f"Wiser {plug.name}"),
                WiserSmartPlugAwayActionSwitch(data, plug.id, f"Wiser {plug.name}"),
            ]
        )

    # Add PTCs
    for ptc in data.wiserhub.devices.power_tags_c.all:
        wiser_switches.extend(
            [
                WiserSmartPlugSwitch(data, ptc.id, f"Wiser {ptc.name}"),
                WiserSmartPlugAwayActionSwitch(data, ptc.id, f"Wiser {ptc.name}"),
            ]
        )

    # Add threshold sensor interacts with room climate switch
    for device in data.wiserhub.devices.all:
        if hasattr(device, "interacts_with_room_climate"):
            wiser_switches.extend(
                [
                    WiserInteractsRoomClimateSwitch(
                        data,
                        device.id,
                        f"Wiser {device.name}",
                        is_threshold=False,
                    ),
                ]
            )
        if hasattr(device, "threshold_sensors"):
            for threshold_sensor in getattr(device, "threshold_sensors"):
                wiser_switches.extend(
                    [
                        WiserInteractsRoomClimateSwitch(
                            data,
                            device.id,
                            f"Wiser {device.name}",
                            is_threshold=True,
                            ancillary_sensor_id=threshold_sensor.id,
                            ancillary_sensor_type=threshold_sensor.quantity,
                        ),
                    ]
                )

    # Add Room passive mode switches
    if data.enable_heating_entities and data.enable_automations_passive_mode:
        for room in data.wiserhub.rooms.all:
            if room.number_of_smartvalves > 0:
                wiser_switches.append(
                    WiserPassiveModeSwitch(
                        hass, data, room.id, f"Wiser Passive Mode {room.name}"
                    )
                )

    # Add hw climate switches
    if data.enable_hw_climate and not data.hw_climate_experimental_mode:
        wiser_switches.append(WiserHWClimateManualHeatSwitch(data, 0, "Manual Heat"))

    # EV chargers (Gen 2 hub publishes these as EVSE equipment)
    evse_collection = getattr(data.wiserhub.devices, "evse", None)
    if evse_collection and evse_collection.count > 0:
        _LOGGER.debug("Setting up EV charger switches")
        for evse in evse_collection.all:
            wiser_switches.append(WiserEVSESwitch(data, evse.id))

    async_add_entities(wiser_switches)

    return True


class WiserSwitch(CoordinatorEntity, SwitchEntity):
    """Switch to set the status of the Wiser Operation Mode (Away/Normal)."""

    def __init__(self, coordinator, name, key, device_type, icon) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._data = coordinator
        self._key = key
        self._icon = icon
        self._name = name
        self._is_on = False
        self._type = device_type
        self._away_temperature = None
        _LOGGER.debug(f"{self._data.wiserhub.system.name} {self.name} init")

    async def async_force_update(self, delay: int = 0):
        _LOGGER.debug(f"Hub update initiated by {self.name}")
        if delay:
            await asyncio.sleep(delay)
        await self._data.async_refresh()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        _LOGGER.debug(f"{self.name} switch update requested")

    @property
    def name(self):
        """Return the name of the Device."""
        return f"{get_device_name(self._data, 0, self._name)}"

    @property
    def icon(self):
        """Return icon."""
        return self._icon

    @property
    def unique_id(self):
        return get_unique_id(self._data, self._type, f"switch-{self._key}", 0)

    @property
    def is_on(self):
        """Return true if device is on."""
        return self._is_on

    @hub_error_handler
    async def async_turn_on(self, **kwargs):
        """Turn the device on."""
        raise NotImplementedError

    @hub_error_handler
    async def async_turn_off(self, **kwargs):
        """Turn the device off."""
        raise NotImplementedError


class WiserEVSESwitch(WiserSwitch):
    """Switch that allows or force-disables EV charging."""

    def __init__(self, data, device_id) -> None:
        """Initialise the EV charger switch."""
        self._device_id = device_id
        super().__init__(data, "EV Charger", "", "evse", "mdi:ev-station")
        self._device = self._data.wiserhub.devices.evse.get_by_id(self._device_id)
        self._is_on = self._device.is_on

    @callback
    def _handle_coordinator_update(self) -> None:
        """Refresh state from the latest equipment record."""
        super()._handle_coordinator_update()
        self._device = self._data.wiserhub.devices.evse.get_by_id(self._device_id)
        self._is_on = self._device.is_on
        self.async_write_ha_state()

    @property
    def name(self):
        """Return the name, per charger."""
        return f"{get_device_name(self._data, self._device_id)} EV Charger"

    @property
    def unique_id(self):
        """Return a unique ID tied to the charger's device id."""
        return get_unique_id(self._data, "switch", "ev-charger", self._device_id)

    @property
    def device_info(self):
        """Return device registry information for the charger."""
        return {
            "name": get_device_name(self._data, self._device_id),
            "identifiers": {(DOMAIN, get_identifier(self._data, self._device_id))},
            "manufacturer": MANUFACTURER,
            "model": self._device.product_type,
            "sw_version": self._device.firmware_version,
            "via_device": (DOMAIN, self._data.wiserhub.system.name),
        }

    @property
    def extra_state_attributes(self):
        """Return the hub's current EV charger control state."""
        return {"control_state": self._device.control_state}

    @hub_error_handler
    async def async_turn_on(self, **kwargs):
        """Return charging control to the Wiser system."""
        await self._device.turn_on()
        await self.async_force_update()

    @hub_error_handler
    async def async_turn_off(self, **kwargs):
        """Force charging consumption off."""
        await self._device.turn_off()
        await self.async_force_update()


class WiserSystemSwitch(WiserSwitch):
    """Switch to set the status of a system switch"""

    def __init__(self, data, name, key, icon) -> None:
        """Initialize the sensor."""
        super().__init__(data, name, key, "system", icon)
        self._away_temperature = None
        self._is_on = getattr(self._data.wiserhub.system, self._key)

    @callback
    def _handle_coordinator_update(self) -> None:
        """Async Update to HA."""
        super()._handle_coordinator_update()
        self._is_on = getattr(self._data.wiserhub.system, self._key)
        if self._name == "Away Mode":
            self._away_temperature = (
                self._data.wiserhub.system.away_mode_target_temperature
            )
        self.async_write_ha_state()

    @hub_error_handler
    async def async_turn_on(self, **kwargs):
        """Turn the device on."""

        fn = getattr(self._data.wiserhub.system, "set_" + self._key)
        await fn(True)
        await self.async_force_update()
        return True

    @hub_error_handler
    async def async_turn_off(self, **kwargs):
        """Turn the device off."""
        fn = getattr(self._data.wiserhub.system, "set_" + self._key)
        await fn(False)
        await self.async_force_update()
        return True

    @property
    def device_info(self):
        """Return device specific attributes."""
        return {
            "name": get_device_name(self._data, 0),
            "identifiers": {(DOMAIN, get_identifier(self._data, 0))},
            "manufacturer": MANUFACTURER,
            "model": self._data.wiserhub.system.product_type,
            "sw_version": self._data.wiserhub.system.firmware_version,
            "via_device": (DOMAIN, self._data.wiserhub.system.name),
        }

    @property
    def extra_state_attributes(self):
        """Return the device state attributes for the attribute card."""
        attrs = {}

        if self._name == "Away Mode":
            attrs["away_mode_temperature"] = self._away_temperature

        if self._name == "Daylight Saving":
            attrs["hub_time"] = self._data.wiserhub.system.hub_time

        return attrs


class WiserRoomSwitch(WiserSwitch):
    """Switch to set the status of a system switch"""

    def __init__(self, data, name, key, icon, room_id) -> None:
        """Initialize the sensor."""
        self._room_id = room_id
        super().__init__(data, name, key, "room", icon)
        self._room = self._data.wiserhub.rooms.get_by_id(self._room_id)
        self._is_on = getattr(self._room, self._key)

    @callback
    def _handle_coordinator_update(self) -> None:
        """Async Update to HA."""
        super()._handle_coordinator_update()
        self._room = self._data.wiserhub.rooms.get_by_id(self._room_id)
        self._is_on = getattr(self._room, self._key)
        self.async_write_ha_state()

    @property
    def name(self):
        """Return the name of the Device."""
        return f"{get_room_name(self._data, self._room_id)} {self._name}"

    @hub_error_handler
    async def async_turn_on(self, **kwargs):
        """Turn the device on."""
        fn = getattr(self._room, "set_" + self._key)
        await fn(True)
        await self.async_force_update()
        return True

    @hub_error_handler
    async def async_turn_off(self, **kwargs):
        """Turn the device off."""
        fn = getattr(self._room, "set_" + self._key)
        await fn(False)
        await self.async_force_update()
        return True

    @property
    def device_info(self):
        """Return device specific attributes."""
        return {
            "name": get_device_name(self._data, self._room_id, "room"),
            "identifiers": {
                (DOMAIN, get_identifier(self._data, self._room_id, "room"))
            },
            "manufacturer": MANUFACTURER,
            "model": "Room",
            "via_device": (DOMAIN, self._data.wiserhub.system.name),
        }

    @property
    def extra_state_attributes(self):
        """Return the device state attributes for the attribute card."""
        attrs = {}
        return attrs


class WiserDeviceSwitch(WiserSwitch):
    """Switch to set the status of a TRV/Roomstat switch"""

    def __init__(self, data, name, key, icon, device_id, device=None) -> None:
        """Initialize the sensor."""
        self._device_id = device_id
        super().__init__(data, name, key, "device-switch", icon)
        if device is not None:
            self._device = device
        else:
            self._device = get_single_device(self._data.wiserhub.devices.get_by_id(self._device_id))
        self._endpoint = getattr(self._device, 'endpoint', None) if self._device else None
        self._is_on = getattr(self._device, self._key)

    @callback
    def _handle_coordinator_update(self) -> None:
        """Async Update to HA."""
        super()._handle_coordinator_update()
        device_result = self._data.wiserhub.devices.get_by_id(self._device_id)
        if isinstance(device_result, list) and self._endpoint:
            for dev in device_result:
                if getattr(dev, 'endpoint', None) == self._endpoint:
                    self._device = dev
                    break
        else:
            self._device = get_single_device(device_result)
        self._is_on = getattr(self._device, self._key)
        self.async_write_ha_state()

    @property
    def name(self):
        """Return the name of the Device."""
        return f"{get_device_name(self._data, self._device_id)} {self._name}"

    @hub_error_handler
    async def async_turn_on(self, **kwargs):
        """Turn the device on."""
        fn = getattr(self._device, "set_" + self._key)
        await fn(True)
        await self.async_force_update()
        return True

    @hub_error_handler
    async def async_turn_off(self, **kwargs):
        """Turn the device off."""
        fn = getattr(self._device, "set_" + self._key)
        await fn(False)
        await self.async_force_update()
        return True

    @property
    def unique_id(self):
        """Return unique Id."""
        return get_unique_id(
            self._data, self._device.product_type, self._name, self._device_id, endpoint=self._endpoint
        )

    @property
    def device_info(self):
        """Return device specific attributes."""
        return {
            "name": get_device_name(self._data, self._device_id),
            "identifiers": {(DOMAIN, get_identifier(self._data, self._device_id))},
            "manufacturer": MANUFACTURER,
            "model": self._device.product_type,
            "sw_version": self._device.firmware_version,
            "via_device": (DOMAIN, self._data.wiserhub.system.name),
        }

    @property
    def extra_state_attributes(self):
        """Return the device state attributes for the attribute card."""
        attrs = {}
        return attrs


class WiserSmartPlugSwitch(WiserSwitch, WiserScheduleEntity):
    """Plug SwitchEntity Class."""

    def __init__(self, data, plugId, name) -> None:
        """Initialize the sensor."""
        self._name = name
        self._device_id = plugId
        super().__init__(data, name, "", "smartplug", "mdi:power-socket-uk")
        self._device = self._data.wiserhub.devices.get_by_id(self._device_id)
        self._schedule = self._device.schedule
        self._is_on = self._device.is_on
        self._optimistic_is_on = None
        self._optimistic_gen = 0
        self._confirmation_task = None

    @hub_error_handler
    async def _async_confirm_command(self, gen: int) -> None:
        """Refresh until the hub reports the accepted smart-plug command."""
        try:
            for _attempt in range(2):
                if gen != self._optimistic_gen:
                    return
                await self.async_force_update(2)
                if gen != self._optimistic_gen or self._optimistic_is_on is None:
                    return
        finally:
            if gen == self._optimistic_gen:
                self._clear_optimistic_state()

    @callback
    def _schedule_command_confirmation(self, gen: int) -> None:
        """Confirm a command without delaying the Home Assistant service call."""
        if self._confirmation_task is not None:
            self._confirmation_task.cancel()
        self._confirmation_task = self.hass.async_create_task(
            self._async_confirm_command(gen),
            f"Wiser smart plug command confirmation: {self.entity_id}",
        )

    async def async_will_remove_from_hass(self) -> None:
        """Cancel delayed confirmation when Home Assistant removes the entity."""
        self._optimistic_gen += 1
        if self._confirmation_task is not None:
            self._confirmation_task.cancel()
            self._confirmation_task = None
        await super().async_will_remove_from_hass()

    @callback
    def _clear_optimistic_state(self) -> None:
        """Return the entity to the latest state reported by the hub."""
        self._optimistic_is_on = None
        self._is_on = self._device.is_on
        self.async_write_ha_state()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Async Update to HA."""
        super()._handle_coordinator_update()
        self._device = self._data.wiserhub.devices.get_by_id(self._device_id)
        self._schedule = self._device.schedule
        if self._optimistic_is_on is None or self._device.is_on == self._optimistic_is_on:
            self._is_on = self._device.is_on
            self._optimistic_is_on = None
        self.async_write_ha_state()

    @property
    def name(self):
        """Return the name of the Device."""
        return f"{get_device_name(self._data, self._device_id)} Switch"

    @property
    def unique_id(self):
        """Return unique Id."""
        return get_unique_id(
            self._data, self._device.product_type, "switch", self._device_id  # Changed from self.name
        )

    @property
    def device_info(self):
        """Return device specific attributes."""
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

    @property
    def extra_state_attributes(self):
        """Return set of device state attributes."""
        attrs = {}
        attrs["control_source"] = self._device.control_source
        attrs["manual_state"] = self._device.manual_state
        attrs["mode"] = self._device.mode
        attrs["name"] = self._device.name
        attrs["output_state"] = "On" if self.is_on else "Off"
        # Switches could be not allocated to room (issue:209)
        if self._data.wiserhub.rooms.get_by_id(self._device.room_id) is not None:
            attrs["room"] = self._data.wiserhub.rooms.get_by_id(
                self._device.room_id
            ).name
        else:
            attrs["room"] = "Unassigned"
        attrs["away_mode_action"] = self._device.away_mode_action
        attrs["scheduled_state"] = self._device.scheduled_state
        attrs["schedule_id"] = self._device.schedule_id
        if self._device.schedule:
            attrs["schedule_name"] = self._device.schedule.name
            attrs["next_day_change"] = str(self._device.schedule.next.day)
            attrs["next_schedule_change"] = str(self._device.schedule.next.time)
            attrs["next_schedule_datetime"] = str(self._device.schedule.next.datetime)
            attrs["next_schedule_state"] = self._device.schedule.next.setting
        # Smart schedule dates reported by the hub
        attrs["next_scheduled_date"] = self._device.next_scheduled_date
        attrs["next_scheduled_end_date"] = self._device.next_scheduled_end_date
        return attrs

    @hub_error_handler
    async def async_turn_on(self, **kwargs):
        """Turn the device on."""
        self._optimistic_gen += 1
        gen = self._optimistic_gen
        self._optimistic_is_on = True
        self._is_on = True
        self.async_write_ha_state()

        try:
            await self._device.turn_on()
        except Exception:
            if gen == self._optimistic_gen:
                self._clear_optimistic_state()
            raise

        self._schedule_command_confirmation(gen)
        return True

    @hub_error_handler
    async def async_turn_off(self, **kwargs):
        """Turn the device off."""
        self._optimistic_gen += 1
        gen = self._optimistic_gen
        self._optimistic_is_on = False
        self._is_on = False
        self.async_write_ha_state()

        try:
            await self._device.turn_off()
        except Exception:
            if gen == self._optimistic_gen:
                self._clear_optimistic_state()
            raise

        self._schedule_command_confirmation(gen)
        return True


class WiserSmartPlugAwayActionSwitch(WiserSwitch):
    """Plug SwitchEntity Class."""

    def __init__(self, data, plugId, name) -> None:
        """Initialize the sensor."""
        self._name = name
        self._smart_plug_id = plugId
        super().__init__(data, name, "", "smartplug", "mdi:power-socket-uk")
        self._smartplug = self._data.wiserhub.devices.get_by_id(self._smart_plug_id)
        self._is_on = True if self._smartplug.away_mode_action == "Off" else False

    @callback
    def _handle_coordinator_update(self) -> None:
        """Async Update to HA."""
        super()._handle_coordinator_update()
        self._smartplug = self._data.wiserhub.devices.get_by_id(self._smart_plug_id)
        self._is_on = True if self._smartplug.away_mode_action == "Off" else False
        self.async_write_ha_state()

    @property
    def name(self):
        """Return the name of the Device."""
        return f"{get_device_name(self._data, self._smart_plug_id)} Away Mode Turns Off"

    @property
    def unique_id(self):
        """Return unique Id."""
        return get_unique_id(
            self._data, self._smartplug.product_type, "away_action", self._smart_plug_id  # Changed from self.name
        )

    @property
    def device_info(self):
        """Return device specific attributes."""
        room_info = get_room_device_info(self._data, self._smartplug.room_id)
        if room_info:
            return room_info
        return {
            "name": get_device_name(self._data, self._smart_plug_id),
            "identifiers": {(DOMAIN, get_identifier(self._data, self._smart_plug_id))},
            "manufacturer": MANUFACTURER,
            "model": self._smartplug.product_type,
            "sw_version": self._smartplug.firmware_version,
            "via_device": (DOMAIN, self._data.wiserhub.system.name),
        }

    @hub_error_handler
    async def async_turn_on(self, **kwargs):
        """Turn the device on."""
        await self._smartplug.set_away_mode_action("Off")
        await self.async_force_update()
        return True

    @hub_error_handler
    async def async_turn_off(self, **kwargs):
        """Turn the device off."""
        await self._smartplug.set_away_mode_action("NoChange")
        await self.async_force_update()
        return True


class WiserLightAwayActionSwitch(WiserSwitch):
    """Plug SwitchEntity Class."""

    def __init__(self, data, LightId, name, device=None) -> None:
        """Initialize the sensor."""
        self._name = name
        self._light_id = LightId
        super().__init__(data, name, "", "light", "mdi:lightbulb-off-outline")
        if device is not None:
            self._light = device
        else:
            self._light = get_single_device(self._data.wiserhub.devices.get_by_id(self._light_id))
        self._endpoint = getattr(self._light, 'endpoint', None) if self._light else None
        if self._light:
            self._is_on = True if self._light.away_mode_action == "Off" else False

    @callback
    def _handle_coordinator_update(self) -> None:
        """Async Update to HA."""
        super()._handle_coordinator_update()
        self._light = get_single_device(self._data.wiserhub.devices.get_by_id(self._light_id))
        if self._light:
            self._is_on = True if self._light.away_mode_action == "Off" else False
        self.async_write_ha_state()

    @property
    def name(self):
        """Return the name of the Device."""
        return f"{get_device_name(self._data, self._light_id)} Away Mode Turns Off"

    @property
    def unique_id(self):
        """Return unique Id."""
        return get_unique_id(
            self._data, self._light.product_type, "away_action", self._light_id, endpoint=self._endpoint
        )

    @property
    def device_info(self):
        """Return device specific attributes."""
        if self._light:
            room_info = get_room_device_info(self._data, self._light.room_id)
            if room_info:
                return room_info
        return {
            "name": get_device_name(self._data, self._light_id),
            "identifiers": {(DOMAIN, get_identifier(self._data, self._light_id))},
            "manufacturer": MANUFACTURER,
            "model": self._light.product_type,
            "sw_version": self._light.firmware_version,
            "via_device": (DOMAIN, self._data.wiserhub.system.name),
        }

    @hub_error_handler
    async def async_turn_on(self, **kwargs):
        """Turn the device on."""
        await self._light.set_away_mode_action("Off")
        await self.async_force_update()
        return True

    @hub_error_handler
    async def async_turn_off(self, **kwargs):
        """Turn the device off."""
        await self._light.set_away_mode_action("NoChange")
        await self.async_force_update()
        return True


class WiserShutterAwayActionSwitch(WiserSwitch):
    """Plug SwitchEntity Class."""

    def __init__(self, data, ShutterId, name) -> None:
        """Initialize the sensor."""
        self._name = name
        self._shutter_id = ShutterId
        super().__init__(data, name, "", "shutter", "mdi:window-shutter")
        self._shutter = self._data.wiserhub.devices.get_by_id(self._shutter_id)
        self._is_on = True if self._shutter.away_mode_action == "Close" else False

    @callback
    def _handle_coordinator_update(self) -> None:
        """Async Update to HA."""
        super()._handle_coordinator_update()
        self._shutter = self._data.wiserhub.devices.get_by_id(self._shutter_id)
        self._is_on = True if self._shutter.away_mode_action == "Close" else False
        self.async_write_ha_state()

    @property
    def name(self):
        """Return the name of the Device."""
        return f"{get_device_name(self._data, self._shutter_id)} Away Mode Closes"

    @property
    def unique_id(self):
        """Return unique Id."""
        return get_unique_id(
            self._data, self._shutter.product_type, "away_action", self._shutter_id  # Changed from self.name
        )

    @property
    def device_info(self):
        """Return device specific attributes."""
        room_info = get_room_device_info(self._data, self._shutter.room_id)
        if room_info:
            return room_info
        return {
            "name": get_device_name(self._data, self._shutter_id),
            "identifiers": {(DOMAIN, get_identifier(self._data, self._shutter_id))},
            "manufacturer": MANUFACTURER,
            "model": self._shutter.product_type,
            "sw_version": self._shutter.firmware_version,
            "via_device": (DOMAIN, self._data.wiserhub.system.name),
        }

    @hub_error_handler
    async def async_turn_on(self, **kwargs):
        """Turn the device on."""
        await self._shutter.set_away_mode_action("Close")
        await self.async_force_update()
        return True

    @hub_error_handler
    async def async_turn_off(self, **kwargs):
        """Turn the device off."""
        await self._shutter.set_away_mode_action("NoChange")
        await self.async_force_update()
        return True


class WiserPassiveModeSwitch(WiserSwitch):
    """Room Passive Mode SwitchEntity Class."""

    def __init__(self, hass: HomeAssistant, data, room_id, name) -> None:
        """Initialize the sensor."""
        self._name = name
        self._room_id = room_id
        self._hass = hass
        super().__init__(data, name, "", "passive-mode", "mdi:thermostat-box")
        self._is_on = self._data.wiserhub.rooms.get_by_id(
            self._room_id
        ).passive_mode_enabled

    @callback
    def _handle_coordinator_update(self) -> None:
        """Async Update to HA."""
        super()._handle_coordinator_update()
        self._is_on = self._data.wiserhub.rooms.get_by_id(
            self._room_id
        ).passive_mode_enabled
        self.async_write_ha_state()

    @property
    def name(self):
        """Return the name of the Device."""
        return f"{get_device_name(self._data, self._room_id, 'room')} Passive Mode"

    @property
    def unique_id(self):
        """Return unique Id."""
        return get_unique_id(
            self._data, "passive-mode-switch", "switch", self._room_id  # Changed from self.name
        )

    @property
    def device_info(self):
        """Return device specific attributes."""
        return {
            "name": get_device_name(self._data, self._room_id, "room"),
            "identifiers": {
                (DOMAIN, get_identifier(self._data, self._room_id, "room"))
            },
            "via_device": (DOMAIN, self._data.wiserhub.system.name),
        }

    @property
    def extra_state_attributes(self):
        """Return set of device state attributes."""
        attrs = {}
        return attrs

    @hub_error_handler
    async def async_turn_on(self, **kwargs):
        """Turn the device on."""
        await self._data.wiserhub.rooms.get_by_id(self._room_id).set_passive_mode(True)
        await self.async_force_update()
        return True

    @hub_error_handler
    async def async_turn_off(self, **kwargs):
        """Turn the device off."""
        room = self._data.wiserhub.rooms.get_by_id(self._room_id)
        await room.set_passive_mode(False)
        await room.cancel_overrides()
        await self.async_force_update()
        return True


class WiserShutterSummerComfortSwitch(WiserSwitch):
    """Shutter Respect Summer Comfort Class."""

    def __init__(self, data, ShutterId, name) -> None:
        """Initialize the sensor."""
        self._name = name
        self._shutter_id = ShutterId
        super().__init__(data, name, "", "shutter", "mdi:sofa")
        self._shutter = self._data.wiserhub.devices.get_by_id(self._shutter_id)
        self._is_on = True if self._shutter.respect_summer_comfort == False else False

    @callback
    def _handle_coordinator_update(self) -> None:
        """Async Update to HA."""
        super()._handle_coordinator_update()
        self._shutter = self._data.wiserhub.devices.get_by_id(self._shutter_id)
        self._is_on = True if self._shutter.respect_summer_comfort == True else False
        self.async_write_ha_state()

    @property
    def name(self):
        """Return the name of the Device."""
        return f"{get_device_name(self._data, self._shutter_id)} Respect Summer Comfort"

    @property
    def unique_id(self):
        """Return unique Id."""
        return get_unique_id(
            self._data, self._shutter.product_type, "summer_comfort", self._shutter_id  # Changed from self.name
        )

    @property
    def device_info(self):
        """Return device specific attributes."""
        room_info = get_room_device_info(self._data, self._shutter.room_id)
        if room_info:
            return room_info
        return {
            "name": get_device_name(self._data, self._shutter_id),
            "identifiers": {(DOMAIN, get_identifier(self._data, self._shutter_id))},
            "manufacturer": MANUFACTURER,
            "model": self._shutter.product_type,
            "sw_version": self._shutter.firmware_version,
            "via_device": (DOMAIN, self._data.wiserhub.system.name),
        }

    @property
    def extra_state_attributes(self):
        """Return the device state attributes for the attribute card."""
        attrs = {}

        attrs["summer_comfort_lift"] = self._shutter.summer_comfort_lift
        attrs["summer_comfort_tilt"] = self._shutter.summer_comfort_tilt
        return attrs

    @hub_error_handler
    async def async_turn_on(self, **kwargs):
        """Turn the respect summer comfort on."""
        await self._shutter.set_respect_summer_comfort("true")
        await self.async_force_update()
        return True

    @hub_error_handler
    async def async_turn_off(self, **kwargs):
        """Turn the respect summer comfort off."""
        await self._shutter.set_respect_summer_comfort("false")
        await self.async_force_update()
        return True


class WiserInteractsRoomClimateSwitch(WiserSwitch):
    """Shutter Respect Summer Comfort Class."""

    def __init__(
        self,
        data,
        device_id,
        name,
        is_threshold: bool = False,
        ancillary_sensor_id: int = 0,
        ancillary_sensor_type: str | None = None,
    ) -> None:
        """Initialize the sensor."""
        self._name = name
        self._device_id = device_id
        self._is_threshold = is_threshold
        self._ancillary_sensor_id = ancillary_sensor_id
        self._ancillary_sensor_type = ancillary_sensor_type
        super().__init__(data, name, "", "interactsroomclimate", "mdi:sofa")
        self._device = self._data.wiserhub.devices.get_by_id(self._device_id)

    @callback
    def _handle_coordinator_update(self) -> None:
        """Async Update to HA."""
        super()._handle_coordinator_update()
        self._device = self._data.wiserhub.devices.get_by_id(self._device_id)
        self.async_write_ha_state()

    @property
    def unique_id(self):
        """Return unique Id."""
        uid = get_unique_id(
            self._data, self._device.product_type, "interacts_climate", self._device_id  # Better component_id
        )
        return (
            f"{uid}_{self._ancillary_sensor_id}" if self._ancillary_sensor_id else uid
        )

    @property
    def is_on(self) -> bool:
        """Return the state of the entity."""
        if self._is_threshold:
            for th_sensor in self._data.wiserhub.devices.get_by_id(
                self._device_id
            ).threshold_sensors:
                if th_sensor.id == self._ancillary_sensor_id:
                    return th_sensor.interacts_with_room_climate
        else:
            return self._device.interacts_with_room_climate
        return False

    @property
    def name(self):
        """Return the name of the Device."""
        if self._ancillary_sensor_type:
            return f"{get_device_name(self._data, self._device_id)} {self._ancillary_sensor_type} Interacts With Room Climate"
        return f"{get_device_name(self._data, self._device_id)} Interacts With Room Climate"

    @property
    def device_info(self):
        """Return device specific attributes."""
        return {
            "name": get_device_name(self._data, self._device_id),
            "identifiers": {(DOMAIN, get_identifier(self._data, self._device_id))},
            "manufacturer": MANUFACTURER,
            "model": self._device.product_type,
            "sw_version": self._device.firmware_version,
            "via_device": (DOMAIN, self._data.wiserhub.system.name),
        }

    @hub_error_handler
    async def async_turn_on(self, **kwargs):
        """Turn the respect summer comfort on."""
        if self._is_threshold:
            for th_sensor in self._data.wiserhub.devices.get_by_id(
                self._device_id
            ).threshold_sensors:
                if th_sensor.id == self._ancillary_sensor_id:
                    await th_sensor.set_interacts_with_room_climate(True)
                    await self.async_force_update()
                    return True
        else:
            await self._device.set_interacts_with_room_climate(True)
        return False

    @hub_error_handler
    async def async_turn_off(self, **kwargs):
        """Turn the respect summer comfort off."""
        if self._is_threshold:
            for th_sensor in self._data.wiserhub.devices.get_by_id(
                self._device_id
            ).threshold_sensors:
                if th_sensor.id == self._ancillary_sensor_id:
                    await th_sensor.set_interacts_with_room_climate(False)
                    await self.async_force_update()
                    return True
        else:
            await self._device.set_interacts_with_room_climate(False)
        return False


class WiserHWClimateManualHeatSwitch(WiserSwitch):
    """Class for HW Climate Manual Heating Switch."""

    def __init__(
        self,
        data,
        device_id,
        name,
    ) -> None:
        """Initialize the sensor."""
        self._name = name
        self._device_id = device_id
        self._hotwater = data.wiserhub.hotwater
        super().__init__(data, name, "", "hwclimatemanualheat", "mdi:sofa")

    @callback
    def _handle_coordinator_update(self) -> None:
        """Async Update to HA."""
        super()._handle_coordinator_update()
        self._hotwater = self._data.wiserhub.hotwater
        self.async_write_ha_state()

    @property
    def is_on(self) -> bool:
        """Return the state of the entity."""
        return self._hotwater.manual_heat

    @property
    def name(self):
        """Return Name of device."""
        return get_device_name(self._data, self._hotwater.id, "Manual Heat")

    @property
    def device_info(self):
        """Return device specific attributes."""
        return {
            "name": get_device_name(self._data, self._hotwater.id, "Hot Water"),
            "identifiers": {
                (DOMAIN, get_identifier(self._data, self._hotwater.id, "hot_water"))
            },
            "manufacturer": MANUFACTURER,
            "model": HOT_WATER.title(),
            "via_device": (DOMAIN, self._data.wiserhub.system.name),
        }

    @hub_error_handler
    async def async_turn_on(self, **kwargs):
        """Turn on hw climate manual heat."""
        await self._data.wiserhub.hotwater.set_manual_heat(True)
        await self.async_force_update()

    @hub_error_handler
    async def async_turn_off(self, **kwargs):
        """Turn off hw climate manual heat."""
        await self._data.wiserhub.hotwater.set_manual_heat(False)
        await self.async_force_update()

