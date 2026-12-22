"""End-to-end check on a real Home Assistant core, without the pytest plugin.

The plugin pins an older Home Assistant, so this script covers the newest release.
It boots Home Assistant against a local fake API and fails on any warning about
this integration.
"""

import asyncio
import logging
import shutil
import sys
import tempfile
from pathlib import Path

from aiohttp import web
from homeassistant import bootstrap, loader
from homeassistant.const import __version__
from homeassistant.core import HomeAssistant

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "wanneeraanzetten"
USER = {"id": "usr_1", "email": "ha@example.nl"}
PERIOD = {"start": "2026-10-20T10:00:00Z", "end": "2026-10-20T11:00:00Z"}
STATE = {
    "user": USER,
    "price": {"available": True, "value": 0.1, "source": "entsoe", **PERIOD},
    "tariffPreferences": {"inkoop": 0.02, "eb": 0.09, "btw": 21},
    "prices": [{"value": 0.1, **PERIOD}],
    "devices": [{"id": "dev_1", "name": "Washer", "available": True, "recommendedNow": True}],
}


class Problems(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        if "which has not been tested by Home Assistant" in message:
            return
        if DOMAIN in f"{record.name} {message}".lower():
            self.messages.append(f"{record.levelname} {record.name}: {message}")


async def fake_api() -> web.AppRunner:
    async def handle(request: web.Request) -> web.Response:
        path = request.match_info["path"]
        if path == "auth/login":
            return web.json_response({})
        if path == "home-assistant/tokens":
            return web.json_response({"token": "wa_ha_test", "user": USER})
        if path == "home-assistant/state":
            return web.json_response(STATE)
        return web.Response(status=204)

    app = web.Application()
    app.router.add_route("*", "/api/v1/{path:.*}", handle)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 8765).start()
    return runner


async def run(config_dir: str) -> None:
    problems = Problems()
    logging.getLogger().addHandler(problems)
    server = await fake_api()
    hass = HomeAssistant(config_dir)
    loader.async_setup(hass)
    config = {"http": {"server_host": "127.0.0.1", "server_port": 8766}, "lovelace": {}}
    assert await bootstrap.async_from_config_dict(config, hass)

    integration = await loader.async_get_integration(hass, DOMAIN)
    await integration.async_get_component()
    sys.modules[f"custom_components.{DOMAIN}.api"].BASE_URL = "http://127.0.0.1:8765"

    # Link the account while Home Assistant is still starting.
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    credentials = {"email": USER["email"], "password": "x", "country": "NL"}
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], credentials)
    assert result["type"] == "create_entry", result
    entry = result["result"]
    await hass.async_start()
    await hass.async_block_till_done()

    states = {state.entity_id: state.state for state in hass.states.async_all()}
    assert len(states) >= 3 and "unavailable" not in states.values(), states
    resources = hass.data["lovelace"].resources.async_items()
    assert any(DOMAIN in item["url"] for item in resources), resources

    for step, value in (("market", {"country": "BE"}), ("contract", {"price_resolution": "uur"})):
        menu = await hass.config_entries.options.async_init(entry.entry_id)
        await hass.config_entries.options.async_configure(menu["flow_id"], {"next_step_id": step})
        await hass.config_entries.options.async_configure(menu["flow_id"], value)
        await hass.async_block_till_done()
    coordinator = entry.runtime_data
    assert (coordinator.country, coordinator.price_resolution) == ("BE", "uur")

    flow = await entry.start_reauth_flow(hass) if hasattr(entry, "start_reauth_flow") else None
    if flow is None:
        entry.async_start_reauth(hass)
        await hass.async_block_till_done()
    flow_id = hass.config_entries.flow.async_progress_by_handler(DOMAIN)[0]["flow_id"]
    result = await hass.config_entries.flow.async_configure(flow_id, credentials)
    assert result["reason"] == "reauth_successful", result
    await hass.async_block_till_done()
    assert entry.runtime_data is not coordinator, "reauthentication must reload"

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_stop()
    await server.cleanup()
    assert not problems.messages, "\n".join(problems.messages)
    print(f"Home Assistant {__version__}: end-to-end check passed")


def main() -> None:
    with tempfile.TemporaryDirectory() as config_dir:
        shutil.copytree(ROOT / "custom_components", Path(config_dir) / "custom_components")
        sys.path.insert(0, config_dir)
        asyncio.run(run(config_dir))


if __name__ == "__main__":
    main()
