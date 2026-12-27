import pathlib
import sys
import unittest
from jura_connect import load_profile
from jura_connect.simulator import SimulatorConfig, run_in_thread
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "ha_jura"))
from protocol import parse_status, pair, read_statistics, AuthError, InvalidPacket

def packet(payload, idle=True):
    # Independently constructed fixture matching the observed V2 packet structure.
    data = bytearray(110)
    data[2:4] = bytes.fromhex("A5F3")
    data[4:20] = b"TT237W V08.27   "
    data[20:52] = b"Test Jura".ljust(32)
    data[52:68] = b"EF1120M V01.06 ".ljust(16)
    data[68:70] = (15747).to_bytes(2, "big")
    data[109] = 0x91 if idle else 0x90
    data.extend(payload)
    data[0:2] = len(data).to_bytes(2, "big")
    return bytes(data)

class ProtocolTests(unittest.TestCase):
    def test_idle_identity_and_alerts(self):
        stat = parse_status(packet(bytes.fromhex("000400000c000020")))
        self.assertEqual(stat.model, "E8 (ED)")
        self.assertEqual(stat.profile_code, "EF1120")
        self.assertEqual(stat.module_firmware, "TT237W V08.27")
        self.assertIn("coffee_ready", stat.alerts)
        self.assertFalse(stat.running)
        self.assertFalse(stat.coffee_preparing)

    def test_power_off_delay_is_off_not_error(self):
        # Captured E8 (ED) idle UDP payload seven minutes after switch-off.
        stat = parse_status(packet(bytes.fromhex("0000000004010020")))
        self.assertIn("switch_off_delay_active", stat.alerts)
        self.assertEqual(stat.state, "off")
        self.assertNotIn("switch_off_delay_active", stat.errors)
        self.assertFalse(stat.running)

    def test_progress(self):
        stat = parse_status(packet(bytes.fromhex("4102") + bytes(14), idle=False))
        self.assertTrue(stat.running)
        self.assertTrue(stat.coffee_preparing)
        self.assertEqual(stat.subject, "espresso")
        self.assertIsNone(stat.alerts)

    def test_reject_bad_frames(self):
        good = packet(bytes.fromhex("000400000c000020"))
        for bad in (b"", good[:-1], bytes(118), good[:2]+b"xx"+good[4:]):
            with self.subTest(bad=bad[:4]):
                with self.assertRaises(InvalidPacket):
                    parse_status(bad)

    def test_pair_and_read_wire_commands_only(self):
        slots = [0xFFFF] * 64
        slots[0], slots[2], slots[3] = 42, 30, 12
        special = [0xFFFF] * 16
        special[0], special[3] = 7, 7
        cfg = SimulatorConfig(pin="1234", require_user_accept=True, special_counters=special,
                              maint_percent=bytes([40, 0xFF, 20]),
                              product_counters=slots,
                              status_interval=0.1)
        with run_in_thread(cfg) as sim:
            host, port = sim.address
            with self.assertRaises(AuthError):
                pair(host, "9999", port=port)
            token = pair(host, "1234", port=port)
            self.assertTrue(token)
            result = read_statistics(host, "1234", token, load_profile("EF1120"), port=port)
            self.assertEqual(result["maintenance_cleaning_percent"], 40)
            self.assertNotIn("maintenance_filter_change_percent", result)
            self.assertEqual(result["maintenance_descale_percent"], 20)
            self.assertEqual(result["drinks_total"], 42)
            self.assertEqual(result["drink_02"], 30)
            self.assertEqual(result["drink_03"], 12)
            self.assertEqual(result["special_total"], 7)
            self.assertEqual(result["special_03"], 7)
            self.assertTrue(all(c.startswith(("@HP:", "@TG:C0", "@TG:43", "@TR:32,", "@TR:52,")) or not c.strip() for raw in sim.sent_commands if (c := raw.decode("ascii").strip()) is not None), sim.sent_commands)

if __name__ == "__main__":
    unittest.main()
