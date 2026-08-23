from aioWiserHeatAPI.wiserhub import (
    WiserHubConnectionError,
    WiserHubAuthenticationError,
    WiserHubRESTError,
)
from homeassistant.core import HomeAssistant
from .const import DOMAIN, ENTITY_PREFIX
import logging

_LOGGER = logging.getLogger(__name__)


def flatten_device_list(devices):
    """Flatten nested device lists from multi-contact devices (e.g. 2-gang relays).

    The API may return nested lists for multi-contact devices.
    This ensures we always get a flat list of individual device objects.
    """
    flat = []
    for item in devices:
        if isinstance(item, list):
            flat.extend(flatten_device_list(item))
        else:
            flat.append(item)
    return flat


def get_single_device(device):
    """Unwrap a device result that may be a list (multi-contact device).

    Returns the first device from the list, or the device itself if not a list.
    Returns None if the list is empty.
    """
    if isinstance(device, list):
        return device[0] if device else None
    return device


def hub_error_handler(func):
    """Decorator to handle hub errors"""

    async def wrapper(*args, **kwargs):
        try:
            await func(*args, **kwargs)
        except (
            WiserHubConnectionError,
            WiserHubAuthenticationError,
            WiserHubRESTError,
        ) as ex:
            _LOGGER.warning(ex)

    return wrapper


def get_device_name(data, device_id, device_type="device"):
    if device_type == "device":
        device = get_single_device(data.wiserhub.devices.get_by_id(device_id))
        
        if device_id == 0:
            return f"{ENTITY_PREFIX} HeatHub ({data.wiserhub.system.name})"

        if device.product_type == "iTRV":
            device_room = data.wiserhub.rooms.get_by_device_id(device_id)
            # If device not allocated to a room return type and id only
            if device_room:
                # To enable creating seperate devices for multiple TRVs in a room - issue #194
                if device_room.number_of_smartvalves > 1:
                    # Get index of iTRV in room so they are numbered 1,2 etc instead of device id
                    # 1 is lowest device id, 2 next lowest etc
                    sv_index = device_room.smartvalve_ids.index(device.id) + 1
                    return f"{ENTITY_PREFIX} {device.product_type} {device_room.name}-{sv_index}"
                return f"{ENTITY_PREFIX} {device.product_type} {device_room.name}"
            return f"{ENTITY_PREFIX} {device.product_type} {device.id}"

        if device.product_type == "RoomStat":
            device_room = data.wiserhub.rooms.get_by_device_id(device_id)
            # If device not allocated to a room return type and id only
            if device_room:
                return f"{ENTITY_PREFIX} {device.product_type} {device_room.name}"
            return f"{ENTITY_PREFIX} {device.product_type} {device.id}"

        if device.product_type == "UnderFloorHeating":
            return f"{ENTITY_PREFIX} {device.name}"

        if device.product_type in ["HeatingActuator", "CFMT"]:
            device_room = data.wiserhub.rooms.get_by_device_id(device_id)
            # If device not allocated to a room return type and id only
            if device_room:
                # To enable creating seperate devices for multiple Heating Actuators in a room
                if device_room.number_of_heating_actuators > 1:
                    # Get index of iTRV in room so they are numbered 1,2 etc instead of device id
                    # 1 is lowest device id, 2 next lowest etc
                    ha_index = device_room.heating_actuator_ids.index(device.id) + 1
                    return f"{ENTITY_PREFIX} {device.product_type} {device_room.name}-{ha_index}"
                device_room = data.wiserhub.rooms.get_by_device_id(device_id)
                return f"{ENTITY_PREFIX} {device.product_type} {device_room.name}"
            return f"{ENTITY_PREFIX} {device.product_type} {device.id}"

        if device.product_type == "SmartPlug":
            return f"{ENTITY_PREFIX} {device.name}"

        if device.product_type in ["PowerTagE", "LoadControl"]:
            return f"{ENTITY_PREFIX} {device.name}"

        if device.product_type in ["SmokeAlarmDevice", "ButtonPanel"]:
            device_room = data.wiserhub.rooms.get_by_id(device.room_id)
            if device_room:
                return f"{ENTITY_PREFIX} {device_room.name} {device.name}"
            return f"{ENTITY_PREFIX} {device.name} {device.id}"

        if device.product_type == "BoilerInterface":
            return f"{ENTITY_PREFIX} {device.product_type} {device.name}"

        if device.product_type in [
            "Shutter",
            "OnOffLight",
            "DimmableLight",
            "WindowDoorSensor",
            "WaterLeakageSensor",
            "MotionLightSensor",
            "TemperatureHumiditySensor",
        ]:
            return f"{ENTITY_PREFIX} {device.name}"

        return f"{ENTITY_PREFIX} {device.serial_number}"

    elif device_type == "room":
        room = data.wiserhub.rooms.get_by_id(device_id)
        return f"{ENTITY_PREFIX} {room.name}"

    else:
        return f"{ENTITY_PREFIX} {device_type}"


def get_identifier(data, device_id, device_type="device"):
    return (
        f"{data.wiserhub.system.name} {get_device_name(data, device_id, device_type)}"
    )


def get_unique_id(data, component_type, component_id, device_id=0, endpoint=None):
    if endpoint is None:
        device = get_single_device(data.wiserhub.devices.get_by_id(device_id)) if device_id else None
        
        # Include endpoint for multi-contact devices
        if device and hasattr(device, 'endpoint') and device.endpoint:
            endpoint_suffix = f"-ep{device.endpoint}"
        else:
            endpoint_suffix = ""
    else:
        endpoint_suffix = f"-ep{endpoint}" if endpoint else ""
    
    return f"{data.wiserhub.system.name}-{component_type}-{component_id}-{device_id}{endpoint_suffix}"


def get_room_name(data, room_id):
    return f"{ENTITY_PREFIX} {data.wiserhub.rooms.get_by_id(room_id).name}"


def get_room_device_info(data, room_id):
    """Return device_info dict that groups an entity with its Wiser room device.

    Use this when group_by_room is enabled to attach entities to the room device card.
    Returns None if the device has no room or the option is off.
    """
    if not data.group_lights_with_room:
        return None
    if not room_id:
        return None
    room = data.wiserhub.rooms.get_by_id(room_id)
    if not room:
        return None
    return {
        "name": room.name,
        "identifiers": {(DOMAIN, f"{data.wiserhub.system.name} {ENTITY_PREFIX} {room.name}")},
        "manufacturer": "Drayton Wiser",
        "model": "Room",
        "via_device": (DOMAIN, data.wiserhub.system.name),
    }


def get_energy_center_device_info(data):
    """Return device_info dict for the Energy Center virtual device.

    Groups PowerTags and other energy devices that have no room assignment.
    Returns None if group_by_room is off.
    """
    if not data.group_lights_with_room:
        return None
    return {
        "name": "Energy Center",
        "identifiers": {(DOMAIN, f"{data.wiserhub.system.name} energy_center")},
        "manufacturer": "Drayton Wiser",
        "model": "Energy Center",
        "via_device": (DOMAIN, data.wiserhub.system.name),
    }


def get_instance_count(hass: HomeAssistant) -> int:
    entries = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if not entry.disabled_by
    ]
    return len(entries)


def is_wiser_config_id(hass: HomeAssistant, config_id):
    entry = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.entry_id == config_id
    ]
    if entry:
        return True
    return False


def get_config_entry_id_by_name(hass: HomeAssistant, name) -> str or None:
    entry = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.title == name
    ]
    if entry:
        return entry[0].entry_id
    return None
