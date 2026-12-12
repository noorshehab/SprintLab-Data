"""Regenerate tests/fixtures/profiles/*.json (seeded, so the files are stable).

    python -m scripts.simulate.build_profiles

Profiles follow the Treatments Layout spec: a description plus
{profile_id, archetype, latent_masteries, diagnoses, non_diagnosed_targets,
behavioral_noise, content_gaps}, and an "effects" block with the numeric
rules scripts/simulate/student.py applies. EFFECTS below holds the
calibrated constants (see docs/test_profiles.md for how they were tuned).
"""
from __future__ import annotations

import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'tests' / 'fixtures' / 'profiles'
QUESTION_SET = ROOT / 'tests' / 'fixtures' / 'questions' / 'test_set.json'

#--- population per skill cluster: (mean, std) -------------------------------
#G7 clusters come from the Egypt G7 pack; the tagged set has no population
#figures, so its clusters and their prerequisite parents get plausible values
SKILLS = {
    'u1.l1.o1.sc_density': (0.68, 0.14),
    'u1.l2.o1.sc_atomic_num': (0.65, 0.15),
    'u1.l2.o1.sc_config': (0.60, 0.16),
    'u2.l1.o1.sc_pe_ke': (0.62, 0.15),
    'u2.l2.o1.sc_conservation': (0.58, 0.16),
    'u2.l3.o1.sc_heat_transfer': (0.72, 0.12),
    'u3.l1.o1.sc_taxonomy': (0.70, 0.13),
    'u3.l2.o1.sc_adaptation': (0.66, 0.14),
    'SKILL_YEAST_FERMENTATION_GAS_TEST': (0.60, 0.15),
    'SKILL_PETROLEUM_FRACTIONS': (0.62, 0.15),
    'SKILL_PHOTOSYNTHESIS_LIMITING_REQUIREMENTS': (0.62, 0.15),
    'SKILL_BILE_AND_PH_NEUTRALISATION': (0.70, 0.13),
    'SKILL_ELECTRODE_REDOX_REACTIONS': (0.58, 0.16),
    'SKILL_HUMAN_ANAEROBIC_RESPIRATION': (0.66, 0.14),
    'SKILL_BACTERIAL_ANAEROBIC_RESPIRATION': (0.64, 0.14),
    'SKILL_CARBON_DIOXIDE_LIMEWATER_TEST': (0.72, 0.12),
    'SKILL_BOILING_POINT_INTERMOLECULAR_FORCES': (0.66, 0.14),
    'SKILL_EXPERIMENTAL_CONTROLS': (0.70, 0.13),
    'SKILL_ACIDS_ALKALIS_NEUTRALISATION': (0.70, 0.13),
    'SKILL_REDOX_ELECTRON_TRANSFER': (0.62, 0.15),
    'SKILL_AEROBIC_VS_ANAEROBIC_WORD_EQUATIONS': (0.70, 0.13),
    'SKILL_NUTRITION_ASSIMILATION_DEFINITIONS': (0.68, 0.14),
}

#--- calibrated effect constants ----------------------------------------------
EFFECTS = {
    'language': {'extra_error': 0.30, 'on': 'language_challenging tag'},
    'working_memory': {'extra_error_cli3': 0.35, 'extra_error_cli4plus': 0.50},
    'processing_speed': {'extra_error': 0.40, 'min_pace': 0.09, 'time_multiplier': 1.4},
    'attention': {'extra_error_at_end': 0.45},
    'flexibility': {'extra_error_unit_switch': 0.25, 'extra_error_lesson_switch': 0.10},
    'impulsiveness': {'rush_probability': 0.30, 'time_multiplier': 0.40},
    'stress': {'post_error_drop': 0.50, 'decay': 0.10},
    'reasoning': {'extra_error': 0.30, 'min_bloom': 3},
    'gap_concept': {'extra_error': 0.25},
}

NOISE = {'weak': {'guess': 0.25, 'slip': 0.08},
         'average': {'guess': 0.25, 'slip': 0.05},
         'excellent': {'guess': 0.25, 'slip': 0.03}}

