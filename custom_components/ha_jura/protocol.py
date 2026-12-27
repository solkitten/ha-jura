"""Read-only V2 transport. No machine-control commands."""
from __future__ import annotations

from dataclasses import dataclass
from ipaddress import IPv4Address
import socket

from jura_connect import JuraClient, MachineStatus, PairingTimeout, load_profile, lookup_by_article_number
from jura_connect.progress import ProductProgress, ProgressType

PORT = 51515
POLL_MAGIC = bytes.fromhex("0010A5F3")
DEVICE_NAME = "Home Assistant"
PAIR_TIMEOUT = 90
READ_TIMEOUT = 2


class InvalidPacket(ValueError):
    """Invalid or unsupported V2 response."""


class AuthError(RuntimeError):
    """PIN or stored pairing was refused."""


@dataclass(frozen=True)
class Status:
    model: str
    profile_code: str
    module_firmware: str
    machine_firmware: str
    article: int
    running: bool
    coffee_preparing: bool | None
    state: str
    alerts: tuple[str, ...] | None
    errors: tuple[str, ...] | None
    reminders: tuple[str, ...] | None
    subject: str | None = None
    progress: int | None = None
    operation_kind: str | None = None
    operation_complete: bool = False


def parse_status(data: bytes) -> Status:
    if (len(data) < 112 or int.from_bytes(data[:2], "big") != len(data)
            or int.from_bytes(data[2:4], "big") & 0xCFFF != 0x85F3):
        raise InvalidPacket("Invalid Jura status datagram")
    def field(start, end):
        return data[start:end].decode("ascii", "replace").strip(" \0")
    article = int.from_bytes(data[68:70], "big")
    entry = lookup_by_article_number(article)
    if entry is None:
        raise InvalidPacket("Unrecognized Jura article number")
    profile = load_profile(entry.ef_code)
    identity = dict(model=entry.friendly_name, profile_code=entry.ef_code,
                    module_firmware=field(4,20), machine_firmware=field(52,68),
                    article=article)
    payload = data[110:]
    if data[109] & 1:
        if len(payload) < 7:
            raise InvalidPacket("Truncated idle status")
        status = MachineStatus.parse("@TF:" + payload.hex(), profile=profile)
        errors = tuple(error for error in status.errors if error != "switch_off_delay_active")
        if errors:
            state = "needs_attention"
        elif "heating_up" in status.active_alerts:
            state = "heating"
        elif "coffee_rinsing" in status.active_alerts:
            state = "rinsing"
        elif "switch_off_delay_active" in status.active_alerts:
            state = "off"
        elif "coffee_ready" in status.active_alerts:
            state = "ready"
        else:
            state = "idle"
        return Status(**identity, running=False, coffee_preparing=False,
                      state=state, alerts=status.active_alerts,
                      errors=errors, reminders=status.process,
                      subject="coffee_rinse" if state == "rinsing" else None,
                      operation_kind="maintenance" if state == "rinsing" else None)
    # During a product/process UDP carries progress, not the idle alert bits.
    try:
        p = ProductProgress.parse("@TV:" + payload.hex(), profile=profile)
    except ValueError:
        return Status(**identity, running=True, coffee_preparing=None,
                      state="running", alerts=None, errors=None, reminders=None)
    state = p.state_name.lower()
    # State families identify maintenance even when byte 1 is missing/ambiguous.
    process = next((name for prefix, name in (
        ("descalify_", "descale"), ("filter_rinse_", "filter_change"),
        ("cleaning_", "cleaning"), ("cappu_clean_", "cappu_clean"),
    ) if state.startswith(prefix)), None)
    product = None
    if not process and state not in ("wifi_configuration", "aroma_preselect", "quality_assistant", "p_mode", "invalid"):
        if p.progress_type is ProgressType.PROCESS:
            process = p.process
        elif p.progress_type is ProgressType.PRODUCT:
            product = profile.product_by_code.get(p.item_code)
    subject = process or (product.name if product else None)
    kind = "maintenance" if process else ("drink" if product else None)
    complete = bool((process and state.endswith("_finish")) or (product and p.is_complete))
    coffee = (product.kind in ("C", "CM") and not complete) if product else (False if process else None)
    percent = p.percent if p.percent is not None and 0 <= p.percent <= 100 else None
    return Status(**identity, running=True, coffee_preparing=coffee,
                  state=state, subject=subject, progress=percent,
                  alerts=None, errors=None, reminders=None, operation_kind=kind,
                  operation_complete=complete)


def poll_status(host: str, *, port=PORT, timeout=READ_TIMEOUT) -> Status:
    ip = IPv4Address(host)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        # A connected UDP socket accepts replies only from this device and port.
        sock.connect((str(ip), port))
        sock.send(POLL_MAGIC + ip.packed + bytes(8))
        return parse_status(sock.recv(2048))


def _client(host, pin, token, port, profile=None):
    return JuraClient(host, port, pin=pin, conn_id=DEVICE_NAME, auth_hash=token,
                      profile=profile, connect_timeout=READ_TIMEOUT,
                      read_timeout=READ_TIMEOUT)


def pair(host: str, pin: str, *, port=PORT) -> str:
    """Normal PIN pairing; the user must confirm on the coffee machine."""
    client = _client(host, pin, "", port)
    try:
        result = client.pair(timeout=PAIR_TIMEOUT)
        if result.state != "CORRECT" or not result.new_hash:
            raise AuthError("Pairing rejected or no token received")
        return result.new_hash
    finally:
        # The V2 client uses short TCP bursts and closes its socket directly.
        client.conn.close()


def read_statistics(host: str, pin: str, token: str, profile, *, port=PORT) -> dict[str, int]:
    """Only read maintenance and product counter banks declared by the profile."""
    client = _client(host, pin, token, port, profile)
    values: dict[str, int] = {}
    try:
        if client.connect(timeout=READ_TIMEOUT).state != "CORRECT":
            raise AuthError("Stored pairing was rejected")
        percents = client.read_maintenance_percent(timeout=READ_TIMEOUT)
        values.update({f"maintenance_{key}_percent": value
                       for key, value in percents.percent if 0 <= value <= 100})
        try:
            counts = client.read_maintenance_counter(timeout=READ_TIMEOUT)
        except (OSError, ValueError, RuntimeError):
            return values
        values.update({f"maintenance_{key}_cycles": value for key, value in counts.counters})
        # Unsupported/missing optional counters stay unknown, never fabricated.
        try:
            products = client.read_product_counters(timeout_per_page=READ_TIMEOUT)
        except (OSError, ValueError, RuntimeError):
            return values
        values["drinks_total"] = products.total
        values.update({f"drink_{int(code, 16):02X}": value
                       for code, value in products.by_code.items()})
        # Only known, declared special bank; no undocumented bank probing.
        if profile.declares_counter_bank("@TR:52"):
            try:
                special = client.read_counter_bank("@TR:52", timeout_per_page=READ_TIMEOUT)
            except (OSError, ValueError, RuntimeError):
                return values
            if special is not None:
                values['special_total'] = special.total
                values.update({f'special_named_{name}': value for name, value in special.by_name.items()})
                values.update({f"special_{int(code, 16):02X}": value
                               for code, value in special.by_code.items()})
        return values
    finally:
        client.conn.close()
