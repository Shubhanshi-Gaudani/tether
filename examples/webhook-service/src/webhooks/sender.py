"""Send webhook events to subscriber URLs."""

import requests

from src.log import log


def send(url: str, payload: dict) -> int:
    response = requests.post(url, json=payload, timeout=5)
    log("webhook sent", url=url, status=response.status_code)
    return response.status_code