#engine diagnosis ids and the doc's trigger targets
TARGETS = {
    'language': {'target_delta': -0.28, 'rule': 'ci', 'mean': -0.1668, 'std': 0.0673},
    'working_memory': {'target_delta': -0.32, 'rule': 'ci', 'mean': -0.2232, 'std': 0.0479},
    'processing_speed': {'target_delta': -0.24, 'rule': 'ci', 'mean': -0.1226, 'std': 0.0782},
    'flexibility': {'target_delta': -0.15, 'rule': 'ci', 'mean': -0.0705, 'std': 0.0322},
    # lower attention span is worse (engine direction); the doc's ">= +3.40"
    # is the opposite direction and is not used
    'attention_span': {'target_delta': 2.0, 'rule': 'ci', 'mean': 2.679, 'std': 0.546},
    'reasoning': {'target_delta': -0.30, 'rule': 'ci', 'mean': -0.1933, 'std': 0.0705},
    'stress': {'target_value': 2.5, 'rule': 'threshold', 'threshold': 2.0},
    'impulsiveness': {'target_value': 0.50, 'rule': 'threshold', 'threshold': 0.33},
}
EFFECT_FOR = {'language': 'language', 'working_memory': 'working_memory',
              'processing_speed': 'processing_speed', 'flexibility': 'flexibility',
              'attention_span': 'attention', 'impulsiveness': 'impulsiveness',
              'stress': 'stress', 'reasoning': 'reasoning'}
#true-negative targets: CI metrics on the healthy side of the mean (the
#engine flags anything below mean + ~0.002, see docs/test_profiles.md),
#threshold metrics at least 25% below the threshold
NON_DIAGNOSED = {
    'language': -0.13, 'working_memory': -0.20, 'processing_speed': -0.08,
    'flexibility': -0.05, 'attention_span': 3.0, 'reasoning': -0.15,
    'stress': 1.2, 'impulsiveness': 0.20,
}

HIGHER_ORDER = 'Bloom Understand or above'

#mastery shift in population std units
BASE_SHIFT = {'weak': -2.0, 'average': 0.0, 'excellent': 1.6}
#single/combined profiles sit a little above the mean so their own penalty
#does not push the overall error rate past the engine's attention cutoff
#(attention_span is effectively the overall error rate; see the doc)
DIAGNOSED_BASE_SHIFT = 1.0


def parents() -> dict[str, list[str]]:
    """child cluster -> prerequisite parents, from the question set."""
    qs = json.loads(QUESTION_SET.read_text(encoding='utf8'))
    out: dict[str, set] = {}
    for parent, children in qs['prerequisites'].items():
        for child in children:
            if child != parent:
                out.setdefault(child, set()).add(parent)
    return {k: sorted(v) for k, v in out.items()}


PARENTS = parents()
QUESTION_SKILLS = sorted({q['skill_cluster_id'] for q in json.loads(
    QUESTION_SET.read_text(encoding='utf8'))['Questions']})


def masteries(level: str, rng: random.Random, shift: float | None = None) -> tuple[dict, dict]:
    if shift is None:
        shift = BASE_SHIFT[level]
    m = {}
    order = sorted(SKILLS, key=lambda s: s in PARENTS)  # parents first
    for skill in order:
        mean, std = SKILLS[skill]
        value = mean + shift * std + rng.gauss(0, 0.3 * std)
        for parent in PARENTS.get(skill, []):
            if m.get(parent, 1) < 0.45:  # children of weak prerequisites stay low
                value = min(value, m[parent] + 0.08)
        m[skill] = round(min(0.95, max(0.08, value)), 2)
    absent = sorted(s for s, v in m.items() if v <= 0.25)
    weak_prior = sorted(s for s in m if any(m.get(p, 1) < 0.45 for p in PARENTS.get(s, [])))
    concept = {'weak': 3, 'average': 2, 'excellent': 0}[level]
    gap_concept = sorted(rng.sample([s for s in QUESTION_SKILLS if s not in absent], concept))
    return m, {'knowledge_absence': absent, 'weak_prior_knowledge': weak_prior,
               'gap_concept': gap_concept}


