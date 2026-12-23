"""Services for Jablotron Cloud integration."""
import logging

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

SERVICE_RELOAD = "reload"
SERVICE_UPDATE = "update"

SERVICE_RELOAD_SCHEMA = vol.Schema({})
SERVICE_UPDATE_SCHEMA = vol.Schema({})


async def async_setup_services(hass: HomeAssistant) -> None:
    """Set up services for Jablotron Cloud integration."""

    async def async_reload_integration(call: ServiceCall) -> None:
        """Reload all Jablotron Cloud config entries."""
        _LOGGER.info("Reloading Jablotron Cloud integration")

        # Get all config entries for this integration
        entries = hass.config_entries.async_entries(DOMAIN)

        if not entries:
            _LOGGER.warning("No Jablotron Cloud integrations found to reload")
            return

        # Reload each entry
        for entry in entries:
            _LOGGER.info("Reloading Jablotron Cloud entry: %s", entry.title)
            await hass.config_entries.async_reload(entry.entry_id)

        _LOGGER.info("Reloaded %d Jablotron Cloud integration(s)", len(entries))

    async def async_trigger_update(call: ServiceCall) -> None:
        """Trigger an immediate update of all Jablotron coordinators."""
        _LOGGER.info("Triggering manual update of Jablotron data")

        # Get all entries
        if DOMAIN not in hass.data:
            _LOGGER.warning("No Jablotron Cloud integrations found")
            return

        # Trigger refresh for all coordinators
        update_count = 0
        for entry_id, entry_data in hass.data[DOMAIN].items():
            if "coordinator" in entry_data:
                coordinator = entry_data["coordinator"]
                _LOGGER.info("Triggering update for entry: %s", entry_id)
                await coordinator.async_request_refresh()
                update_count += 1

        _LOGGER.info("Triggered update for %d Jablotron integration(s)", update_count)

    hass.services.async_register(
        DOMAIN,
        SERVICE_RELOAD,
        async_reload_integration,
        schema=SERVICE_RELOAD_SCHEMA,
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_UPDATE,
        async_trigger_update,
        schema=SERVICE_UPDATE_SCHEMA,
    )


async def async_unload_services(hass: HomeAssistant) -> None:
    """Unload services for Jablotron Cloud integration."""
    hass.services.async_remove(DOMAIN, SERVICE_RELOAD)
    hass.services.async_remove(DOMAIN, SERVICE_UPDATE)

