"""Installed while Home Assistant runs: the Marketplace and HACS ask for no restart then, so nothing may need one."""

from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, UrlManager
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component

from custom_components.ukraine_outages.const import CONF_GROUP, CONF_REGION, DOMAIN


async def test_added_to_a_running_home_assistant(hass: HomeAssistant, mock_fetch, hass_client_no_auth) -> None:
    assert await async_setup_component(hass, "http", {})
    hass.http.app._router.freeze = lambda: None  # as Home Assistant does before it starts the server
    client = await hass_client_no_auth()  # the web server is up: the card's address is added later than usual
    hass.config.components.add("frontend")
    added: list[str] = []
    hass.data[DATA_EXTRA_MODULE_URL] = UrlManager(lambda change, url: added.append(url), [])
    assert hass.state is CoreState.running and DOMAIN not in hass.config.components

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_REGION: "kyivska"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_GROUP: "3.2"})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY and result["result"].state is ConfigEntryState.LOADED
    assert hass.states.async_entity_ids("binary_sensor") and hass.states.async_entity_ids("calendar")
    assert len(added) == 1  # the card, for pages opened from now on
    response = await client.get(added[0])
    assert response.status == 200 and "ukraine-outages-card" in await response.text()
