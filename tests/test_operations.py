import unittest
from test_protocol import packet, parse_status
from operations import OperationTracker, notification_selected

def idle():
    return parse_status(packet(bytes.fromhex("000400000c000020")))

def active(code, item):
    return parse_status(packet(bytes([code, item]) + bytes(14), idle=False))

class OperationTests(unittest.TestCase):
    def test_decode_drink_and_descaling(self):
        espresso = active(0x41, 2)
        self.assertEqual((espresso.operation_kind, espresso.subject), ("drink","espresso"))
        self.assertFalse(espresso.operation_complete)
        descale = active(0x54, 0x25)
        self.assertEqual((descale.operation_kind, descale.subject), ("maintenance","descale"))
        self.assertTrue(active(0x56, 0x25).operation_complete)
        self.assertTrue(active(0x3e, 2).operation_complete)

    def test_wifi_and_preselection_not_operations_even_if_product_byte_matches(self):
        for state in (0xEF, 0xFE, 0x7E):
            stat = active(state, 2)
            self.assertIsNone(stat.operation_kind)
            self.assertIsNone(stat.subject)
            self.assertIsNot(stat.coffee_preparing, True)

    def test_operations_emit_only_edges(self):
        tracker = OperationTracker()
        self.assertEqual(tracker.update(idle()), [])
        start = tracker.update(active(0x41, 2))
        self.assertEqual([(e.event_type, e.operation) for e in start], [("operation_started","espresso")])
        self.assertEqual(tracker.update(active(0x3c, 2)), [])
        end = tracker.update(active(0x3e, 2))
        self.assertEqual([(e.event_type, e.operation) for e in end], [("operation_finished","espresso")])
        self.assertEqual(tracker.update(active(0x3e, 2)), [])
        self.assertEqual(tracker.update(idle()), [])
        self.assertEqual(tracker.update(active(0x54, 0x25))[0].operation, "descale")
        self.assertEqual(tracker.update(active(0x56, 0x25))[0].event_type, "operation_finished")
        self.assertEqual(tracker.update(idle()), [])

    def test_cancel_disconnect_and_reload_not_false_completion(self):
        tracker = OperationTracker()
        self.assertEqual(tracker.update(active(0x41, 2)), [])
        self.assertEqual(tracker.update(idle())[0].event_type, "operation_ended")
        self.assertEqual(tracker.update(active(0x41, 2))[0].event_type, "operation_started")
        self.assertEqual(tracker.update(None), [])
        self.assertEqual(tracker.update(idle()), [])
        self.assertEqual(tracker.update(active(0x41, 3))[0].operation, "coffee")

    def test_notification_selection(self):
        tracker = OperationTracker()
        tracker.update(idle())
        start = tracker.update(active(0x41, 2))[0]
        self.assertFalse(notification_selected(start, {}))
        self.assertFalse(notification_selected(start, {"notify_target":"persistent", "notify_operations":["drink:coffee"], "notify_start":True}))
        self.assertTrue(notification_selected(start, {"notify_target":"persistent", "notify_operations":["drink:espresso"], "notify_start":True}))
        finish = tracker.update(active(0x3e, 2))[0]
        self.assertFalse(notification_selected(finish, {"notify_target":"persistent", "notify_operations":["drink:espresso"], "notify_start":True, "notify_end":False}))
