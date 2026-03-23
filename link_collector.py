"""
Сигнал «конкуренты и доноры»: загрузка базы доноров и (MOCK) оценка анкорных ссылок.

LIVE-режим: Ahrefs/Semrush API или парсинг — см. комментарий в RealLinkCollector.analyze_brand.
"""

from __future__ import annotations

import csv
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Union

PathLike = Union[str, Path]

DONORS_CSV_DEFAULT = "PRICE LIST.csv"


def default_donors_path() -> Path:
    return Path(__file__).resolve().parent / DONORS_CSV_DEFAULT


@dataclass
class DonorSite:
    domain: str
    dr: float
    organic_traffic: int
    backlinks_all: int
    price_usd: float


@dataclass
class AnchorHit:
    donor_domain: str
    donor_dr: float
    anchor_text: str
    target_url: str
    page_url: str


@dataclass
class BrandLinkProfile:
    brand: str
    total_anchors: int
    unique_donors: int
    weighted_donor_score: float
    top_donors: list[str]
    anchor_variants: list[str]
    hits: list[AnchorHit] = field(default_factory=list)


def load_donors(csv_path: PathLike) -> list[DonorSite]:
    path = Path(csv_path)
    donors: list[DonorSite] = []
    with path.open(encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            domain = (row.get("Target") or "").strip().rstrip("/")
            if not domain:
                continue
            try:
                dr = float(row.get("DR") or 0)
                traffic = int(float(row.get("Organic / Traffic") or 0))
                backlinks = int(float(row.get("Backlinks / All") or 0))
                price = float(row.get("Price $") or 80)
                donors.append(DonorSite(domain, dr, traffic, backlinks, price))
            except (ValueError, TypeError):
                continue
    return donors


def _simulate_anchor_hits(
    brand: str,
    donors: list[DonorSite],
    seed_hits: int,
    rng: random.Random,
) -> list[AnchorHit]:
    hits: list[AnchorHit] = []
    brand_lower = brand.lower()
    anchor_templates = [
        brand,
        f"{brand} casino",
        f"{brand} review",
        f"{brand} bonus",
        f"{brand.lower()} официальный сайт",
        f"играть в {brand.lower()}",
        f"{brand} promo",
        f"site:{brand_lower}.com",
    ]
    selected: list[DonorSite] = []
    for donor in donors:
        prob = min(0.05 + donor.dr / 200, 0.6) * (seed_hits / 50)
        if rng.random() < prob:
            selected.append(donor)
        if len(selected) >= seed_hits:
            break
    for donor in selected:
        anchor = rng.choice(anchor_templates)
        hits.append(
            AnchorHit(
                donor_domain=donor.domain,
                donor_dr=donor.dr,
                anchor_text=anchor,
                target_url=f"https://{brand_lower}.com",
                page_url=f"https://{donor.domain}/review/{brand_lower}",
            )
        )
    return hits


class RealLinkCollector:
    """
    MOCK: симулирует нахождение анкоров по базе доноров.
    LIVE: для каждого donor.domain — запрос к API бэклинков с фильтром по anchor ~ brand.
    """

    def __init__(self, donors_csv: PathLike, *, verbose: bool = False):
        self.donors_csv = Path(donors_csv)
        self.donors = load_donors(self.donors_csv)
        self._high_dr = [d for d in self.donors if d.dr >= 30]
        self._mid_dr = [d for d in self.donors if 10 <= d.dr < 30]
        if verbose:
            print(
                f"[links] доноров: {len(self.donors)} "
                f"(DR≥30: {len(self._high_dr)}, DR10–29: {len(self._mid_dr)})"
            )

    def analyze_brand(self, brand: str) -> BrandLinkProfile:
        rng = random.Random(hash(brand) % 2**32)
        brand_popularity = {
            "Betano": 45,
            "bet365": 85,
            "Sportingbet": 28,
            "KTO": 8,
            "LvBet": 15,
            "Fortuna": 38,
            "STS": 55,
            "Dream11": 72,
            "10Cric": 20,
            "Parimatch": 14,
        }
        seed = brand_popularity.get(brand, rng.randint(5, 30))
        hits = _simulate_anchor_hits(brand, self.donors, seed_hits=seed, rng=rng)
        if not hits:
            return BrandLinkProfile(brand, 0, 0, 0.0, [], [], [])

        unique_domains = list({h.donor_domain for h in hits})
        anchor_variants = list({h.anchor_text for h in hits})
        donor_dr_map = {d.domain: d.dr for d in self.donors}
        weighted_score = sum(donor_dr_map.get(d, 0) for d in unique_domains)
        top_donors = sorted(
            unique_domains, key=lambda d: donor_dr_map.get(d, 0), reverse=True
        )[:5]

        return BrandLinkProfile(
            brand=brand,
            total_anchors=len(hits),
            unique_donors=len(unique_domains),
            weighted_donor_score=round(weighted_score, 1),
            top_donors=top_donors,
            anchor_variants=anchor_variants[:5],
            hits=hits,
        )

    def get_donor_stats(self) -> dict:
        total = len(self.donors)
        if not total:
            return {
                "total_donors": 0,
                "dr50_plus": 0,
                "dr30_plus": 0,
                "avg_price_usd": 0.0,
                "top_traffic_donors": [],
            }
        dr50_plus = sum(1 for d in self.donors if d.dr >= 50)
        dr30_plus = sum(1 for d in self.donors if d.dr >= 30)
        avg_price = sum(d.price_usd for d in self.donors) / total
        top_by_traffic = sorted(
            self.donors, key=lambda d: d.organic_traffic, reverse=True
        )[:3]
        return {
            "total_donors": total,
            "dr50_plus": dr50_plus,
            "dr30_plus": dr30_plus,
            "avg_price_usd": round(avg_price, 2),
            "top_traffic_donors": [d.domain for d in top_by_traffic],
        }


if __name__ == "__main__":
    collector = RealLinkCollector(default_donors_path(), verbose=True)
    print(collector.get_donor_stats())
    for b in ["bet365", "KTO"]:
        p = collector.analyze_brand(b)
        print(b, p.total_anchors, p.unique_donors, p.weighted_donor_score)
