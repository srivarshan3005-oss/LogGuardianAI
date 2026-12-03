"""Pure image privacy helpers; policy inputs are resolved by the governance layer."""
from __future__ import annotations

import io
from PIL import Image


def can_send_image_pixels(server_opt_in: bool, organization_external_ai_allowed: bool,
                          organization_consent_recorded: bool) -> bool:
    """Fail closed: server opt-in, org policy and recorded org consent are all mandatory."""
    return bool(server_opt_in and organization_external_ai_allowed and organization_consent_recorded)


def normalize_image_for_ai(raw: bytes) -> bytes:
    """Re-encode pixels as JPEG to remove metadata; does not visually redact image content."""
    with Image.open(io.BytesIO(raw)) as source:
        output = io.BytesIO()
        if source.mode in ("RGBA", "LA") or "transparency" in source.info:
            rgba = source.convert("RGBA")
            background = Image.new("RGBA", rgba.size, "white")
            background.alpha_composite(rgba)
            pixels = background.convert("RGB")
        else:
            pixels = source.convert("RGB")
        pixels.save(output, format="JPEG", quality=90, optimize=True)
        return output.getvalue()
