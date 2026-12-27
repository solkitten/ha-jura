"""Run in isolated Linux HA 2026.12+ with jura-connect installed."""
import asyncio
import json
import pathlib
import shutil
import socket
import tempfile
import threading
import sys
from homeassistant import bootstrap, loader, config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from jura_connect.simulator import Simulator, SimulatorConfig

from test_protocol import packet

async def main():
    directory = tempfile.TemporaryDirectory(prefix="ha-jura-smoke-")
    config_dir = pathlib.Path(directory.name)
    source = pathlib.Path(__file__).resolve().parents[1] / "custom_components"
    shutil.copytree(source, config_dir / "custom_components")
    slots = [0xFFFF] * 64
    slots[0], slots[2], slots[3] = 45, 28, 17
    sim = Simulator(SimulatorConfig(pin="1234", require_user_accept=True,
                                    maint_percent=bytes([40, 0xFF, 20]),
                                    product_counters=slots,
                                    status_interval=0.1), port=51515)
    sim.start()
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind(("127.0.0.1", 51515))
    udp.settimeout(0.2)
    stop = threading.Event()
    frame = [packet(bytes.fromhex("000400000c000020"))]
    online = threading.Event()
    online.set()
    def udp_loop():
        while not stop.is_set():
            try:
                payload, addr = udp.recvfrom(1024)
            except TimeoutError:
                continue
            assert payload == bytes.fromhex("0010A5F37F000001") + bytes(8)
            if online.is_set():
                udp.sendto(frame[0], addr)
    thread = threading.Thread(target=udp_loop, daemon=True)
    thread.start()
    hass = HomeAssistant(str(config_dir))
    try:
        loader.async_setup(hass)
        hass.config.skip_pip = True
        hass.config_entries = config_entries.ConfigEntries(hass, {})
        await loader.async_get_custom_components(hass)
        assert await bootstrap.async_load_base_functionality(hass)
        flow = hass.config_entries.flow
        first = await flow.async_init("ha_jura", context={"source": "user"})
        assert first["type"] is FlowResultType.FORM, first["type"]
        bad = await flow.async_configure(first["flow_id"], {"host":"bad", "pin":"1234"})
        assert bad["errors"] == {"host":"invalid_ip"}, bad["errors"]
        progress = await flow.async_configure(first["flow_id"], {"host":"127.0.0.1", "pin":"1234"})
        assert progress["type"] is FlowResultType.SHOW_PROGRESS, progress["type"]
        # A real V2 module remains in Wi-Fi configuration after pairing succeeds.
        frame[0] = packet(bytes.fromhex("EF00") + bytes(14), idle=False)
        for _ in range(50):
            await asyncio.sleep(.2)
            result = await flow.async_configure(first["flow_id"])
            if result["type"] is FlowResultType.CREATE_ENTRY:
                break
        else:
            raise AssertionError("Pairing did not create an entry")
        entry = result["result"]
        # The flow creates the entry; HA may asynchronously finish setup.
        for _ in range(50):
            await asyncio.sleep(.2)
            values = {s.attributes.get("friendly_name", ""):s for s in hass.states.async_all()}
            if any(k.endswith("Total drinks") for k in values):
                break
        def state(label):
            matching = [s for name,s in values.items() if name.endswith(label)]
            assert len(matching) == 1, (label, [(x.entity_id,x.state) for x in matching],list(values))
            return matching[0].state
        assert state("Total drinks") == "unavailable"
        assert state("Descaling due") == "unavailable"
        assert state("Operation events") == "unknown"
        assert state("Machine status") == "wifi_configuration"
        assert not any(raw.decode("ascii").strip().startswith(("@TG:", "@TR:")) for raw in sim.sent_commands)
        assert entry.runtime_data.statistics.update_interval.total_seconds() == 15, "Busy startup must schedule a prompt retry"
        frame[0] = packet(bytes.fromhex("000400000c000020"))
        # Do not manually reload or refresh: the scheduled retry must read counters.
        for _ in range(100):
            await asyncio.sleep(.2)
            values = {s.attributes.get("friendly_name", ""):s for s in hass.states.async_all()}
            if state("Total drinks") == "45":
                break
        assert state("Total drinks") == "45", "No automatic statistics after pairing ended"
        assert entry.runtime_data.statistics.update_interval.total_seconds() == 600
        assert state("Cleaning due") == "40"
        assert state("Filter replacement due") == "unknown"
        assert state("Espresso count") == "28"
        assert state("Machine status") == "ready"
        assert state("Coffee preparing") == "off"
        assert not any(s.entity_id.startswith(("button.","switch.","number.","select.")) and "e8" in s.entity_id for s in hass.states.async_all())
        frame[0] = packet(bytes.fromhex("4102")+bytes(14), idle=False)
        await entry.runtime_data.status.async_refresh()
        await hass.async_block_till_done()
        values = {s.attributes.get("friendly_name", ""):s for s in hass.states.async_all()}
        assert state("Coffee preparing") == "on"
        assert state("Machine running") == "on"
        assert state("Active rf filter") == "on"
        assert next(s for n,s in values.items() if n.endswith("Active rf filter")).attributes["cached"] is True
        prior = len(sim.sent_commands)
        await entry.runtime_data.statistics.async_refresh()
        assert len(sim.sent_commands) == prior, "TCP request during a drink"
        frame[0] = packet(bytes.fromhex("000400000c000020"))
        await entry.runtime_data.status.async_refresh()
        await hass.async_block_till_done()
        values = {s.attributes.get("friendly_name", ""):s for s in hass.states.async_all()}
        assert state("Coffee preparing") == "off"
        assert state("Current operation") == "Idle"

        # Configure a real HA options flow with a local fake phone action.
        delivered = []
        async def fake_phone(call):
            delivered.append(call.data["message"])
        hass.services.async_register("notify", "mobile_app_test_phone", fake_phone)
        options = hass.config_entries.options
        form = await options.async_init(entry.entry_id)
        assert form["type"] is FlowResultType.FORM
        old_runtime = entry.runtime_data
        saved = await options.async_configure(form["flow_id"], {
            "notify_target": "service:mobile_app_test_phone",
            "notify_operations": ["drink:espresso", "maintenance:descale"],
            "notify_start": True, "notify_end": True,
        })
        assert saved["type"] is FlowResultType.CREATE_ENTRY, saved["type"]
        for _ in range(50):
            await asyncio.sleep(.2)
            if entry.runtime_data is not old_runtime:
                break
        await hass.async_block_till_done()
        assert entry.runtime_data is not old_runtime
        async def change(code=None, item=None):
            frame[0] = packet(bytes.fromhex("000400000c000020")) if code is None else packet(bytes([code,item])+bytes(14), idle=False)
            await entry.runtime_data.status.async_refresh()
            await hass.async_block_till_done()
            return {s.attributes.get("friendly_name", ""):s for s in hass.states.async_all()}
        values = await change(0x41, 2)
        assert state("Current operation") == "Espresso"
        events = [s for s in hass.states.async_all("event") if s.attributes.get("friendly_name", "").endswith("Operation events")]
        assert len(events) == 1 and events[0].attributes.get("event_type") == "operation_started"
        await change(0x41, 2)
        await change(0x3e, 2)
        await change(0x3e, 2)
        await change()
        values = await change(0x54, 0x25)
        assert state("Current operation") == "Descaling"
        await change(0x56, 0x25)
        await change()
        await change(0x41, 3)  # Coffee is deliberately not selected.
        await change(0x3e, 3)
        await change()
        assert delivered == ["Started: Espresso", "Finished: Espresso", "Started: Descaling", "Finished: Descaling"], delivered
        values = {s.attributes.get("friendly_name", ""):s for s in hass.states.async_all()}
        last_read = state("Statistics last read")
        assert last_read not in ("unknown", "unavailable")
        cached = json.loads((config_dir / ".storage" / f"ha_jura.{entry.entry_id}.statistics").read_text())
        assert cached["data"]["values"]["drinks_total"] == 45
        assert set(cached["data"]) == {"values", "last_read"}
        # The maintenance bank can stop reporting descaling after filter activation.
        assert state("Descaling due") == "20"
        sim.config.maint_percent = bytes([40, 0xFF, 0xFF])
        await entry.runtime_data.statistics.async_refresh()
        await hass.async_block_till_done()
        values = {s.attributes.get("friendly_name", ""):s for s in hass.states.async_all()}
        last_read = state("Statistics last read")
        last_event = state("Operation events")
        assert last_event not in ("unavailable", "unknown")
        # The E8 initially answers UDP after physical switch-off.
        frame[0] = packet(bytes.fromhex("0000000004010020"))
        await entry.runtime_data.status.async_refresh()
        await hass.async_block_till_done()
        values = {s.attributes.get("friendly_name", ""):s for s in hass.states.async_all()}
        assert state("Connected") == "on"
        assert state("Machine status") == "off"
        assert state("Current operation") == "Off"
        before_off = len(sim.sent_commands)
        await entry.runtime_data.statistics.async_refresh()
        assert len(sim.sent_commands) == before_off, "TCP request during switch-off delay"
        assert state("Active rf filter") == "on"
        assert state("Total drinks") == "45"
        frame[0] = packet(bytes.fromhex("000400000c000020"))
        # Power off: no UDP reply and no TCP statistics read is possible.
        online.clear()
        before = len(sim.sent_commands)
        await entry.runtime_data.status.async_refresh()
        await entry.runtime_data.statistics.async_refresh()
        await hass.async_block_till_done()
        values = {s.attributes.get("friendly_name", ""):s for s in hass.states.async_all()}
        assert state("Total drinks") == "45", "Statistics disappeared when Jura went offline"
        assert state("Cleaning due") == "40"
        assert state("Espresso count") == "28"
        # Missing percentages and a native event receiver must not become unavailable.
        assert state("Filter replacement due") == "unknown"
        assert state("Descaling due") == "unknown"
        assert next(s for n,s in values.items() if n.endswith("Descaling due")).attributes["not_applicable"] is True
        assert state("Operation events") == last_event
        assert state("Machine status") == "off"
        assert state("Connected") == "off"
        assert state("Statistics last read") == last_read
        assert state("Current operation") == "Off"
        assert state("Coffee preparing") == "off"
        assert state("Machine running") == "off"
        assert state("Active rf filter") == "on"
        assert state("Fill water") == "off"
        assert len(sim.sent_commands) == before
        # The integration must load from durable storage even while powered off.
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        values = {s.attributes.get("friendly_name", ""):s for s in hass.states.async_all()}
        assert state("Active rf filter") == "on", "Cached alerts lost on offline reload"
        assert state("Fill water") == "off"
        assert state("Current operation") == "Off"
        assert state("Total drinks") == "45", "Cached statistics lost on offline reload"
        assert state("Cleaning due") == "40"
        assert state("Machine status") == "off"
        assert state("Connected") == "off"
        assert state("Statistics last read") == last_read
        assert state("Descaling due") == "unknown"
        assert state("Operation events") == last_event
        assert len(sim.sent_commands) == before
        # Read the saved flags and statistics from a totally new Python process
        # and HA instance while the appliance remains powered off.
        assert (config_dir / ".storage" / f"ha_jura.{entry.entry_id}.alerts").exists()
        assert await hass.config_entries.async_unload(entry.entry_id)
        reboot = await asyncio.create_subprocess_exec(sys.executable, "-B", __file__,
                                                     "--reboot-check", str(config_dir), entry.entry_id)
        assert await reboot.wait() == 0, "Fresh Home Assistant process lost the cache"
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert len(sim.sent_commands) == before
        # Power on. A status refresh must restore live data, and statistics
        # should refresh promptly instead of waiting for the normal ten minutes.
        sim.config.maint_percent = bytes([40, 25, 30])
        online.set()
        await entry.runtime_data.status.async_refresh()
        for _ in range(100):
            await asyncio.sleep(.2)
            if len(sim.sent_commands) > before and entry.runtime_data.statistics.last_update_success:
                break
        await hass.async_block_till_done()
        values = {s.attributes.get("friendly_name", ""):s for s in hass.states.async_all()}
        assert state("Connected") == "on"
        assert state("Machine status") == "ready"
        assert state("Total drinks") == "45"
        assert len(sim.sent_commands) > before, "No statistics refresh on reconnection"
        assert state("Descaling due") == "30"
        assert state("Filter replacement due") == "25"
        assert next(s for n,s in values.items() if n.endswith("Descaling due")).attributes["not_applicable"] is False
        assert delivered == ["Started: Espresso", "Finished: Espresso", "Started: Descaling", "Finished: Descaling"], delivered
        print(f"PASS: HA flow, {len(values)} states, read-only counters, retry, notifications, durable offline cache and reconnection")
        assert await hass.config_entries.async_unload(entry.entry_id)
    finally:
        await hass.async_stop(force=True)
        stop.set()
        thread.join(timeout=1)
        udp.close()
        sim.stop()
        directory.cleanup()

