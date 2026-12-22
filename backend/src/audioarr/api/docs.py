"""``/api/docs``: Swagger UI for the API.

FastAPI's own page takes whatever Swagger UI 5 is newest on a CDN and checks nothing, on a page
that runs with the admin's login. Here the version is fixed, and the browser refuses a file
with any other content (subresource integrity). For a new version take both hashes from the
files of the npm package ``swagger-ui-dist``:
``openssl dgst -sha384 -binary <file> | openssl base64 -A``.
"""

from typing import Final

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

_CDN: Final = "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.36.0"
_SCRIPT_HASH: Final = "sha384-fUpRgC19yPykTqzdrUbdAg8NTiu16NEKf9U12J+IJWCg8/1mEI8f2+PEIz60Wyd+"
_STYLE_HASH: Final = "sha384-z/AtSaOHGn5MJ5auAHXUypohywlIWLBZo1jeGmhdpVIbCnFhxAH92cwdV41oyINc"

_PAGE: Final = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>AudioARR API</title>
<link rel="stylesheet" href="{_CDN}/swagger-ui.css"
  integrity="{_STYLE_HASH}" crossorigin="anonymous">
</head>
<body>
<div id="swagger-ui"></div>
<script src="{_CDN}/swagger-ui-bundle.js"
  integrity="{_SCRIPT_HASH}" crossorigin="anonymous"></script>
<script>
SwaggerUIBundle({{
  url: "/api/openapi.json",
  dom_id: "#swagger-ui",
  layout: "BaseLayout",
  deepLinking: true,
  showExtensions: true,
  showCommonExtensions: true,
  presets: [SwaggerUIBundle.presets.apis, SwaggerUIBundle.SwaggerUIStandalonePreset],
}});
</script>
</body>
</html>
"""


async def _swagger_ui() -> HTMLResponse:
    return HTMLResponse(_PAGE)


def mount_docs(app: FastAPI) -> None:
    """Behind the login like everything below ``/api`` (admins only)."""
    app.add_api_route("/api/docs", _swagger_ui, include_in_schema=False)
