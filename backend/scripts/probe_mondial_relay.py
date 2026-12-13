r"""Probe the real Mondial Relay WSI4 search with the credentials from .env.

Run outside the offline sandbox, from ``backend/``:

    .\.venv\Scripts\python.exe scripts\probe_mondial_relay.py --postcode 20000 --limit 3

Credentials are never hard-coded here: the adapter reads them from ``app.config``
(.env / environment). The call goes through the registry, so it uses the configured
per-carrier rate limit and retry policy.
"""

from __future__ import annotations

import argparse
import sys

import httpx

from app.carriers.errors import CarrierError
from app.carriers.registry import build_registry
from app.config import settings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-url",
        default=settings.mondial_relay_base_url,
        help="SOAP endpoint (default: MONDIAL_RELAY_BASE_URL from settings)",
    )
    parser.add_argument("--postcode", default="20000", help="postcode to search (default: 20000)")
    parser.add_argument("--limit", type=int, default=3, help="max points, 1-30 (default: 3)")
    args = parser.parse_args()

    probe_settings = settings.model_copy(
        update={"mondial_relay_base_url": args.base_url}
    )
    with httpx.Client() as client:
        registry = build_registry(probe_settings, client)
        adapter = registry["mondial_relay"]
        try:
            points = adapter.find_pickup_points(args.postcode, limit=args.limit)
        except CarrierError as exc:
            print(
                f"{exc.__class__.__name__}: code={exc.code} message={exc.message}",
                file=sys.stderr,
            )
            return 1

    print(f"{len(points)} pickup points")
    for point in points:
        print(
            f"{point.id}\t{point.name}\t{point.address}, {point.postcode} {point.city}"
            f"\t{point.latitude},{point.longitude}\t{point.opening_hours}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