def profile(pid, archetype, description, base, diagnoses, rng, *, latent=None,
            gaps=None, noise=None, effects_extra=None, expected_extra=None,
            xfail=None, source='treatments_layout', shift=None):
    if shift is None and diagnoses:
        shift = DIAGNOSED_BASE_SHIFT
    m, g = masteries(base, rng, shift)
    if diagnoses:
        #single/combined profiles carry no concept gaps unless asked: the
        #engine reads concept-gap errors as a reasoning deficit
        g = dict(g, gap_concept=[])
    if latent:
        m.update(latent)
    if gaps is not None:
        g = gaps
    effects = {}
    if g.get('gap_concept'):
        effects['gap_concept'] = dict(EFFECTS['gap_concept'])
    for d in diagnoses:
        effects[EFFECT_FOR[d]] = dict(EFFECTS[EFFECT_FOR[d]])
    for key, value in (effects_extra or {}).items():
        effects.setdefault(key, {}).update(value)
    diag_rows = []
    for d in diagnoses:
        row = {'type': d, 'severity': 'moderate', **TARGETS[d]}
        diag_rows.append(row)
    expected = {'diagnoses': sorted(diagnoses), 'engine_also_flags': {},
                'xfail': xfail}
    for key, value in (expected_extra or {}).items():
        expected[key] = value
    return {
        'profile_id': pid,
        'archetype': archetype,
        'description': description,
        'source': source,
        'base': base,
        'latent_masteries': dict(sorted(m.items())),
        'diagnoses': diag_rows,
        'non_diagnosed_targets': {k: v for k, v in NON_DIAGNOSED.items() if k not in diagnoses},
        'behavioral_noise': noise or NOISE[base],
        'content_gaps': g,
        'effects': effects,
        'expected': expected,
    }


