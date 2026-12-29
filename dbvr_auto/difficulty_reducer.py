"""Musical drum difficulty reducer (generates Hard / Medium / Easy from higher charts).

Methodology (modeled after Harmonix Rock Band / C3 CAT charting standards):
  1. True meter-aware beat grid: handles simple meters (4/4, 3/4, 5/4, etc.) AND
     compound meters (6/8, 9/8, 12/8 where the main pulse is dotted-quarter beats,
     e.g., beats 1 and 4 in 6/8).
  2. Tempo-adaptive subdivision gating: determines allowed rhythmic subdivisions
     from the local BPM so slow ballads (70 BPM) keep musical syncopation on Hard
     while fast metal/punk (150-200 BPM) thins cleanly onto the on-grid pulse.
  3. Priority-First Non-Maximum Suppression (NMS): places metrically stronger
     beats (downbeats -> main pulses -> 8ths -> triplets -> 16ths) BEFORE weaker
     subdivisions, eliminating off-grid 16th stragglers and preserving snare
     backbeats and section-start crashes.
  4. Limb-stack ergonomics: resolves Beat-1 Kick+Snare+Crash downbeats into
     Kick+Crash (preserving the big crash), removes Kick+Snare clashes on Medium
     and Easy, and maintains a steady quarter-note hand pulse on Easy.
  5. Superset consistency: chained reduction (Expert -> Hard -> Medium -> Easy)
     guarantees Easy ⊆ Medium ⊆ Hard ⊆ Expert so players never unlearn patterns
     when stepping up a difficulty.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from dbvr_auto.models import (
    DBVR_DEFAULT_VELOCITY,
    DBVR_GHOST_VELOCITY,
    DrumHit,
    DrumPiece,
    ParsedDrumChart,
    StarPowerPhrase,
    TempoEvent,
    TimeSigEvent,
)

DIFFICULTY_LEVELS = ("easy", "medium", "hard", "expert")

CRASH_PIECES = frozenset(
    {DrumPiece.LEFT_CYMBAL, DrumPiece.RIGHT_CYMBAL, DrumPiece.CHINA}
)
TOM_PIECES = frozenset({DrumPiece.HIGH_TOM, DrumPiece.MID_TOM, DrumPiece.LOW_TOM})

# Priority when choosing which hand hit survives at a non-downbeat tick
_HAND_PRIORITY: dict[DrumPiece, int] = {
    DrumPiece.SNARE: 100,
    DrumPiece.RIGHT_CYMBAL: 90,
    DrumPiece.LEFT_CYMBAL: 88,
    DrumPiece.CHINA: 86,
    DrumPiece.HIGH_TOM: 70,
    DrumPiece.MID_TOM: 68,
    DrumPiece.LOW_TOM: 66,
    DrumPiece.RIDE_BELL: 55,
    DrumPiece.OPEN_HAT: 50,
    DrumPiece.BLUE_CYMBAL_AUTO: 45,
    DrumPiece.RIDE: 44,
    DrumPiece.CLOSED_HAT: 40,
}

# On measure downbeats (Beat 1), Crashes carry section-change emphasis above Snare
_DOWNBEAT_HAND_PRIORITY: dict[DrumPiece, int] = {
    **_HAND_PRIORITY,
    DrumPiece.RIGHT_CYMBAL: 110,
    DrumPiece.LEFT_CYMBAL: 108,
    DrumPiece.CHINA: 106,
}


@dataclass(frozen=True)
class _GridInfo:
    time_sec: float
    beat_sec: float          # Duration of one main pulse beat in seconds (dotted-quarter in 6/8)
    quarter_sec: float       # Duration of one quarter note in seconds
    beat_in_measure: float   # 0.0-based pulse index within current measure
    metric_rank: int         # 4=downbeat, 3=main pulse, 2=sub-beat (8th), 1=triplet, 0=16th+
    is_backbeat: bool        # Beat 2/4 in 4/4, or beat 4 (pulse 1) in 6/8, etc.


class _Timeline:
    """Fast tempo + compound/simple time-signature lookup for a ParsedDrumChart."""

    def __init__(
        self,
        ppq: int,
        tempos: list[TempoEvent],
        time_sigs: list[TimeSigEvent],
    ) -> None:
        self.ppq = max(1, ppq)

        # Cumulative tempo segments: (start_tick, start_sec, us_per_quarter)
        sorted_tempos = sorted(tempos, key=lambda t: t.tick) if tempos else [TempoEvent(0, 500_000)]
        if sorted_tempos[0].tick > 0:
            sorted_tempos.insert(0, TempoEvent(0, 500_000))
        self._tempo_segs: list[tuple[int, float, int]] = []
        cur_sec = 0.0
        prev_tick = 0
        prev_us = sorted_tempos[0].us_per_beat
        for t in sorted_tempos:
            if t.tick > prev_tick:
                cur_sec += ((t.tick - prev_tick) / self.ppq) * (prev_us / 1_000_000.0)
            if self._tempo_segs and self._tempo_segs[-1][0] == t.tick:
                self._tempo_segs[-1] = (t.tick, cur_sec, t.us_per_beat)
            else:
                self._tempo_segs.append((t.tick, cur_sec, t.us_per_beat))
            prev_tick = t.tick
            prev_us = t.us_per_beat

        # Time-signature segments: (start_tick, measure_ticks, pulse_ticks, is_compound, pulses_per_bar)
        sorted_ts = (
            sorted(time_sigs, key=lambda ts: ts.tick)
            if time_sigs
            else [TimeSigEvent(0, 4, 4)]
        )
        if sorted_ts[0].tick > 0:
            sorted_ts.insert(0, TimeSigEvent(0, 4, 4))
        self._ts_segs: list[tuple[int, float, float, bool, int]] = []
        for ts in sorted_ts:
            num = max(1, ts.numerator)
            denom = ts.denominator if ts.denominator > 0 else 4
            unit_ticks = self.ppq * (4.0 / denom)
            measure_ticks = max(1.0, unit_ticks * num)
            # Compound meters: 6/8, 9/8, 12/8 -> main pulse is 3 eighth-notes (1.5 quarter notes)
            is_compound = denom == 8 and num >= 6 and (num % 3 == 0)
            if is_compound:
                pulse_ticks = unit_ticks * 3.0
                pulses_per_bar = num // 3
            else:
                pulse_ticks = unit_ticks
                pulses_per_bar = num
            seg = (ts.tick, measure_ticks, pulse_ticks, is_compound, pulses_per_bar)
            if self._ts_segs and self._ts_segs[-1][0] == ts.tick:
                self._ts_segs[-1] = seg
            else:
                self._ts_segs.append(seg)

    def _tempo_at(self, tick: int) -> tuple[float, float]:
        """Return (time_sec, quarter_sec) at `tick`."""
        lo, hi = 0, len(self._tempo_segs) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self._tempo_segs[mid][0] <= tick:
                lo = mid
            else:
                hi = mid - 1
        s_tick, s_sec, us = self._tempo_segs[lo]
        quarter_sec = us / 1_000_000.0
        return s_sec + ((tick - s_tick) / self.ppq) * quarter_sec, quarter_sec

    def grid_info(self, tick: int) -> _GridInfo:
        time_sec, quarter_sec = self._tempo_at(tick)

        lo, hi = 0, len(self._ts_segs) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self._ts_segs[mid][0] <= tick:
                lo = mid
            else:
                hi = mid - 1
        s_tick, measure_ticks, pulse_ticks, is_compound, pulses_per_bar = self._ts_segs[lo]

        rel = max(0.0, float(tick - s_tick))
        in_measure = rel % measure_ticks
        pulse_pos = in_measure / pulse_ticks
        beat_sec = quarter_sec * (pulse_ticks / self.ppq)

        tol = 0.06
        frac = pulse_pos % 1.0
        near_pulse = min(frac, 1.0 - frac) <= tol
        near_downbeat = (
            in_measure <= pulse_ticks * tol
            or (measure_ticks - in_measure) <= pulse_ticks * tol
        )

        if near_downbeat:
            rank = 4
        elif near_pulse:
            rank = 3
        elif is_compound:
            # In 6/8, 9/8, 12/8, the natural sub-beat is 1/3 and 2/3 of the dotted-quarter pulse (8th notes)
            if abs(frac - (1.0 / 3.0)) <= tol or abs(frac - (2.0 / 3.0)) <= tol:
                rank = 2
            else:
                rank = 0
        else:
            if abs(frac - 0.5) <= tol:
                rank = 2  # Eighth note
            elif abs(frac - (1.0 / 3.0)) <= tol or abs(frac - (2.0 / 3.0)) <= tol:
                rank = 1  # Triplet
            else:
                rank = 0  # Sixteenth / 32nd / syncopated

        # Determine backbeat (pulse 1 & 3 in 4/4 or 12/8; pulse 1 in 6/8 or 2/4; pulse 1 in 3/4)
        nearest_pulse = int(round(pulse_pos)) % max(1, pulses_per_bar)
        is_backbeat = rank == 3 and (
            nearest_pulse in (1, 3) if pulses_per_bar >= 4 else nearest_pulse == 1
        )

        return _GridInfo(
            time_sec=time_sec,
            beat_sec=beat_sec,
            quarter_sec=quarter_sec,
            beat_in_measure=pulse_pos,
            metric_rank=rank,
            is_backbeat=is_backbeat,
        )


def _group_by_tick(hits: list[DrumHit]) -> list[tuple[int, list[DrumHit]]]:
    grouped: dict[int, list[DrumHit]] = defaultdict(list)
    for h in hits:
        grouped[h.tick].append(h)
    return sorted(grouped.items(), key=lambda kv: kv[0])


def _normalize_velocity(hit: DrumHit) -> DrumHit:
    vel = DBVR_DEFAULT_VELOCITY if hit.velocity <= DBVR_GHOST_VELOCITY else hit.velocity
    return DrumHit(tick=hit.tick, piece=hit.piece, velocity=vel, length=hit.length)


def _hand_priority(piece: DrumPiece, is_downbeat: bool) -> int:
    table = _DOWNBEAT_HAND_PRIORITY if is_downbeat else _HAND_PRIORITY
    return table.get(piece, 30)


def _score_hand_group(hands: list[DrumHit], info: _GridInfo) -> tuple[int, int, int]:
    """Hierarchical score tuple: (metric_tier, musical_role_priority, -tick_tiebreak).

    Because metric_tier is checked FIRST, stronger on-grid beats ALWAYS claim their
    time slot before weaker off-grid subdivisions during Priority-First NMS.
    """
    is_db = info.metric_rank == 4
    role = max(_hand_priority(h.piece, is_db) for h in hands)
    if any(h.piece == DrumPiece.SNARE for h in hands) and info.is_backbeat:
        role += 40
    if any(h.piece in CRASH_PIECES for h in hands) and info.metric_rank >= 3:
        role += 35
    return (info.metric_rank, role, 0)


def _nms_select_events(
    candidates: list[tuple[int, float, tuple[int, int, int], float, object]],
) -> dict[int, object]:
    """Priority-First Non-Maximum Suppression over timed drum candidates.

    Each candidate is `(tick, time_sec, priority_tuple, min_gap_sec, payload)`.
    Higher `priority_tuple` candidates are accepted first (ties broken by earlier tick).
    A candidate is accepted iff its distance to every already-accepted neighbor is
    >= max(candidate.min_gap_sec, neighbor.min_gap_sec).

    Guarantees on-grid downbeats/pulses/8ths are NEVER displaced by off-grid 16ths!
    """
    import bisect

    ordered = sorted(candidates, key=lambda c: (-c[2][0], -c[2][1], c[0]))
    accepted_times: list[float] = []
    accepted_gaps: list[float] = []
    accepted_map: dict[int, object] = {}

    for tick, t_sec, _, gap, payload in ordered:
        idx = bisect.bisect_left(accepted_times, t_sec)
        conflict = False
        if idx > 0:
            req = max(gap, accepted_gaps[idx - 1])
            if (t_sec - accepted_times[idx - 1]) < req - 1e-6:
                conflict = True
        if not conflict and idx < len(accepted_times):
            req = max(gap, accepted_gaps[idx])
            if (accepted_times[idx] - t_sec) < req - 1e-6:
                conflict = True
        if not conflict:
            accepted_times.insert(idx, t_sec)
            accepted_gaps.insert(idx, gap)
            accepted_map[tick] = payload

    return accepted_map


def reduce_to_hard(hits: list[DrumHit], tl: _Timeline) -> list[DrumHit]:
    """Generate Hard drum chart from Expert (~70-88% density).

    - Drops ghost notes.
    - Tempo-adaptive grid: keeps 8th-note grooves up to ~220 BPM; keeps 16ths ONLY
      on slow songs (<=95 BPM) or widely spaced syncopated accents (>=200 ms away
      from stronger beats), eliminating frantic 16th/32nd fills & blast beats.
    - Thins fast double-bass kick bursts (<215 ms) via Priority-First NMS so
      stronger downbeats/8ths always survive cleanly.
    """
    grouped = _group_by_tick(hits)

    hand_cands: list[tuple[int, float, tuple[int, int, int], float, object]] = []
    kick_cands: list[tuple[int, float, tuple[int, int, int], float, object]] = []

    for tick, tick_hits in grouped:
        info = tl.grid_info(tick)
        non_ghost = [h for h in tick_hits if h.velocity > DBVR_GHOST_VELOCITY]
        if not non_ghost:
            continue

        kicks = [h for h in non_ghost if h.piece == DrumPiece.KICK]
        hands = [_normalize_velocity(h) for h in non_ghost if h.piece != DrumPiece.KICK]

        eighth_sec = info.quarter_sec * 0.5
        sixteenth_sec = info.quarter_sec * 0.25

        if kicks:
            # Allow 16th-note kicks only when widely spaced (slow funk/rock >= 230ms gap)
            # and keep 8th/quarter kicks with >= 215ms NMS spacing.
            if info.metric_rank >= 1:
                min_gap = 0.215
            elif sixteenth_sec >= 0.165:
                # Slow song (<= ~91 BPM): keep syncopated 16th kicks if >= 220ms from neighbor
                min_gap = 0.22
            else:
                # Fast/medium song: only keep isolated 16th kick accents if >= 280ms clear
                min_gap = 0.28
            k_prio = (info.metric_rank, 100 if info.metric_rank == 4 else 50, 0)
            kick_cands.append((tick, info.time_sec, k_prio, min_gap, _normalize_velocity(kicks[0])))

        if hands:
            has_crash = any(h.piece in CRASH_PIECES for h in hands)
            # Tempo-adaptive hand grid:
            # - quarters & 8ths always eligible (NMS enforces >= 135ms, i.e., up to 222 BPM 8ths!)
            # - triplets eligible when triplet gap >= 145ms
            # - 16ths eligible ONLY on slow songs (sixteenth_sec >= 0.160s, <= ~94 BPM) or crash accents
            allow_hand = False
            if info.metric_rank >= 2:
                allow_hand = True
            elif info.metric_rank == 1 and (info.quarter_sec / 3.0) >= 0.145:
                allow_hand = True
            elif info.metric_rank == 0 and (sixteenth_sec >= 0.160 or has_crash):
                allow_hand = True

            if allow_hand:
                # Allow 8th-note hi-hats on fast punk up to 222 BPM (135ms), while preventing
                # frantic 16th rolls (<160ms on rank 0)
                min_gap = 0.135 if info.metric_rank >= 2 else 0.165
                if info.metric_rank == 2 and eighth_sec < 0.135:
                    min_gap = 0.15
                hand_cands.append(
                    (tick, info.time_sec, _score_hand_group(hands, info), min_gap, hands)
                )

    kept_kicks = _nms_select_events(kick_cands)
    kept_hands = _nms_select_events(hand_cands)

    out: list[DrumHit] = []
    for tick in sorted(set(kept_kicks) | set(kept_hands)):
        if tick in kept_kicks:
            out.append(kept_kicks[tick])  # type: ignore[arg-type]
        if tick in kept_hands:
            out.extend(kept_hands[tick])  # type: ignore[arg-type]
    return out


def reduce_to_medium(hits: list[DrumHit], tl: _Timeline) -> list[DrumHit]:
    """Generate Medium drum chart (~45-68% of Expert density).

    - Crisp 8th-note groove up to ~150 BPM, stepping cleanly to quarter-note groove
      on fast punk/metal (>155 BPM) with no off-grid 16th stragglers.
    - Single kicks (no rapid double kicks, >= 340ms spacing).
    - Clean limb-stacking: Beat-1 Crash+Snare+Kick -> Kick+Crash; avoids 3-limb
      stacks and non-downbeat Kick+Snare collisions.
    """
    grouped = _group_by_tick(hits)

    hand_cands: list[tuple[int, float, tuple[int, int, int], float, object]] = []
    kick_cands: list[tuple[int, float, tuple[int, int, int], float, object]] = []

    for tick, tick_hits in grouped:
        info = tl.grid_info(tick)
        non_ghost = [h for h in tick_hits if h.velocity > DBVR_GHOST_VELOCITY]
        if not non_ghost:
            continue

        kicks = [h for h in non_ghost if h.piece == DrumPiece.KICK]
        hands = [_normalize_velocity(h) for h in non_ghost if h.piece != DrumPiece.KICK]

        if kicks and info.metric_rank >= 2:
            # Keep quarter & widely-spaced 8th kicks (never rapid double kicks)
            min_gap = max(0.34, info.beat_sec * 0.65)
            k_prio = (info.metric_rank, 100 if info.metric_rank == 4 else 50, 0)
            kick_cands.append((tick, info.time_sec, k_prio, min_gap, _normalize_velocity(kicks[0])))

        if hands:
            has_crash = any(h.piece in CRASH_PIECES for h in hands)
            # Medium allows quarters (rank>=3), 8ths (rank==2) up to ~150 BPM (eighth>=0.195s),
            # and slow triplets (>=0.22s); drops 16th-note clutter unless isolated crash accent.
            allow_hand = False
            if info.metric_rank >= 3:
                allow_hand = True
            elif info.metric_rank == 2 and (info.quarter_sec * 0.5) >= 0.195:
                allow_hand = True
            elif info.metric_rank == 1 and (info.quarter_sec / 3.0) >= 0.22:
                allow_hand = True
            elif info.metric_rank == 0 and has_crash:
                allow_hand = True

            if allow_hand:
                # Cap min_gap below 0.92 * beat_sec so quarter-note pulses stay intact even at 200+ BPM
                min_gap = min(0.195, info.beat_sec * 0.92)
                hand_cands.append(
                    (tick, info.time_sec, _score_hand_group(hands, info), min_gap, hands)
                )

    kept_kicks = _nms_select_events(kick_cands)
    kept_hands = _nms_select_events(hand_cands)

    out: list[DrumHit] = []
    for tick in sorted(set(kept_kicks) | set(kept_hands)):
        info = tl.grid_info(tick)
        kick: DrumHit | None = kept_kicks.get(tick)  # type: ignore[assignment]
        hands: list[DrumHit] = list(kept_hands.get(tick, []))  # type: ignore[arg-type]

        is_db = info.metric_rank == 4
        has_crash = any(h.piece in CRASH_PIECES for h in hands)
        has_snare = any(h.piece == DrumPiece.SNARE for h in hands)

        # Resolve Beat-1 Kick + Snare + Crash -> Kick + Crash (preserves the big crash downbeat!)
        if is_db and kick is not None and has_crash:
            crashes = [h for h in hands if h.piece in CRASH_PIECES]
            hands = [crashes[0]]
        else:
            # Avoid 3-limb stacks (Kick + 2 hands) -> keep Kick + highest-priority hand
            if kick is not None and len(hands) > 1:
                hands.sort(key=lambda h: _hand_priority(h.piece, is_db), reverse=True)
                hands = [hands[0]]
                has_snare = any(h.piece == DrumPiece.SNARE for h in hands)

            # Avoid simultaneous Kick + Snare on Medium -> keep Snare backbeat
            if kick is not None and has_snare:
                kick = None

        if kick is not None:
            out.append(kick)
        out.extend(hands)
    return out


def reduce_to_easy(hits: list[DrumHit], tl: _Timeline) -> list[DrumHit]:
    """Generate Easy drum chart (~28-44% of Expert density, beginner-friendly).

    - Steady main-pulse hand groove (quarter notes in 4/4, dotted-quarters 1 & 4
      in 6/8) using Priority-First NMS so beats 1-2-3-4 stay intact even up to 210 BPM.
    - At most 1 hand hit per tick (Beat-1 Crash prioritized over Snare; backbeat
      Snare prioritized over Hi-Hat/Ride).
    - Relaxed downbeat Kicks (Beat 1) that pair cleanly with Beat-1 Crash/Hat/Tom,
      never colliding with Snare or non-downbeat hand hits.
    """
    grouped = _group_by_tick(hits)

    hand_cands: list[tuple[int, float, tuple[int, int, int], float, object]] = []
    kick_cands: list[tuple[int, float, tuple[int, int, int], float, object]] = []

    for tick, tick_hits in grouped:
        info = tl.grid_info(tick)
        non_ghost = [h for h in tick_hits if h.velocity > DBVR_GHOST_VELOCITY]
        if not non_ghost:
            continue

        kicks = [h for h in non_ghost if h.piece == DrumPiece.KICK]
        hands = [_normalize_velocity(h) for h in non_ghost if h.piece != DrumPiece.KICK]

        if kicks and info.metric_rank >= 3:
            # Relaxed Beat-1 kicks (~1 per bar at rock/metal tempos, 2 per bar on slow ballads)
            min_gap = max(0.75, info.beat_sec * 1.45)
            k_prio = (info.metric_rank, 100 if info.metric_rank == 4 else 40, 0)
            kick_cands.append((tick, info.time_sec, k_prio, min_gap, _normalize_velocity(kicks[0])))

        if hands:
            is_db = info.metric_rank == 4
            has_primary = any(h.piece == DrumPiece.SNARE or h.piece in CRASH_PIECES for h in hands)
            # Main pulses (rank >= 3) always eligible; off-beat 8ths only on very slow ballads
            # (eighth >= 0.40s, i.e., <= 75 BPM) with a primary snare/crash.
            if info.metric_rank >= 3 or (
                info.metric_rank == 2 and has_primary and (info.quarter_sec * 0.5) >= 0.40
            ):
                hands_sorted = sorted(
                    hands, key=lambda h: _hand_priority(h.piece, is_db), reverse=True
                )
                lead = [hands_sorted[0]]
                # Keep full quarter-note pulse cleanly up to ~214 BPM (280ms);
                # above 214 BPM, NMS automatically drops to half-note pulse keeping downbeats & backbeats!
                min_gap = 0.28
                hand_cands.append(
                    (tick, info.time_sec, _score_hand_group(lead, info), min_gap, lead)
                )

    kept_kicks = _nms_select_events(kick_cands)
    kept_hands = _nms_select_events(hand_cands)

    out: list[DrumHit] = []
    for tick in sorted(set(kept_kicks) | set(kept_hands)):
        info = tl.grid_info(tick)
        kick: DrumHit | None = kept_kicks.get(tick)  # type: ignore[assignment]
        hands: list[DrumHit] = list(kept_hands.get(tick, []))  # type: ignore[arg-type]

        if kick is not None and hands:
            lead = hands[0]
            if lead.piece == DrumPiece.SNARE:
                # Never Kick + Snare on Easy -> preserve the Snare
                kick = None
            elif info.metric_rank < 4:
                # Only pair Kick + Hand on Beat-1 downbeats (Crash, Hat, Ride, or Tom groove);
                # keep non-downbeat beats hands-only so beginners don't fight mid-bar coordination.
                kick = None

        if kick is not None:
            out.append(kick)
        out.extend(hands)
    return out


def fill_missing_difficulties(
    chart: ParsedDrumChart,
) -> tuple[ParsedDrumChart, list[str], list[str]]:
    """Auto-generate missing lower difficulties (Hard/Medium/Easy) on a copy of `chart`.

    Never overwrites existing native difficulties. Only reduces downward from the
    nearest higher available difficulty, maintaining Easy ⊆ Medium ⊆ Hard ⊆ Expert.

    Returns:
      (updated_chart, native_difficulties, generated_difficulties)
    """
    native = [d for d in DIFFICULTY_LEVELS if d in chart.difficulties and chart.difficulties[d]]
    if not native:
        return chart, [], []

    if len(native) == 4:
        return chart, native, []

    tl = _Timeline(chart.ticks_per_beat, chart.tempos, chart.time_sigs)
    new_diffs: dict[str, list[DrumHit]] = {d: list(chart.difficulties[d]) for d in native}
    new_sp: dict[str, list[StarPowerPhrase]] = {
        d: list(chart.star_power.get(d, [])) for d in native
    }
    generated: list[str] = []

    highest_idx = max(DIFFICULTY_LEVELS.index(d) for d in native)
    fallback_sp = new_sp.get(DIFFICULTY_LEVELS[highest_idx], [])

    reducers = {
        "hard": reduce_to_hard,
        "medium": reduce_to_medium,
        "easy": reduce_to_easy,
    }

    for target in ("hard", "medium", "easy"):
        target_idx = DIFFICULTY_LEVELS.index(target)
        if target in new_diffs or target_idx > highest_idx:
            continue

        source_name = next(
            DIFFICULTY_LEVELS[i]
            for i in range(target_idx + 1, 4)
            if DIFFICULTY_LEVELS[i] in new_diffs
        )
        source_hits = new_diffs[source_name]
        reduced = reducers[target](source_hits, tl)

        if not reduced:
            reduced = list(source_hits)

        new_diffs[target] = reduced
        new_sp[target] = list(new_sp.get(source_name, fallback_sp))
        generated.append(target)

    ordered_diffs = {d: new_diffs[d] for d in DIFFICULTY_LEVELS if d in new_diffs}
    ordered_sp = {d: new_sp.get(d, []) for d in DIFFICULTY_LEVELS if d in new_diffs}
    generated_ordered = [d for d in DIFFICULTY_LEVELS if d in generated]

    updated = ParsedDrumChart(
        ticks_per_beat=chart.ticks_per_beat,
        offset_seconds=chart.offset_seconds,
        tempos=list(chart.tempos),
        time_sigs=list(chart.time_sigs),
        difficulties=ordered_diffs,
        star_power=ordered_sp,
        source_format=chart.source_format,
        chart_meta=dict(chart.chart_meta),
    )
    return updated, native, generated_ordered
