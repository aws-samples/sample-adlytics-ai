# SPDX-License-Identifier: MIT-0
"""The Amazon forecast read service the routes and the `forecast_amazon_*` tools share (ADR-165).

Callers may rely on:
- every request reads CURRENT once, then one concurrent round of items keyed by the generation it
  names, so a publish between the two reads never mixes generations;
- every figure returned is the publisher's stored `{value, display, stream}`;
- a store failure leaves as `FORECAST_STORE_UNAVAILABLE`, and an item that fails validation or a
  META that CURRENT names but the table lacks as `FORECAST_STORE_INCOMPLETE` (both 503).
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from botocore.exceptions import BotoCoreError, ClientError
from pydantic import ValidationError as PydanticValidationError

from adapters.config import DemandForecastReaderValues
from adapters.inbound.forecast_read.service import ReadContext
from domain.forecasting import read_api
from domain.forecasting.amazon_boundary import AmazonGenerationMetaV1, AmazonProductV1
from domain.forecasting.amazon_generation import AmazonForecastPolicy
from domain.forecasting.amazon_read_api import (
    AmazonDetailSource,
    AmazonForecastDetailV1,
    AmazonForecastListV1,
    AmazonForecastStatusV1,
    AmazonLastAttemptV1,
    AmazonListSource,
    AmazonPointer,
    AmazonServing,
    AmazonStatusSource,
    amazon_freshness,
    build_detail,
    build_list,
    build_status,
    store_incomplete,
)
from domain.forecasting.read_api import FreshnessV1
from domain.shared_kernel.errors import DependencyError
from ports.outbound.amazon_forecast import AmazonCurrent, AmazonForecastReaderPort, amazon_set_id

__all__ = ["AmazonForecastReadService", "AmazonListLookup", "AmazonProducts"]


@dataclass(frozen=True, slots=True)
class AmazonProducts:
    """The tools' read: the generation's META and one stored item, or None, per ASIN."""

    meta: AmazonGenerationMetaV1 | None
    pointer: AmazonPointer
    products: tuple[AmazonProductV1 | None, ...]


@dataclass(frozen=True, slots=True)
class AmazonListLookup:
    """One list page and the read it came from."""

    response: AmazonForecastListV1
    read: AmazonProducts


def _pointer(current: AmazonCurrent | None) -> AmazonPointer:
    if current is None:
        return AmazonPointer(None, None, None)
    attempt = current.last_attempt
    return AmazonPointer(
        generation_id=current.generation_id,
        forecast_observed_day=current.forecast_observed_day,
        last_attempt=None
        if attempt is None
        else AmazonLastAttemptV1(
            outcome=attempt.outcome.value,
            at=read_api.api_instant(attempt.at),
            code=attempt.code,
        ),
    )


def _guarded[T](call: Callable[[], T]) -> T:
    try:
        return call()
    except ClientError, BotoCoreError:
        raise DependencyError(
            read_api.FORECAST_STORE_UNAVAILABLE, "The Amazon forecast store is unavailable."
        ) from None
    except PydanticValidationError:
        raise store_incomplete("A stored Amazon forecast item failed validation.") from None


class AmazonForecastReadService:
    """Reads one CURRENT, then one round of items, and builds the API responses."""

    def __init__(
        self,
        store: AmazonForecastReaderPort,
        values: DemandForecastReaderValues,
        policy: AmazonForecastPolicy,
    ) -> None:
        self._store = store
        self._values = values
        self._policy = policy
        self._set_id = amazon_set_id(values.marketplace_key)
        self._serving = AmazonServing(
            views=policy.views,
            default_view_weeks=policy.default_view_weeks,
            sell_in_bands=tuple(band.value for band in policy.sell_in_bands),  # pyright: ignore[reportArgumentType]
            default_band=policy.default_band.value,  # pyright: ignore[reportArgumentType]
        )

    @property
    def policy(self) -> AmazonForecastPolicy:
        """The serving policy the tools validate their arguments against."""
        return self._policy

    @property
    def chronos_available(self) -> bool:
        """Whether this deployment serves the Chronos-2 forecast too."""
        return self._values.chronos_enabled

    def _current(self) -> tuple[AmazonCurrent | None, AmazonPointer]:
        current = _guarded(lambda: self._store.get_current(self._set_id))
        return current, _pointer(current)

    def _meta(self, generation_id: str | None) -> AmazonGenerationMetaV1 | None:
        if generation_id is None:
            return None
        meta = _guarded(lambda: self._store.read_meta(generation_id))
        if meta is None:
            raise store_incomplete(f"CURRENT names {generation_id}, which has no META.")
        return meta

    def list_page(self, page: int, context: ReadContext) -> AmazonForecastListV1:
        """Return one page of the ranked roster; page 1 is read from META."""
        return self.list_lookup(page, context).response

    def list_lookup(self, page: int, context: ReadContext) -> AmazonListLookup:
        """Return one page with the META and pointer it was read from, in one read plan."""
        _, pointer = self._current()
        generation = pointer.generation_id
        with ThreadPoolExecutor(max_workers=2) as pool:
            meta_future = pool.submit(self._meta, generation)
            page_future = (
                pool.submit(lambda: _guarded(lambda: self._store.read_page(str(generation), page)))
                if generation is not None and page > 1
                else None
            )
            meta = meta_future.result()
            stored_page = None if page_future is None else page_future.result()
        if meta is not None and page > 1 and page <= meta.page_count and stored_page is None:
            raise store_incomplete(f"{generation} has no page {page}.")
        rows = (
            ()
            if meta is None
            else meta.first_page
            if page == 1
            else (() if stored_page is None else stored_page.rows)
        )
        response = build_list(
            AmazonListSource(
                pointer=pointer,
                meta=meta,
                page=page,
                rows=rows,
                freshness=amazon_freshness(
                    pointer, context.now, self._policy.limits.stale_after_days
                ),
                chronos_available=self.chronos_available,
                serving=self._serving,
            )
        )
        return AmazonListLookup(response, AmazonProducts(meta, pointer, ()))

    def products(self, asins: tuple[str, ...]) -> AmazonProducts:
        """Return META and each requested product's stored item, in request order."""
        _, pointer = self._current()
        generation = pointer.generation_id
        if generation is None:
            return AmazonProducts(None, pointer, tuple(None for _ in asins))
        with ThreadPoolExecutor(max_workers=min(8, len(asins) + 1)) as pool:
            meta_future = pool.submit(self._meta, generation)
            futures = [pool.submit(self._product, generation, asin) for asin in asins]
            meta = meta_future.result()
            found = tuple(future.result() for future in futures)
        return AmazonProducts(meta, pointer, found)

    def _product(self, generation_id: str, asin: str) -> AmazonProductV1 | None:
        return _guarded(lambda: self._store.read_product(generation_id, asin))

    def detail(self, asin: str, context: ReadContext) -> AmazonForecastDetailV1:
        """Return one product's stored item, or say why it isn't served."""
        read = self.products((asin,))
        return build_detail(
            AmazonDetailSource(
                asin=asin,
                meta=read.meta,
                product=read.products[0],
                freshness=amazon_freshness(
                    read.pointer, context.now, self._policy.limits.stale_after_days
                ),
                chronos_available=self.chronos_available,
                serving=self._serving,
            )
        )

    def status(self, context: ReadContext) -> AmazonForecastStatusV1:
        """Return the served generation, its freshness, the last run and the next check."""
        _, pointer = self._current()
        meta = self._meta(pointer.generation_id)
        return build_status(
            AmazonStatusSource(
                pointer=pointer,
                meta=meta,
                freshness=amazon_freshness(
                    pointer, context.now, self._policy.limits.stale_after_days
                ),
                chronos_available=self.chronos_available,
                now=context.now,
                schedule=self._values.amazon_check_schedule,
            )
        )

    def freshness_of(self, read: AmazonProducts, context: ReadContext) -> FreshnessV1:
        """Return the freshness a tool answer states, from the pointer it read."""
        return amazon_freshness(read.pointer, context.now, self._policy.limits.stale_after_days)