def build() -> list[dict]:
    rng = random.Random(20261212)
    out = []
    add = out.append
    add(profile('base_weak', 'No diagnosis - Weak',
                'Low mastery everywhere (masteries ~1.6 std below the population mean), '
                'many prior-knowledge and absence gaps, no behavioral deficit.',
                'weak', [], rng))
    add(profile('base_average', 'No diagnosis - Average',
                'Population-mean masteries, a couple of concept gaps, no behavioral deficit.',
                'average', [], rng))
    add(profile('base_excellent', 'No diagnosis - Excellent',
                'High mastery (~1.6 std above the mean), almost no gaps, no behavioral deficit.',
                'excellent', [], rng))
    singles = [
        ('language', 'Language', 'Average student who misreads negation, exception and '
         'indirectly phrased stems: extra errors on language-challenging questions.'),
        ('working_memory', 'Working Memory', 'Average student who loses track on heavy '
         'questions: extra errors at CLI 3 and more at CLI 4-5.'),
        ('processing_speed', 'Processing Speed', 'Average student who is slow: extra errors on '
         'questions with many logical steps for their time (pace >= 0.08 steps/s), slower answers.'),
        ('flexibility', 'Flexibility', 'Average student who stumbles after a topic change: extra '
         'errors on the first question after a unit switch, half as much after a lesson switch.'),
        ('attention_span', 'Attention', 'Average student whose focus fades during a match: error '
         'probability climbs linearly from the first to the tenth question.'),
        ('impulsiveness', 'Impulse', 'Average student who rushes: on questions with an impulsive '
         'distractor they often grab it, answering in ~0.4x the expected time.'),
        ('stress', 'Stress', 'Average student who unravels after a mistake: a wrong answer drops '
         'the next answers by 0.35, fading 0.10 per further error, reset by a correct answer.'),
    ]
    for d, name, desc in singles:
        add(profile(f'single_{d}', f'Single diagnosis - {name}', desc, 'average', [d], rng))
    combos = [
        ('combo_a_wm_ps', 'Combined A - Working Memory + Processing Speed',
         ['working_memory', 'processing_speed'], {}),
        ('combo_b_language_impulse', 'Combined B - Language + Impulse',
         ['language', 'impulsiveness'], {}),
        ('combo_c_attention_stress', 'Combined C - Attention + Stress',
         ['attention_span', 'stress'], {}),
        ('combo_d_flexibility_stress', 'Combined D - Flexibility + Stress',
         ['flexibility', 'stress'], {}),
        ('combo_e_gap_concept_wm', 'Combined E - gap_concept + Working Memory',
         ['working_memory'], {'gaps': 'concept'}),
        ('combo_f_flexibility_impulse', 'Combined F - Flexibility + Impulse',
         ['flexibility', 'impulsiveness'], {'habit': True}),
    ]
    for pid, arche, diags, opts in combos:
        desc = 'Average student combining: ' + ', '.join(diags) + '; penalties stack.'
        kwargs = {}
        if opts.get('gaps') == 'concept':
            m, g = masteries('average', random.Random(5))
            g['gap_concept'] = ['SKILL_YEAST_FERMENTATION_GAS_TEST', 'u1.l1.o1.sc_density',
                                'u2.l1.o1.sc_pe_ke', 'u1.l2.o1.sc_config']
            kwargs['gaps'] = g
            desc += ' Concept gaps on four clusters add errors above Bloom Remember.'
        if opts.get('habit'):
            kwargs['effects_extra'] = {'impulsiveness': {'after_switch_only': True,
                                                         'rush_probability': 0.75}}
            desc += (' After a topic switch they carry the old skill\'s habit into the '
                     'impulsive distractor (rushing only right after a switch).')
        add(profile(pid, arche, desc, 'average', diags, rng, **kwargs))

    g7 = 'egypt_g7_pack'
    add(profile('eg_sci7_lang_impulse_01', 'Confounding Pair (Language + Impulsiveness)',
                "G7 'Misread & Rushed Student': average-to-strong, fine on directly phrased "
                'questions, extra errors on Negation/Exception/Indirect_Phrasing/Uncommon_Vocabulary '
                'and grabs impulsive distractors in ~0.4x the time.',
                'average', ['language', 'impulsiveness'], rng, source=g7,
                latent={'u1.l1.o1.sc_density': 0.72, 'u1.l2.o1.sc_atomic_num': 0.70,
                        'u1.l2.o1.sc_config': 0.66, 'u2.l1.o1.sc_pe_ke': 0.68,
                        'u2.l2.o1.sc_conservation': 0.64, 'u2.l3.o1.sc_heat_transfer': 0.75,
                        'u3.l1.o1.sc_taxonomy': 0.71, 'u3.l2.o1.sc_adaptation': 0.69},
                gaps={'knowledge_absence': [], 'weak_prior_knowledge': [], 'gap_concept': []},
                noise={'guess': 0.22, 'slip': 0.08}))
    add(profile('eg_sci7_flex_stress_prior_02', 'Cascading Pair + Prerequisite Gap',
                'G7: knowledge absence in sc_atomic_num (0.22) makes sc_config weak (0.35); units 2-3 '
                'are strong, but errors after unit/lesson switches start stress cascades.',
                'average', ['flexibility', 'stress'], rng, source=g7,
                latent={'u1.l1.o1.sc_density': 0.70, 'u1.l2.o1.sc_atomic_num': 0.22,
                        'u1.l2.o1.sc_config': 0.35, 'u2.l1.o1.sc_pe_ke': 0.68,
                        'u2.l2.o1.sc_conservation': 0.66, 'u2.l3.o1.sc_heat_transfer': 0.74,
                        'u3.l1.o1.sc_taxonomy': 0.72, 'u3.l2.o1.sc_adaptation': 0.70},
                gaps={'knowledge_absence': ['u1.l2.o1.sc_atomic_num'],
                      'weak_prior_knowledge': ['u1.l2.o1.sc_config'], 'gap_concept': []},
                noise={'guess': 0.25, 'slip': 0.07}))
    add(profile('eg_sci7_wm_reasoning_03', 'Cognitive Load + Conceptual Gap',
                'G7: memorises definitions (Remember passes) but fails heavy (CLI >= 3) and '
                'higher-order (Apply/Analyze/Evaluate) items; concept gaps on three clusters.',
                'average', ['working_memory', 'reasoning'], rng, source=g7,
                latent={'u1.l1.o1.sc_density': 0.65, 'u1.l2.o1.sc_atomic_num': 0.68,
                        'u1.l2.o1.sc_config': 0.60, 'u2.l1.o1.sc_pe_ke': 0.62,
                        'u2.l2.o1.sc_conservation': 0.60, 'u2.l3.o1.sc_heat_transfer': 0.70,
                        'u3.l1.o1.sc_taxonomy': 0.66, 'u3.l2.o1.sc_adaptation': 0.64},
                gaps={'knowledge_absence': [], 'weak_prior_knowledge': [],
                      'gap_concept': ['u1.l1.o1.sc_density', 'u2.l1.o1.sc_pe_ke',
                                      'u3.l2.o1.sc_adaptation']},
                noise={'guess': 0.20, 'slip': 0.08}))
    return out


