"""Optional local-only Moodle REST reader. No ORM or ingestion side effects."""
import http.client
import json
import os
import socket
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit

FUNCTIONS = (
    "core_webservice_get_site_info",
    "core_enrol_get_users_courses",
    "core_enrol_get_enrolled_users",
    "core_course_get_courses_by_field",
)


def course_roles(value):
    """Missing or malformed provider roles never imply student authority."""
    roles = []
    valid = isinstance(value, list)
    for role in value if isinstance(value, list) else []:
        if not isinstance(role, dict):
            valid = False
            continue
        try:
            role_id = identifier(role.get("roleid"))
            shortname = label(role.get("shortname")).lower()
            name = label(role.get("name"), optional=True) if role.get("name") else None
            if not shortname.isascii() or not all(c.isalnum() or c == "_" for c in shortname):
                raise MoodleUnavailable("Invalid role shortname.")
        except MoodleUnavailable:
            valid = False
            continue
        roles.append({"source_role_id": role_id, "shortname": shortname, "name": name})
    recognized = {"student": "student", "teacher": "teacher", "editingteacher": "teacher",
                  "manager": "manager", "admin": "administrator"}
    categories = sorted({recognized.get(role["shortname"], "unknown") for role in roles})
    if not valid or not categories:
        categories = sorted(set(categories) | {"unknown"})
    return {"roles": roles, "role_data_status": "valid" if valid else "unknown",
            "classifications": categories}


class MoodleUnavailable(Exception):
    """Safe public diagnostic, deliberately excluding remote bodies and secrets."""


def identifier(value):
    if type(value) is not int or value <= 0:
        raise MoodleUnavailable("Moodle returned an invalid source identifier.")
    return str(value)


def label(value, *, optional=False):
    if optional and value is None:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > 255:
        raise MoodleUnavailable("Moodle returned an invalid label.")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise MoodleUnavailable("Moodle returned an unsafe label.")
    return value


class MoodleTransport:
    """Shared bounded loopback transport; callers supply their own fixed allowlist."""
    connect_timeout = 3
    response_timeout = 10
    max_response_bytes = 2 * 1024 * 1024
    def __init__(self, *, base_url, token, functions):
        self.base_url = base_url
        self.token = token
        self.functions = frozenset(functions)
        try:
            url = urlsplit(self.base_url)
            valid = (
                url.scheme == "http" and url.hostname == "127.0.0.1"
                and url.port is not None and 1 <= url.port <= 65535
                and not url.username and not url.password
                and not url.path and not url.query and not url.fragment
                and url.netloc == f"127.0.0.1:{url.port}"
            )
        except ValueError:
            valid = False
        if not valid:
            raise MoodleUnavailable("Configure an exact loopback HTTP Moodle origin.")
        if not isinstance(self.token, str) or len(self.token) != 32 or any(c not in "0123456789abcdef" for c in self.token):
            raise MoodleUnavailable("Configure a valid local Moodle token.")
        self.port = url.port

    def _call(self, function, **parameters):
        if function not in self.functions or {"wstoken", "wsfunction", "moodlewsrestformat"}.intersection(parameters):
            raise MoodleUnavailable("Unsupported Moodle function.")
        body = urlencode({
            "wstoken": self.token, "wsfunction": function,
            "moodlewsrestformat": "json", **parameters,
        })
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=self.connect_timeout)
        try:
            connection.connect()
            connection.sock.settimeout(self.response_timeout)
            connection.request("POST", "/webservice/rest/server.php", body=body,
                               headers={"Content-Type": "application/x-www-form-urlencoded",
                                        "Accept": "application/json"})
            response = connection.getresponse()
            if response.status != 200:
                raise MoodleUnavailable("Moodle HTTP service is unavailable.")
            raw = response.read(self.max_response_bytes + 1)
            if len(raw) > self.max_response_bytes:
                raise MoodleUnavailable("Moodle response exceeds the preview limit.")
            data = json.loads(raw)
            if isinstance(data, dict) and ("exception" in data or "errorcode" in data):
                raise MoodleUnavailable("Moodle rejected the credential or requested service.")
            return data
        except MoodleUnavailable:
            raise
        except (OSError, socket.timeout, http.client.HTTPException, ValueError, RecursionError):
            raise MoodleUnavailable("Moodle could not return a valid response.") from None
        finally:
            connection.close()

