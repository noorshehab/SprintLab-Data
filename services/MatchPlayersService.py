from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from typing import Any, Callable

import numpy as np

from services.log_setup import get_logger

log = get_logger('MatchPlayersService')

DEFAULT_DELTA_KEYS = (
    'processing_speed',
    'stress_ratio',
    'reasoning',
    'language',
    'flexibility',
    'attention',
    'frustration',
    'working_memory',
    'impulse_error_rate',
)


@dataclass(frozen=True)
class PlayerSnapshot:
    student_id: str
    diagnoses: tuple[str, ...] = ()
    deltas: dict[str, float] = field(default_factory=dict)
    priors: dict[str, float] = field(default_factory=dict)
    content_gaps: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class MatchProfile:
    player_ids: tuple[str, ...]
    diagnoses: tuple[str, ...] = ()
    deltas: dict[str, float] = field(default_factory=dict)
    priors: dict[str, float] = field(default_factory=dict)
    content_gaps: dict[str, str] = field(default_factory=dict)


class MatchPlayersService:
    def __init__(self, data_service, *, distance_fn: Callable[[np.ndarray], np.ndarray] | None = None):
        self.data_service = data_service
        self.distance_fn = distance_fn or self._euclidean_matrix
        log.info("constructed MatchPlayersService | data=%s distance=%s",
                 type(data_service).__name__, type(self.distance_fn).__name__)

    def match_players(self, player_ids: list[str], group_size: int) -> list[MatchProfile]:
        if group_size < 1:
            raise ValueError('group_size must be at least 1')
        snapshots = self.load_players(player_ids)
        if not snapshots:
            return []
        return self.group_snapshots(snapshots, group_size)

    def load_players(self, player_ids: list[str]) -> list[PlayerSnapshot]:
        snapshots = []
        for student_id in self._dedupe(player_ids):
            student = self.data_service.get_student(student_id)
            if student is None:
                log.warning("waiting player not found | student_id=%s", student_id)
                continue
            snapshots.append(PlayerSnapshot(
                student_id=student_id,
                diagnoses=tuple(self.data_service.get_diagnoses(student_id) or []),
                deltas=self._numeric_dict(self._latest_deltas(student_id)),
                priors=self._numeric_dict(self.data_service.get_priors(student_id) or {}),
                content_gaps=dict(self.data_service.get_content_gaps(student_id) or {}),
            ))
        log.info("loaded waiting players | requested=%d loaded=%d",
                 len(player_ids), len(snapshots))
        return snapshots

    def group_snapshots(self, snapshots: list[PlayerSnapshot], group_size: int) -> list[MatchProfile]:
        if not snapshots:
            return []
        keys = self._delta_keys(snapshots)
        vectors = self._vectorize(snapshots, keys)
        distances = np.asarray(self.distance_fn(vectors), dtype=float)
        remaining = list(enumerate(snapshots))
        profiles = []

        while remaining:
            seed_pos = self._central_player(remaining, distances)
            seed = remaining.pop(seed_pos)
            group = [seed]
            limit = min(group_size - 1, len(remaining))
            if limit > 0:
                nearest = sorted(
                    remaining,
                    key=lambda item: (distances[seed[0], item[0]], item[0]))
                chosen = nearest[:limit]
                chosen_ids = {item[0] for item in chosen}
                group.extend(chosen)
                remaining = [item for item in remaining if item[0] not in chosen_ids]
            profiles.append(self.aggregate_profile([item[1] for item in group]))

        return profiles

    def aggregate_profile(self, group: list[PlayerSnapshot]) -> MatchProfile:
        diagnoses = []
        seen_diagnoses = set()
        content_gaps = {}
        for snapshot in group:
            for diagnosis in snapshot.diagnoses:
                if diagnosis not in seen_diagnoses:
                    seen_diagnoses.add(diagnosis)
                    diagnoses.append(diagnosis)
            for skill_id, gap_type in snapshot.content_gaps.items():
                content_gaps.setdefault(skill_id, gap_type)

        return MatchProfile(
            player_ids=tuple(snapshot.student_id for snapshot in group),
            diagnoses=tuple(diagnoses),
            deltas=self._mean_values(snapshot.deltas for snapshot in group),
            priors=self._mean_values(snapshot.priors for snapshot in group),
            content_gaps=content_gaps,
        )

    def _latest_deltas(self, student_id: str) -> dict[str, Any]:
        history = self.data_service.get_diagnoses_history(student_id, window=1) or []
        if not history:
            return {}
        latest = history[-1]
        if not isinstance(latest, dict):
            return {}
        return latest.get('deltas') or {}

    def _delta_keys(self, snapshots: list[PlayerSnapshot]) -> tuple[str, ...]:
        observed = {key for snapshot in snapshots for key in snapshot.deltas}
        base = tuple(key for key in DEFAULT_DELTA_KEYS if key in observed)
        extras = sorted(observed - set(DEFAULT_DELTA_KEYS))
        return base + tuple(extras)

    def _vectorize(self, snapshots: list[PlayerSnapshot], keys: tuple[str, ...]) -> np.ndarray:
        if not keys:
            return np.zeros((len(snapshots), 1), dtype=float)
        raw = np.full((len(snapshots), len(keys)), np.nan, dtype=float)
        for row, snapshot in enumerate(snapshots):
            for col, key in enumerate(keys):
                if key in snapshot.deltas:
                    raw[row, col] = snapshot.deltas[key]

        means = np.nanmean(raw, axis=0)
        means = np.where(np.isfinite(means), means, 0.0)
        raw = np.where(np.isnan(raw), means, raw)
        stds = np.nanstd(raw, axis=0)
        stds = np.where(np.isfinite(stds) & (stds > 1e-12), stds, 1.0)
        scaled = (raw - means) / stds
        scaled[:, np.nanstd(raw, axis=0) <= 1e-12] = 0.0
        return scaled

    def _central_player(self, remaining: list[tuple[int, PlayerSnapshot]], distances: np.ndarray) -> int:
        if len(remaining) == 1:
            return 0
        best_pos = 0
        best_score = None
        for pos, (row, _) in enumerate(remaining):
            others = [other_row for other_pos, (other_row, _) in enumerate(remaining)
                      if other_pos != pos]
            score = float(np.mean(distances[row, others]))
            if best_score is None or score < best_score:
                best_score = score
                best_pos = pos
        return best_pos

    @staticmethod
    def _mean_values(dicts) -> dict[str, float]:
        buckets: dict[str, list[float]] = {}
        for values in dicts:
            for key, value in values.items():
                value = MatchPlayersService._finite_float(value)
                if value is not None:
                    buckets.setdefault(key, []).append(value)
        return {key: round(float(np.mean(values)), 12)
                for key, values in buckets.items() if values}

    @staticmethod
    def _numeric_dict(values: dict[str, Any]) -> dict[str, float]:
        out = {}
        for key, value in values.items():
            number = MatchPlayersService._finite_float(value)
            if number is not None:
                out[key] = number
        return out

    @staticmethod
    def _finite_float(value: Any) -> float | None:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if isfinite(number) else None

    @staticmethod
    def _dedupe(values: list[str]) -> list[str]:
        seen = set()
        out = []
        for value in values:
            if value not in seen:
                seen.add(value)
                out.append(value)
        return out

    @staticmethod
    def _euclidean_matrix(vectors: np.ndarray) -> np.ndarray:
        diff = vectors[:, None, :] - vectors[None, :, :]
        return np.sqrt(np.sum(diff * diff, axis=2))
