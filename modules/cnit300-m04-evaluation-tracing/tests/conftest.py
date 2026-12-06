"""Show which implementation the lab tests run against, so a green run is never ambiguous."""
import os


def pytest_report_header(config):
    impl = os.environ.get("CNIT300_IMPL", "solution")
    hint = "" if impl == "starter" else '   (set $env:CNIT300_IMPL = "starter" to test your work)'
    return f"CNIT300_IMPL={impl}{hint}"
