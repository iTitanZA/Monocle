"""Monocle - Game library aggregator Python sidecar."""

__version__ = "0.1.0"

# Descriptive User-Agent for outbound HTTP requests. Third-party game sites and
# APIs commonly block or rate-limit the default "python-requests/x.y" agent --
# CheapShark returns HTTP 400 ("Missing or generic User-Agent header detected").
USER_AGENT = f"Monocle/{__version__} (+https://github.com/iTitanZA/Monocle) game-library-manager"
HTTP_HEADERS = {"User-Agent": USER_AGENT}
