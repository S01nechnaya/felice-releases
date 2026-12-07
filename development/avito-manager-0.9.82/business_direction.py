"""PROTOTYPE — evidence-preserving business-direction aggregation, no API.

Title-only classification is tentative and never certifies target leads.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Iterable, Iterator

KINDS = {'kitchens', 'wardrobes', 'other_furniture', 'jobs', 'other', 'unclassified'}

@dataclass(frozen=True)
class Listing:
    listing_id: str
    title: str
    confirmed_direction: str = ''

@dataclass(frozen=True)
class Classified:
    listing_id: str
    direction: str
    confirmed: bool

@dataclass(frozen=True)
class DailyMetric:
    listing_id: str
    day: str
    name: str
    value: int | None
    confirmed: bool

def classify(listing: Listing) -> Classified:
    if listing.confirmed_direction:
        if listing.confirmed_direction not in KINDS:
            raise ValueError('Unknown confirmed direction')
        return Classified(listing.listing_id, listing.confirmed_direction, True)
    title = listing.title.casefold()
    if any(x in title for x in ('ваканси', 'ищем сотрудника', 'требуется', 'кромщик', 'работа на фабрик')):
        return Classified(listing.listing_id, 'jobs', False)
    if 'кухн' in title:
        return Classified(listing.listing_id, 'kitchens', False)
    if 'шкаф' in title or 'гардеробн' in title:
        return Classified(listing.listing_id, 'wardrobes', False)
    return Classified(listing.listing_id, 'unclassified', False)

def pages(records: Iterable[Listing], page_size: int = 50) -> Iterator[list[Listing]]:
    if not 1 <= page_size <= 500:
        raise ValueError('Invalid page size')
    seen: set[str] = set()
    page: list[Listing] = []
    for r in records:
        if not r.listing_id or r.listing_id in seen:
            raise ValueError('Missing or duplicated listing id')
        seen.add(r.listing_id)
        page.append(r)
        if len(page) == page_size:
            yield page
            page = []
    if page:
        yield page

def direction_totals(listings: list[Listing], metrics: list[DailyMetric],
                     direction: str, expected_days: set[str], inventory_complete: bool = False) -> dict:
    """Never infer full totals/rankings from partial rows or title guesses."""
    if direction not in KINDS or not expected_days:
        raise ValueError('Expected direction and explicit dates')
    classified = [classify(l) for l in listings]
    confirmed_ids = {c.listing_id for c in classified if c.direction == direction and c.confirmed}
    tentative = [c.listing_id for c in classified if c.direction == direction and not c.confirmed]
    unknown = [c.listing_id for c in classified if c.direction == 'unclassified']
    by_key: dict[tuple[str, str, str], DailyMetric] = {}
    duplicates: set[tuple[str, str, str]] = set()
    for m in metrics:
        key = (m.listing_id, m.day, m.name)
        if key in by_key:
            duplicates.add(key)
        by_key[key] = m
    expected = {(lid, day, name) for lid in confirmed_ids
                for day in expected_days for name in ('views', 'contacts', 'spend_kopeks')}
    covered = {key for key in expected if key not in duplicates and key in by_key
               and by_key[key].confirmed and by_key[key].value is not None}
    complete = inventory_complete and bool(confirmed_ids) and len(covered) == len(expected) and not tentative and not unknown
    totals = {name: sum(by_key[k].value for k in covered if k[2] == name)
              for name in ('views', 'contacts', 'spend_kopeks')}
    return {
        'direction': direction,
        'confirmed_listing_ids': sorted(confirmed_ids),
        'tentative_listing_ids': sorted(tentative),
        'unclassified_listing_ids': sorted(unknown),
        'confirmed_cells': len(covered),
        'expected_cells': len(expected),
        'totals_confirmed': complete,
        'total': totals if complete else None,
        'partial_sum_not_for_ranking': totals if not complete else None,
        'full_ranking_allowed': complete,
    }