class MoodleReader(MoodleTransport):
    page_size = 100
    max_pages = 50

    def __init__(self):
        if os.environ.get("MOODLE_SANDBOX_ENABLED") != "true":
            raise MoodleUnavailable("Local Moodle connector is disabled.")
        super().__init__(base_url=os.environ.get("MOODLE_BASE_URL", ""),
                         token=os.environ.get("MOODLE_TOKEN", ""), functions=FUNCTIONS)

    def site_info(self):
        data = self._call(FUNCTIONS[0])
        if not isinstance(data, dict) or not isinstance(data.get("siteurl"), str):
            raise MoodleUnavailable("Moodle returned invalid site information.")
        if data["siteurl"].rstrip("/") != self.base_url:
            raise MoodleUnavailable("Moodle site identity did not match the configured origin.")
        functions = data.get("functions")
        if not isinstance(functions, list) or not all(isinstance(f, dict) for f in functions):
            raise MoodleUnavailable("Moodle returned an invalid function registry.")
        if not set(FUNCTIONS).issubset({f.get("name") for f in functions if isinstance(f.get("name"), str)}):
            raise MoodleUnavailable("The dedicated Moodle service lacks required functions.")
        return {"source": "moodle-local-sandbox", "site_name": label(data.get("sitename")),
                "integration_user_source_id": identifier(data.get("userid")),
                "release": label(data.get("release"), optional=True)}

    def courses(self, site):
        data = self._call(FUNCTIONS[1], userid=site["integration_user_source_id"])
        if not isinstance(data, list) or len(data) > 100:
            raise MoodleUnavailable("Moodle returned an invalid or excessive course list.")
        courses = []
        seen = set()
        for row in data:
            if not isinstance(row, dict):
                raise MoodleUnavailable("Moodle returned an invalid course.")
            course_id = identifier(row.get("id"))
            if course_id in seen:
                raise MoodleUnavailable("Moodle returned duplicate courses.")
            seen.add(course_id)
            courses.append({"source_id": course_id, "title": label(row.get("fullname")),
                            "shortname": label(row.get("shortname"), optional=True)})
        return courses

    def enrolled_users(self, course_id, *, active_only=False):
        if not isinstance(course_id, str) or not course_id.isascii() or not course_id.isdecimal():
            raise MoodleUnavailable("Moodle course identifier must be a positive integer.")
        identifier(int(course_id))
        users, seen = [], set()
        for page in range(self.max_pages):
            data = self._call(
                FUNCTIONS[2], courseid=course_id,
                **{"options[0][name]": "limitfrom", "options[0][value]": page * self.page_size,
                   "options[1][name]": "limitnumber", "options[1][value]": self.page_size,
                   "options[2][name]": "userfields", "options[2][value]": "id,fullname,roles",
                   "options[3][name]": "sortby", "options[3][value]": "id",
                   **({"options[4][name]": "onlyactive", "options[4][value]": 1} if active_only else {})})
            if not isinstance(data, list) or len(data) > self.page_size:
                raise MoodleUnavailable("Moodle returned an invalid enrollment page.")
            for row in data:
                if not isinstance(row, dict):
                    raise MoodleUnavailable("Moodle returned an invalid enrolled user.")
                user_id = identifier(row.get("id"))
                if user_id in seen:
                    raise MoodleUnavailable("Moodle pagination repeated a source user.")
                seen.add(user_id)
                users.append({"source_id": user_id, "display_name": label(row.get("fullname"), optional=True),
                              **course_roles(row.get("roles"))})
            if len(data) < self.page_size:
                return users
        raise MoodleUnavailable("Moodle enrollment pagination exceeds the preview limit.")

    def scoped_preview(self, course_ids, *, require_sandbox=False):
        """Fetch exact approved course IDs without requesting an all-course list."""
        if not course_ids or len(course_ids) > 100 or len(set(course_ids)) != len(course_ids):
            raise MoodleUnavailable("Approved course scope is unavailable.")
        for course_id in course_ids:
            if not isinstance(course_id, str) or not course_id.isascii() or not course_id.isdecimal():
                raise MoodleUnavailable("Approved course scope is unavailable.")
            identifier(int(course_id))
        site = self.site_info()
        if require_sandbox and (
            site["site_name"] != "EduPulse Fictional Learning Institute"
            or not (site["release"] or "").startswith("4.5.8")
        ):
            raise MoodleUnavailable("Configured sandbox identity is unavailable.")
        courses = []
        for course_id in course_ids:
            data = self._call(FUNCTIONS[3], field="id", value=course_id)
            if not isinstance(data, dict) or data.get("warnings") or not isinstance(data.get("courses"), list):
                raise MoodleUnavailable("The approved Moodle course is unavailable.")
            rows = data["courses"]
            if len(rows) != 1 or not isinstance(rows[0], dict) or identifier(rows[0].get("id")) != course_id:
                raise MoodleUnavailable("The approved Moodle course is unavailable.")
            users = self.enrolled_users(course_id)
            for user in users:
                user["is_service_account"] = user["source_id"] == site["integration_user_source_id"]
                user["is_student"] = (
                    not user["is_service_account"] and user["role_data_status"] == "valid"
                    and user["classifications"] == ["student"]
                )
            courses.append({"source_id": course_id, "title": label(rows[0].get("fullname")),
                            "enrolled_users": users, "enrolled_account_count": len(users),
                            "student_account_count": sum(user["is_student"] for user in users)})
        return {"source": site, "courses": courses,
                "retrieved_at": datetime.now(timezone.utc).isoformat(),
                "mapping_status": "not_checked", "provenance_status": "observed_unverified"}

    def preview(self):
        site = self.site_info()
        courses = self.courses(site)
        for course in courses:
            course["enrolled_users"] = self.enrolled_users(course["source_id"])
            course["source_context"] = ""
            course["mapping"] = "unresolved"
        return {"source": site, "retrieved_at": datetime.now(timezone.utc).isoformat(),
                "courses": courses, "mapping_status": "not_checked",
                "provenance_status": "observed_unverified",
                "term_mapping": "unavailable: Moodle course data does not establish a term"}