async def reboot_check(directory, entry_id):
    hass = HomeAssistant(directory)
    try:
        loader.async_setup(hass)
        hass.config.skip_pip = True
        hass.config_entries = config_entries.ConfigEntries(hass, {})
        await hass.config_entries.async_initialize()
        await loader.async_get_custom_components(hass)
        assert await bootstrap.async_load_base_functionality(hass)
        assert await hass.config_entries.async_setup(entry_id)
        await hass.async_block_till_done()
        values = {s.attributes.get("friendly_name", ""): s for s in hass.states.async_all()}
        def entity(label):
            return next(s for name,s in values.items() if name.endswith(label))
        assert entity("Total drinks").state == "45"
        assert entity("Cleaning due").state == "40"
        assert entity("Active rf filter").state == "on"
        assert entity("Fill water").state == "off"
        assert entity("Active rf filter").attributes["cached"] is True
        assert entity("Machine status").state == "off"
        assert entity("Machine status").attributes["state_inferred"] is True
        assert entity("Current operation").state == "Off"
        assert entity("Connected").state == "off"
        assert entity("Statistics last read").state not in ("unavailable", "unknown")
        assert entity("Descaling due").state == "unknown"
        assert entity("Operation events").state != "unavailable"
        print("PASS: fresh HA process restored persistent cache with no UDP reply")
        assert await hass.config_entries.async_unload(entry_id)
    finally:
        await hass.async_stop(force=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--reboot-check":
        asyncio.run(reboot_check(sys.argv[2], sys.argv[3]))
    else:
        asyncio.run(main())
