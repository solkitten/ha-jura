"""Run in isolated Linux HA 2026.12+ with jura-connect installed."""
import asyncio
import pathlib
import shutil
import socket
import tempfile
import threading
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
    def udp_loop():
        while not stop.is_set():
            try:
                payload, addr = udp.recvfrom(1024)
            except TimeoutError:
                continue
            assert payload == bytes.fromhex("0010A5F37F000001") + bytes(8)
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
        assert state("Filter replacement due") == "unavailable"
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
        prior = len(sim.sent_commands)
        await entry.runtime_data.statistics.async_refresh()
        assert len(sim.sent_commands) == prior, "TCP request during a drink"
        frame[0] = packet(bytes.fromhex("000400000c000020"))
        await entry.runtime_data.status.async_refresh()
        await hass.async_block_till_done()
        values = {s.attributes.get("friendly_name", ""):s for s in hass.states.async_all()}
        assert state("Coffee preparing") == "off"
        print(f"PASS: HA flow, {len(values)} states, read-only counters, brew off/on/off, no TCP during brew")
        assert await hass.config_entries.async_unload(entry.entry_id)
    finally:
        await hass.async_stop(force=True)
        stop.set()
        thread.join(timeout=1)
        udp.close()
        sim.stop()
        directory.cleanup()

if __name__ == "__main__":
    asyncio.run(main())
