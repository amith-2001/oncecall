"""Baseline: the full gateway and saved steps, but keys belong to one call.

A call back is a new call, so nothing links it to the earlier request.
"""

from oncecall.orchestrator.store import Store
from oncecall.orchestrator.worker import main


class PerCallStore(Store):
    def recent(self, customer_id, since):
        return []

    def unfinished(self, customer_id=None):
        return [] if customer_id else super().unfinished()


if __name__ == "__main__":
    main(PerCallStore)