#--- expectations ---------------------------------------------------------------
CALIBRATION = Path(__file__).with_name('calibration.json')
#engine diagnosis -> key of its value in the diagnosis deltas
METRIC_KEY = {'language': 'language', 'working_memory': 'working_memory',
              'processing_speed': 'processing_speed', 'flexibility': 'flexibility',
              'attention_span': 'attention', 'reasoning': 'reasoning',
              'frustration': 'frustration', 'stress': 'stress_ratio',
              'impulsiveness': 'impulse_error_rate'}

LANGUAGE_REASON = (
    "the engine measures language with language_level, a text length/complexity "
    "quartile; the doc's deficit is on language_challenging stems (negation, "
    "exception, indirect phrasing), which this set spreads over Q1-Q4 (EG7_Q15, "
    "Q17 and Q18 are Q1), so the engine's language delta stays near 0")
PROCESSING_REASON = (
    "processing_speed is NaN: the engine only reads time_pressure_flag, which no "
    "question sets (and MySQL does not store); even with a flag, the CI flags "
    "delta = err(pressure) - err(no pressure) BELOW -0.12, i.e. fewer errors "
    "under time pressure, the opposite of the doc's slow student")
ATTENTION_REASON = (
    "attention_span is the mean run of questions between errors, so it fires on "
    "low accuracy alone; the doc expects a weak student with no behavioral "
    "deficit to have no diagnosis")
MEAN_STUDENT_REASON = (
    "the engine's CI cutoff sits at the population mean (+0.002: the standard "
    "error uses n~2,900), so a student at the mean is flagged about half the "
    "time on every CI metric; the doc's 'mean +/- 0.5 std' true-negative band "
    "is half inside the flagged region")
WEAK_TP_REASON = {
    'stress': ("stacked flexibility errors raise the error rate when no stress "
               "trigger is active, which dilutes the engine's stress ratio "
               "(errors with trigger / errors without)"),
    'working_memory': ("the engine's high-load group is the top quartile of the "
                       "derived cognitive_load_index, which disagrees with the "
                       "tagged CLI on several items, and the other penalties "
                       "also land on the low-load group"),
    'flexibility': ("stacked stress cascades also hit same-unit questions, which "
                    "shrinks the switch-vs-stay difference"),
}
ALSO_REASON = {
    'attention_span': ("attention_span tracks overall accuracy (mean run between "
                       "errors); this profile's extra errors put it past the "
                       "population mean"),
    'reasoning': ("reasoning_level comes from Bloom level and logical steps; the "
                  "questions this profile misses are mostly high-Bloom ones"),
    'language': ("language_level is text length/complexity; in this set the long "
                 "questions are also the heavy, high-Bloom ones"),
    'frustration': ("a post-error cascade is exactly what the engine's "
                    "frustration metric measures"),
    'flexibility': ("most consecutive questions switch unit in a 27-question, "
                    "8-unit set; the questions with impulsive distractors and the "
                    "harder ones sit in the single-question units"),
    'working_memory': "cognitive_load_index overlaps the questions this profile misses",
    'stress': "errors cluster after errors in this profile",
    'impulsiveness': "this profile's errors land on impulsive distractors",
    'processing_speed': "time-pressure overlaps the questions this profile misses",
}
KNOWN_XFAIL = {
    ('single_language', 'true_positives'): LANGUAGE_REASON,
    ('combo_b_language_impulse', 'true_positives'): LANGUAGE_REASON,
    ('eg_sci7_lang_impulse_01', 'true_positives'): LANGUAGE_REASON,
    ('single_processing_speed', 'true_positives'): PROCESSING_REASON,
    ('combo_a_wm_ps', 'true_positives'): PROCESSING_REASON,
}


