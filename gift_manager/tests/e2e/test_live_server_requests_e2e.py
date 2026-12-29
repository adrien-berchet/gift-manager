"""The requests that a page leaves running end before the database is reset."""

import threading
import time

import pytest
from django.core.signals import request_started


@pytest.mark.django_db(transaction=True)
@pytest.mark.frontend
@pytest.mark.e2e
def test_a_request_outlives_its_page_until_it_is_waited_for(
    page, live_server, finish_live_server_requests
):
    started, finished = threading.Event(), threading.Event()

    def slow_down(**kwargs):
        started.set()
        time.sleep(1)
        finished.set()

    page.goto(f"{live_server.url}/accounts/login/", wait_until="networkidle")
    request_started.connect(slow_down)
    try:
        page.evaluate("() => { fetch('/accounts/login/'); }")
        assert started.wait(timeout=5)
        page.context.close()
        assert not finished.is_set()

        finish_live_server_requests()
    finally:
        request_started.disconnect(slow_down)

    assert finished.is_set()
