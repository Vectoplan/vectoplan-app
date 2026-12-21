"""Presentation-only mobile context. Never grants access or changes CSP origins."""
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def is_mobile_client(request_obj) -> bool:
    return str(request_obj.args.get("client_source", "")).lower() == "mobile"


def mobile_url(path: str) -> str:
    """Keep the mobile presentation on local app links, including reloads."""
    if not path or not path.startswith("/") or path.startswith("//"):
        return path
    parts = urlsplit(path)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query.update(allow_embed="1", client_source="mobile")
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def greeting_name(user: dict, profile: dict | None = None) -> str:
    profile = profile or {}
    for value in (
        profile.get("first_name"), profile.get("given_name"),
        profile.get("display_name"), profile.get("name"),
        user.get("display_name"), user.get("displayName"),
    ):
        name = str(value or "").strip()
        # An email fallback is an account identifier, not a personal greeting.
        if name and "@" not in name:
            return name[:160]
    return ""
