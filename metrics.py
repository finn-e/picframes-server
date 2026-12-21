# ==========================================================================================
# DESCRIPTION: Prometheus request metrics for the Flask server. Counts and timings per route
# PATTERN (never the URL, so ids, tokens and query strings cannot reach a label). Served by a
# separate listener on its own port (METRICS_PORT), started from gunicorn.conf.py; no Service or
# Ingress exposes it, so the public app never serves /metrics.
# DEPENDENCIES: prometheus_client, Flask
# ==========================================================================================
import os
import time

from flask import g, request
from prometheus_client import Counter, Histogram, start_http_server

REQUESTS = Counter('picframes_http_requests_total', 'HTTP requests handled', ['method', 'route', 'status'])
DURATION = Histogram(
    'picframes_http_request_duration_seconds', 'HTTP request duration in seconds', ['method', 'route'],
    buckets=(0.005, 0.025, 0.1, 0.25, 0.5, 1, 2.5, 10, 30, 120),
)


def init_metrics(app):
    """Register the timing hook FIRST (before the auth gate), so redirects to /login are counted too."""

    @app.before_request
    def _start_timer():
        g._metrics_started = time.perf_counter()

    @app.after_request
    def _record(response):
        # url_rule is the pattern ('/api/entries/<int:id>'); None for paths that matched no route.
        rule = request.url_rule.rule if request.url_rule is not None else 'unmatched'
        started = g.pop('_metrics_started', None)
        REQUESTS.labels(request.method, rule, str(response.status_code)).inc()
        if started is not None:
            DURATION.labels(request.method, rule).observe(time.perf_counter() - started)
        return response


def start_metrics_server(env=None, registry=None):
    """Start the metrics listener when METRICS_PORT is set; returns the port, or None when off."""
    port = (os.environ if env is None else env).get('METRICS_PORT')
    if not port:
        return None
    kwargs = {'registry': registry} if registry is not None else {}
    start_http_server(int(port), addr='0.0.0.0', **kwargs)  # in-cluster only; no Service or Ingress points here
    return int(port)
