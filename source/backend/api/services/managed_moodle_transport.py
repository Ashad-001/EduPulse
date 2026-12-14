"""Bounded transport for administrator-managed Moodle connections."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
import http.client
from hashlib import sha256
import ipaddress
import json
import re
import socket
import ssl
from threading import BoundedSemaphore, Timer
from time import monotonic
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.db import connection

from .moodle import FUNCTIONS, MoodleReader, MoodleUnavailable, identifier

DISCOVERY_FUNCTIONS = frozenset(FUNCTIONS[:2])
ASSIGNMENTS = "mod_assign_get_assignments"
QUIZZES = "mod_quiz_get_quizzes_by_courses"
GRADE_ITEMS = "local_edupulsemanaged_get_grade_items_v1"
ACADEMIC_FUNCTIONS = DISCOVERY_FUNCTIONS | {FUNCTIONS[2], ASSIGNMENTS, QUIZZES, GRADE_ITEMS}
ACADEMIC_EVIDENCE = "local_edupulsemanaged_get_academic_evidence_v2"
EVIDENCE_FUNCTIONS = ACADEMIC_FUNCTIONS | {ACADEMIC_EVIDENCE}
TOKEN = re.compile(r"[a-f0-9]{32}", re.ASCII)
PROVIDER_DENIALS = {
    "invalidtoken": "Moodle did not accept the service token.",
    "accessexception": "The Moodle token does not authorize this service request.",
    "accessdenied": "The Moodle service does not permit this request.",
    "nopermissions": "The Moodle reader lacks access to this course or participant.",
    "errorcoursecontextnotvalid": "The Moodle reader cannot access this course context.",
    "notingroup": "The Moodle reader cannot access this participant's group.",
}
_dns = ThreadPoolExecutor(max_workers=4, thread_name_prefix="moodle-dns")
_slots = BoundedSemaphore(4)


def endpoint(url):
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port
    except (TypeError, ValueError):
        raise MoodleUnavailable("Enter an approved Moodle HTTPS address.") from None
    local = (
        url == getattr(settings, "MOODLE_MANAGED_DISPOSABLE_URL", None)
        and (connection.settings_dict["NAME"] == ":memory:" and connection.vendor == "sqlite"
             or connection.vendor == "mysql" and connection.settings_dict["NAME"] in
                {"test_edupulse_ep019", "test_edupulse_ep025a"})
    )
    local = local or (
        url == getattr(settings, "MOODLE_MANAGED_DISPOSABLE_URL", None) == "http://127.0.0.1:8258"
        and connection.vendor == "mysql"
        and all(connection.settings_dict[key] == value for key, value in (
            ("NAME", "edupulse_ep027b_review"), ("HOST", "127.0.0.1"),
            ("PORT", "3360"), ("USER", "ep027b_app"),
        ))
    )
    local = local or (
        url == getattr(settings, "MOODLE_MANAGED_DISPOSABLE_URL", None) == "http://127.0.0.1:8259"
        and connection.vendor == "mysql"
        and all(connection.settings_dict[key] == value for key, value in (
            ("NAME", "edupulse_ep028b_review"), ("HOST", "127.0.0.1"),
            ("PORT", "3361"), ("USER", "ep028b_app"),
        ))
    )
    local = local or (
        url == getattr(settings, "MOODLE_MANAGED_DISPOSABLE_URL", None) == "http://127.0.0.1:8260"
        and connection.vendor == "mysql"
        and tuple(connection.settings_dict[key] for key in ("NAME", "HOST", "PORT", "USER"))
        == ("edupulse_ep029_review", "127.0.0.1", "3362", "ep029_app")
    )
    if local and host == "127.0.0.1" and parsed.scheme == "http" and port and url == f"http://127.0.0.1:{port}":
        return host, port, "", True
    approved = getattr(settings, "MOODLE_MANAGED_APPROVED_URLS", ())
    if not (
        url in approved and parsed.scheme == "https" and host and port is None
        and re.fullmatch(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}", host)
        and re.fullmatch(r"(?:/[A-Za-z0-9_-]+)*", parsed.path)
        and url == f"https://{host}{parsed.path}"
    ):
        raise MoodleUnavailable("Enter an approved Moodle HTTPS address.")
    return host, 443, parsed.path, False


def public_address(host, port):
    if not _slots.acquire(blocking=False):
        raise MoodleUnavailable("Moodle DNS is busy. Try again.")
    try:
        job = _dns.submit(socket.getaddrinfo, host, port, socket.AF_UNSPEC, socket.SOCK_STREAM)
    except RuntimeError:
        _slots.release()
        raise MoodleUnavailable("Moodle DNS is unavailable.") from None
    job.add_done_callback(lambda _: _slots.release())
    try:
        addresses = {ipaddress.ip_address(result[4][0]) for result in job.result(timeout=3)}
    except (OSError, ValueError, FutureTimeout):
        raise MoodleUnavailable("Moodle DNS is unavailable.") from None
    if not addresses or any(
        not address.is_global or address.is_multicast or address.is_reserved
        or (isinstance(address, ipaddress.IPv6Address) and (
            address.scope_id or address.ipv4_mapped or address.sixtofour or address.teredo
            or address in ipaddress.ip_network("64:ff9b::/96")
        ))
        for address in addresses
    ):
        raise MoodleUnavailable("Moodle DNS contains an address outside the approved network policy.")
    return str(min(addresses, key=lambda address: (address.version, int(address))))


def abort_request(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, port, address):
        super().__init__(host, port, timeout=4, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        transport = socket.create_connection((self.address, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(transport, server_hostname=self.host)
        except BaseException:
            transport.close()
            raise


class ManagedReader(MoodleReader):
    def __init__(self, url, token):
        self.base_url = url
        self.token = token
        self.last_response_digest = None

    def _call(self, function, **parameters):
        if (function not in ACADEMIC_FUNCTIONS and not (
                function == ACADEMIC_EVIDENCE and getattr(settings, "MOODLE_MANAGED_EVIDENCE_ENABLED", False))
                or {"wstoken", "wsfunction", "moodlewsrestformat"}.intersection(parameters)):
            raise MoodleUnavailable("This Moodle function is outside the approved service scope.")
        host, port, path, local = endpoint(self.base_url)
        transport = (http.client.HTTPConnection(host, port, timeout=4) if local
                else PinnedHTTPS(host, port, public_address(host, port)))
        timer = None
        try:
            transport.connect()
            transport.sock.settimeout(5)
            timer = Timer(10, abort_request, args=(transport.sock,))
            timer.daemon = True
            timer.start()
            body = urlencode({**parameters, "wstoken": self.token, "wsfunction": function, "moodlewsrestformat": "json"})
            transport.request("POST", path + "/webservice/rest/server.php", body=body, headers={
                "Accept": "application/json", "Accept-Encoding": "identity",
                "Content-Type": "application/x-www-form-urlencoded",
            })
            response = transport.getresponse()
            if response.status != 200:
                raise MoodleUnavailable("The Moodle service did not accept the request.")
            end = monotonic() + 10
            raw = bytearray()
            while True:
                if monotonic() >= end or len(raw) > self.max_response_bytes:
                    raise MoodleUnavailable("The Moodle response exceeded the permitted limits.")
                part = response.read1(min(65536, self.max_response_bytes + 1 - len(raw)))
                if not part:
                    break
                raw.extend(part)
            self.last_response_digest = sha256(raw).hexdigest()
            data = json.loads(raw)
            if isinstance(data, dict) and ("exception" in data or "errorcode" in data):
                code = data.get("errorcode")
                message = PROVIDER_DENIALS.get(code) if isinstance(code, str) else None
                raise MoodleUnavailable(message or "Moodle rejected the credential or service request.")
            return data
        except (OSError, http.client.HTTPException, ValueError, RecursionError):
            raise MoodleUnavailable("Moodle did not return a valid response.") from None
        finally:
            if timer:
                timer.cancel()
            transport.close()

    def managed_site(self):
        data = self._call(FUNCTIONS[0])
        if (not isinstance(data, dict) or not isinstance(data.get("siteurl"), str)
                or data["siteurl"].rstrip("/") != self.base_url):
            raise MoodleUnavailable("Moodle site identity did not match the configured address.")
        functions = data.get("functions")
        if not isinstance(functions, list) or any(not isinstance(entry, dict) or not isinstance(entry.get("name"), str) for entry in functions):
            raise MoodleUnavailable("Moodle returned invalid service permissions.")
        registry = {entry["name"] for entry in functions}
        rich = registry == EVIDENCE_FUNCTIONS and getattr(settings, "MOODLE_MANAGED_EVIDENCE_ENABLED", False)
        return {
            "integration_user_source_id": identifier(data.get("userid")),
            "authorized": len(registry) == len(functions) and (rich or registry in (DISCOVERY_FUNCTIONS, ACADEMIC_FUNCTIONS)),
            "academic": len(registry) == len(functions) and (rich or registry == ACADEMIC_FUNCTIONS),
            "rich": len(registry) == len(functions) and rich,
        }


def verify_service(url, token):
    site = ManagedReader(url, token).managed_site()
    return site["authorized"] and not site.get("rich")


def discover_courses(url, token, installation_id=None):
    reader = ManagedReader(url, token)
    site = reader.managed_site()
    if not site["authorized"]:
        raise MoodleUnavailable("Moodle service permissions changed. Test the connection again.")
    if installation_id or site.get("rich"):
        from .managed_moodle_contract import verify_installation
        verify_installation(reader, site, installation_id)
    rows = reader.courses(site)
    if any(token in row["title"].casefold() for row in rows):
        raise MoodleUnavailable("Moodle returned an unsafe course label.")
    categories = ["Course metadata", "Participants", "Assessments", "Grade items"] if site["academic"] else ["Course metadata"]
    if site.get("rich"):
        categories += ["Scoped submission, deadline and grading metadata"]
    return [{"source_id": row["source_id"], "title": row["title"], "categories": categories,
             "academic_preview": site["academic"]}
            for row in rows]
