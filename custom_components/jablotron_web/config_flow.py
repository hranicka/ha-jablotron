"""Config flow for Jablotron Cloud integration."""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState, ConfigFlowResult
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.data_entry_flow import AbortFlow
import homeassistant.helpers.config_validation as cv

from .const import DOMAIN, CONF_SERVICE_ID, CONF_SENSOR_NAMES, CONF_PGM_CODE, DEFAULT_SCAN_INTERVAL, CONF_TIMEOUT, DEFAULT_TIMEOUT, CONF_RETRY_DELAY, DEFAULT_RETRY_DELAY
from .jablotron_client import JablotronClient, JablotronAuthError

_LOGGER = logging.getLogger(__name__)


class JablotronConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Jablotron Cloud."""

    VERSION = 1

    def __init__(self):
        """Initialize the config flow."""
        self._discovered_sensors = {}
        self._user_input = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        errors = {}

        if user_input is not None:
            normalized_username = (user_input.get(CONF_USERNAME) or "").strip()
            # Passwords may legitimately contain leading/trailing whitespace;
            # preserve them exactly as entered.
            normalized_password = user_input.get(CONF_PASSWORD, "")
            if self.context.get("entry_id"):
                # This is a reauth flow
                reauth_entry = self.hass.config_entries.async_get_entry(
                    self.context["entry_id"]
                )
                # The reauth form does not expose service_id; validate against
                # the existing entry's service_id instead of auto-discovery.
                test_input = {
                    **user_input,
                    CONF_USERNAME: normalized_username,
                    CONF_PASSWORD: normalized_password,
                    CONF_SERVICE_ID: reauth_entry.data.get(CONF_SERVICE_ID, ""),
                }
                try:
                    await self._test_credentials(test_input)
                except AbortFlow:
                    raise
                except JablotronAuthError:
                    errors["base"] = "invalid_auth"
                except Exception:
                    _LOGGER.exception("Unexpected exception during reauth")
                    errors["base"] = "cannot_connect"
                else:
                    new_data = dict(reauth_entry.data)
                    new_data[CONF_USERNAME] = normalized_username
                    new_data[CONF_PASSWORD] = normalized_password

                    old_username = reauth_entry.data.get(CONF_USERNAME, "")
                    new_username = new_data[CONF_USERNAME]
                    update_kwargs: dict[str, Any] = {"data": new_data}
                    if new_username != old_username:
                        if any(
                            entry.entry_id != reauth_entry.entry_id
                            and entry.unique_id == new_username
                            for entry in self.hass.config_entries.async_entries(DOMAIN)
                        ):
                            return self.async_abort(reason="already_configured")
                        update_kwargs["unique_id"] = new_username
                        update_kwargs["title"] = f"Jablotron ({new_username})"

                    self.hass.config_entries.async_update_entry(
                        reauth_entry, **update_kwargs
                    )

                    # A loaded entry's update listener (async_reload_entry)
                    # already schedules a reload after async_update_entry, so
                    # only schedule one explicitly when the entry is not loaded
                    # (for example it failed initial setup and has no listener
                    # registered yet). This avoids double-reloading a healthy
                    # entry.
                    if reauth_entry.state is not ConfigEntryState.LOADED:
                        self.hass.config_entries.async_schedule_reload(
                            reauth_entry.entry_id
                        )
                    return self.async_abort(reason="reauth_successful")
            else:
                # This is a new config flow
                normalized_input = {
                    **user_input,
                    CONF_USERNAME: normalized_username,
                    CONF_PASSWORD: normalized_password,
                    CONF_SERVICE_ID: (user_input.get(CONF_SERVICE_ID) or "").strip(),
                    CONF_PGM_CODE: (user_input.get(CONF_PGM_CODE) or "").strip(),
                }
                try:
                    status = await self._test_credentials(normalized_input)

                    await self.async_set_unique_id(normalized_input[CONF_USERNAME])
                    self._abort_if_unique_id_configured()

                    # Get initial data to discover sensors
                    try:
                        data = await self._discover_sensors(
                            normalized_input, status=status
                        )
                        if data and "teplomery" in data:
                            self._discovered_sensors = {
                                sensor_id: f"Teploměr {sensor_id}"
                                for sensor_id in data["teplomery"].keys()
                            }
                    except Exception as e:
                        # Temperature names are cosmetic - create the entry anyway,
                        # sensors get generic names and can be renamed in HA
                        _LOGGER.error("Sensor discovery failed: %s", e)
                        self._discovered_sensors = {}

                    self._user_input = normalized_input

                    # If sensors were discovered, go to a naming step
                    if self._discovered_sensors:
                        return await self.async_step_sensors()

                    # Otherwise, create entry without custom names
                    return self.async_create_entry(
                        title=f"Jablotron ({normalized_input[CONF_USERNAME]})",
                        data=normalized_input,
                    )
                except AbortFlow:
                    raise
                except JablotronAuthError:
                    errors["base"] = "invalid_auth"
                except Exception:
                    _LOGGER.exception("Unexpected exception during login")
                    errors["base"] = "cannot_connect"

        # Determine default values for the form
        default_username = ""
        default_service_id = ""
        default_pgm_code = ""
        if self.context.get("entry_id"):
            entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
            default_username = entry.data.get(CONF_USERNAME, "")
            default_service_id = entry.data.get(CONF_SERVICE_ID, "")
            default_pgm_code = entry.data.get(CONF_PGM_CODE, "")
        elif user_input:
            default_username = user_input.get(CONF_USERNAME, "")
            default_service_id = user_input.get(CONF_SERVICE_ID, "")
            default_pgm_code = user_input.get(CONF_PGM_CODE, "")

        schema_fields = {
            vol.Required(CONF_USERNAME, default=default_username): str,
            vol.Required(CONF_PASSWORD): str,
        }
        if not self.context.get("entry_id"):
            schema_fields[vol.Optional(CONF_SERVICE_ID, default=default_service_id)] = str
            schema_fields[vol.Optional(CONF_PGM_CODE, default=default_pgm_code)] = str

        data_schema = vol.Schema(schema_fields)

        return self.async_show_form(
            step_id="user", data_schema=data_schema, errors=errors
        )

    async def _test_credentials(self, user_input: dict[str, Any]) -> dict[str, Any]:
        """Test credentials against Jablotron API. Returns status dict."""
        client = JablotronClient(
            user_input[CONF_USERNAME],
            user_input[CONF_PASSWORD],
            user_input.get(CONF_SERVICE_ID, ""),
            self.hass,
        )
        try:
            await client.login()
            return await client.get_status()
        finally:
            await client.async_close()

    async def _discover_sensors(
        self, user_input: dict[str, Any], *, status: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Discover sensors using Jablotron API."""
        if status is not None:
            return status
        client = JablotronClient(
            user_input[CONF_USERNAME],
            user_input[CONF_PASSWORD],
            user_input.get(CONF_SERVICE_ID, ""),
            self.hass,
        )
        try:
            await client.login()
            return await client.get_status()
        finally:
            await client.async_close()

    async def async_step_sensors(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle sensor naming step."""
        if user_input is not None:
            # Combine credentials with sensor names
            data = {**self._user_input}
            data[CONF_SENSOR_NAMES] = {
                sensor_id: user_input.get(f"sensor_{sensor_id}", default_name)
                for sensor_id, default_name in self._discovered_sensors.items()
            }

            return self.async_create_entry(
                title=f"Jablotron ({self._user_input[CONF_USERNAME]})",
                data=data,
            )

        # Build schema for sensor names
        schema_dict = {}
        for sensor_id, default_name in sorted(self._discovered_sensors.items()):
            schema_dict[vol.Optional(f"sensor_{sensor_id}", default=default_name)] = str

        return self.async_show_form(
            step_id="sensors",
            data_schema=vol.Schema(schema_dict),
            description_placeholders={
                "sensor_count": str(len(self._discovered_sensors))
            },
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Perform re-authentication with Jablotron.

        HA passes the entry's data as ``entry_data``; the entry itself is
        identified via self.context["entry_id"] (set up by the auth flow).
        """
        return await self.async_step_user()

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> JablotronOptionsFlowHandler:
        """Get the option flow for this handler."""
        return JablotronOptionsFlowHandler()


class JablotronOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle options flow for Jablotron Cloud.

    The config entry is provided by the base class (`OptionsFlow.config_entry`)
    since HA 2024.11; it must not be stored manually.
    """

    def _options_schema(self) -> vol.Schema:
        """Build the options form schema."""
        return vol.Schema(
            {
                vol.Optional(
                    CONF_USERNAME,
                    default=self.config_entry.data.get(CONF_USERNAME, ""),
                ): str,
                vol.Optional(
                    CONF_PASSWORD,
                    default="",
                ): str,
                vol.Optional(
                    CONF_SERVICE_ID,
                    default=self.config_entry.data.get(CONF_SERVICE_ID, ""),
                ): str,
                vol.Optional(
                    CONF_PGM_CODE,
                    default=self.config_entry.data.get(CONF_PGM_CODE, ""),
                ): str,
                vol.Optional(
                    "scan_interval",
                    default=self.config_entry.options.get(
                        "scan_interval", DEFAULT_SCAN_INTERVAL
                    ),
                ): vol.All(cv.positive_int, vol.Range(min=30)),
                vol.Optional(
                    CONF_TIMEOUT,
                    default=self.config_entry.options.get(
                        CONF_TIMEOUT, DEFAULT_TIMEOUT
                    ),
                ): cv.positive_int,
                vol.Optional(
                    CONF_RETRY_DELAY,
                    default=self.config_entry.options.get(
                        CONF_RETRY_DELAY, DEFAULT_RETRY_DELAY
                    ),
                ): cv.positive_int,
            }
        )

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            errors = {}
            existing_data = self.config_entry.data
            password_to_use = user_input.get(CONF_PASSWORD, "")
            if password_to_use is None:
                password_to_use = ""

            # Build new data dict with updated credentials
            new_data = existing_data.copy()
            credentials_changed = False
            username_changed = False
            new_username = existing_data.get(CONF_USERNAME, "")

            submitted_username = user_input.get(CONF_USERNAME)
            if submitted_username is not None:
                trimmed_username = submitted_username.strip()
                if (
                    trimmed_username
                    and trimmed_username != existing_data.get(CONF_USERNAME, "")
                ):
                    new_data[CONF_USERNAME] = trimmed_username
                    new_username = trimmed_username
                    credentials_changed = True
                    username_changed = True

            if password_to_use:
                new_data[CONF_PASSWORD] = password_to_use
                if password_to_use != existing_data.get(CONF_PASSWORD, ""):
                    credentials_changed = True
            elif user_input.get(CONF_PASSWORD, "") != existing_data.get(
                CONF_PASSWORD, ""
            ):
                _LOGGER.debug(
                    "Password field submitted empty while existing password differs; "
                    "keeping existing password"
                )

            if CONF_SERVICE_ID in user_input:
                service_id = (user_input.get(CONF_SERVICE_ID) or "").strip()
                if service_id != (existing_data.get(CONF_SERVICE_ID) or ""):
                    new_data[CONF_SERVICE_ID] = service_id
                    credentials_changed = True

            if CONF_PGM_CODE in user_input:
                pgm_code = (user_input.get(CONF_PGM_CODE) or "").strip()
                if pgm_code != (existing_data.get(CONF_PGM_CODE) or ""):
                    new_data[CONF_PGM_CODE] = pgm_code
                    credentials_changed = True

            if username_changed and any(
                entry.entry_id != self.config_entry.entry_id
                and entry.unique_id == new_username
                for entry in self.hass.config_entries.async_entries(DOMAIN)
            ):
                errors["base"] = "already_configured"

            # Validate new credentials before applying
            if credentials_changed and not errors:
                client = JablotronClient(
                    new_data[CONF_USERNAME],
                    new_data[CONF_PASSWORD],
                    new_data.get(CONF_SERVICE_ID, ""),
                    self.hass,
                )
                try:
                    await client.get_status()
                except JablotronAuthError:
                    _LOGGER.error("New credentials invalid")
                    errors["base"] = "invalid_auth_new"
                except Exception:
                    _LOGGER.exception("Unexpected error validating new credentials")
                    errors["base"] = "cannot_connect"
                finally:
                    await client.async_close()

            if errors:
                return self.async_show_form(
                    step_id="init",
                    data_schema=self._options_schema(),
                    errors=errors,
                )

            new_options = {
                "scan_interval": user_input.get(
                    "scan_interval", DEFAULT_SCAN_INTERVAL
                ),
                "timeout": user_input.get(CONF_TIMEOUT, DEFAULT_TIMEOUT),
                "retry_delay": user_input.get(
                    CONF_RETRY_DELAY, DEFAULT_RETRY_DELAY
                ),
            }

            # Update config entry data/options in one call when credentials
            # changed, so the update listener reloads once with both new data
            # and options. Finishing the options flow will call
            # async_update_entry with the same options again, which is a no-op
            # and does not fire the listener a second time.
            if credentials_changed:
                update_kwargs: dict[str, Any] = {
                    "data": new_data,
                    "options": new_options,
                }
                if username_changed:
                    update_kwargs["unique_id"] = new_username
                self.hass.config_entries.async_update_entry(
                    self.config_entry, **update_kwargs
                )

            # Save options (scan_interval, timeout, and retry_delay)
            return self.async_create_entry(
                title="",
                data=new_options,
            )

        return self.async_show_form(
            step_id="init",
            data_schema=self._options_schema(),
        )
