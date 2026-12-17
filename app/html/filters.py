from datetime import datetime
from urllib.parse import quote

from jinja2 import pass_environment
from markupsafe import Markup
import json


@pass_environment
def datetime_format(env, value, fmt="%d.%m.%Y %H:%M"):
    if not value:
        return Markup("—")
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            pass
    if isinstance(value, datetime):
        return env.filters["escape"](value.strftime(fmt))
    return Markup("—")


def storage_url(url: str, company_id=None) -> str:
    """Convert stored media references to browser-fetchable URLs.

    * ``yadisk://relative/path`` is rewritten to a signed
      ``/api/storage/yd-file`` proxy URL (requires *company_id*).
    * Local ``/storage/...`` URLs are signed with a path-bound HMAC so the
      browser can fetch them while unsigned legacy links are rejected.
    * Anything else is returned unchanged.
    """
    if not url:
        return url or ""
    url = str(url)
    if url.startswith("yadisk://"):
        relative = url[len("yadisk://"):]
        if company_id is None:
            # Without a company id we cannot sign the URL, so do not emit a
            # proxy link that the backend would reject anyway.
            return url
        from app.utils.signed_urls import build_yd_file_url

        return build_yd_file_url(relative, int(company_id))
    from app.utils.signed_urls import sign_media_url

    return sign_media_url(url) or url


def tojson_filter(value) -> Markup:
    """Custom JSON filter that handles datetime objects and other Python types.

    Returns ``Markup`` so Jinja2 auto-escaping does **not** mangle the
    JSON (e.g. turning ``"`` into ``&quot;``).  This is critical when the
    output is placed inside ``<script type="application/json">`` tags,
    because browsers do not decode HTML entities in script content.

    The ``</`` sequence is escaped to ``<\\/`` to prevent premature
    closing of a ``<script>`` block in the HTML parser.
    """

    def _json_serializer(obj: object) -> object:
        if isinstance(obj, datetime):
            return obj.isoformat()
        if hasattr(obj, "__dict__"):
            return obj.__dict__
        raise TypeError(f"Type {type(obj)} not serializable")

    try:
        raw = json.dumps(value, default=_json_serializer, ensure_ascii=False)
    except (TypeError, ValueError):
        raw = json.dumps(str(value), ensure_ascii=False)

    # Prevent "</script>" inside JSON from breaking the HTML parser.
    safe = raw.replace("</", "<\\/")
    return Markup(safe)