"""Interpret operation edges independent of Home Assistant and notification delivery."""
from dataclasses import dataclass

NOTIFY_TARGET = "notify_target"
NOTIFY_OPERATIONS = "notify_operations"
NOTIFY_START = "notify_start"
NOTIFY_END = "notify_end"

MAINTENANCE_OPERATIONS = {
    "coffee_rinse": "Coffee system rinse",
    "cappu_rinse": "Milk system rinse",
    "cappu_clean": "Milk system cleaning",
    "cleaning": "Cleaning",
    "descale": "Descaling",
    "filter_change": "Filter replacement",
}
RU_LABELS = {
    "espresso": "Эспрессо", "coffee": "Кофе", "americano": "Американо",
    "cortado": "Кортадо", "lungo": "Лунго", "cappuccino": "Капучино",
    "latte_macchiato": "Латте макиато", "espresso_macchiato": "Эспрессо макиато",
    "flat_white": "Флэт уайт", "espresso_doppio": "Доппио",
    "milk_foam": "Молочная пена", "hotwater_portion_normal": "Горячая вода",
    "2x_espresso": "Двойная порция эспрессо", "2x_coffee": "Двойная порция кофе",
    "powderproduct": "Молотый кофе",
    "coffee_rinse": "Промывка кофейной системы", "cappu_rinse": "Промывка молочной системы",
    "cappu_clean": "Очистка молочной системы", "cleaning": "Очистка",
    "descale": "Декальцинация", "filter_change": "Замена фильтра",
}


def operation_label(name, language="en"):
    if language.startswith("ru") and name in RU_LABELS:
        return RU_LABELS[name]
    return MAINTENANCE_OPERATIONS.get(name, name.replace("_", " ").capitalize())


@dataclass(frozen=True)
class OperationEvent:
    event_type: str
    kind: str
    operation: str

    @property
    def key(self):
        return f"{self.kind}:{self.operation}"


class OperationTracker:
    """Emit one edge per observed operation, even when ENJOY repeats."""

    def __init__(self):
        self.observed = False
        self.active = None
        self.finished = False

    def update(self, status) -> list[OperationEvent]:
        if status is None:
            # Lost communication is not evidence that preparation finished.
            self.observed = False
            self.active = None
            self.finished = False
            return []
        key = (status.operation_kind, status.subject) if status.operation_kind and status.subject else None
        if not self.observed:
            self.observed = True
            self.active = key
            self.finished = status.operation_complete
            return []  # Baseline after setup/reload: never invent a start.
        events = []
        if key is None:
            if status.running:
                # A temporary generic warning/progress frame is not an ending.
                return events
            if self.active and not self.finished:
                events.append(OperationEvent("operation_ended", *self.active))
            self.active = None
            self.finished = False
            return events
        if key != self.active:
            if self.active and not self.finished:
                events.append(OperationEvent("operation_ended", *self.active))
            self.active = key
            self.finished = False
            if not status.operation_complete:
                events.append(OperationEvent("operation_started", *key))
        elif self.finished and not status.operation_complete:
            # Consecutive identical drinks can transition directly from ENJOY.
            self.finished = False
            events.append(OperationEvent("operation_started", *key))
        if status.operation_complete and not self.finished:
            self.finished = True
            events.append(OperationEvent("operation_finished", *key))
        return events


def notification_selected(event, options):
    target = options.get(NOTIFY_TARGET)
    if not target or target == "disabled" or event.key not in options.get(NOTIFY_OPERATIONS, ()):
        return False
    return bool(options.get(NOTIFY_START if event.event_type == "operation_started" else NOTIFY_END, False))
