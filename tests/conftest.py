import os

from . import session_config

os.environ["PYSOURCE_TESTING"] = "1"


def pytest_report_header(config):
    if config.getoption("verbose") > 0:
        session_config.verbose = True
