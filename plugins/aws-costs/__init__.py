"""aws-costs: after every model call, note what AWS counted. See ledger.py.

post_api_request    = the agents' own calls, one per answer
post_auxiliary_call = Hermes's background calls (chat titles, summaries of long chats, ...)
"""
from __future__ import annotations

import logging
from pathlib import Path

from . import ledger

logger = logging.getLogger(__name__)


def register(ctx) -> None:
    def note(source: str):
        def hook(provider="", base_url="", model="", usage=None, **kw):
            region = ledger.region_of(base_url)
            if provider != "bedrock" and not region:
                return
            try:
                from hermes_constants import get_routing_process_hermes_home

                ledger.record(Path(get_routing_process_hermes_home()), model=model, region=region, source=source, usage=usage)
            except Exception as exc:  # bookkeeping must never break an answer
                logger.warning("aws-costs: a call to %s wasn't recorded: %s", model, exc)
        return hook

    ctx.register_hook("post_api_request", note("chat"))
    ctx.register_hook("post_auxiliary_call", note("background"))