def flagged(diagnosis: str, value) -> bool:
    """Would the engine's default thresholds flag this metric value?"""
    from math import isnan
    if value is None or (isinstance(value, float) and isnan(value)):
        return False
    t = TARGETS.get(diagnosis) or {}
    if diagnosis == 'frustration':
        t = {'rule': 'ci', 'mean': -0.2943, 'std': 0.0432}
    if t.get('rule') == 'threshold':
        return value > t['threshold']
    n = 1736 if diagnosis == 'frustration' else (959 if diagnosis == 'working_memory' else 2891)
    cutoff = t['mean'] + 1.1503 * t['std'] / n ** 0.5
    return value < cutoff


def apply_expectations(p: dict, calibration: dict) -> None:
    """Fill p['expected'] from the multi-seed calibration run."""
    pid = p['profile_id']
    exp = p['expected']
    cal = calibration.get(pid)
    exp['xfail'] = {}
    if cal is None:
        return
    expected = set(exp['diagnoses'])
    for (kpid, check), reason in KNOWN_XFAIL.items():
        if kpid == pid:
            exp['xfail'][check] = reason
    weak = [d for d in expected if cal['fired'].get(d, 0) < 0.75
            and not (d in ('language', 'processing_speed')
                     and 'true_positives' in exp['xfail'])]
    if weak and 'true_positives' not in exp['xfail']:
        exp['xfail']['true_positives'] = '; '.join(
            f"{d} fires in {cal['fired'].get(d, 0):.0%} of calibration runs: "
            f"{WEAK_TP_REASON.get(d, 'effect too weak on this set')}" for d in sorted(weak))
    also = {}
    for d, key in METRIC_KEY.items():
        if d in expected:
            continue
        #collateral: flagged on average, or in 3+ of the 8 calibration runs
        if flagged(d, cal['metrics'].get(key)) or cal['fired'].get(d, 0) >= 0.375:
            also[d] = ALSO_REASON[d]
    if not expected:
        # the doc expects no diagnosis at all: collateral is a failure
        if also:
            exp['xfail']['true_negatives'] = ATTENTION_REASON if set(also) == {
                'attention_span'} else MEAN_STUDENT_REASON + ' (here: ' + ', '.join(
                    sorted(also)) + ')'
        exp['engine_also_flags'] = {}
    else:
        exp['engine_also_flags'] = also
    exp['calibration'] = {'seeds': cal['seeds'], 'matches': cal['matches'],
                          'error_rate': cal['error_rate'], 'fired': cal['fired'],
                          'mean_metrics': cal['metrics'], 'bkt_mae': cal['bkt_mae']}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob('*.json'):
        old.unlink()
    profiles = build()
    calibration = (json.loads(CALIBRATION.read_text(encoding='utf8'))
                   if CALIBRATION.exists() else {})
    for p in profiles:
        apply_expectations(p, calibration)
    for p in profiles:
        (OUT / f"{p['profile_id']}.json").write_text(
            json.dumps(p, indent=1) + '\n', encoding='utf8')
    print(f'wrote {len(profiles)} profiles to {OUT}')


if __name__ == '__main__':
    main()
