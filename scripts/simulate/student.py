"""SimStudent: answers served questions the way a profile says it would.

The base chance of a correct answer is the BKT emission for the student's
latent mastery of the question's skill:

    P(correct) = m (1 - s) + (1 - m) g

with g and s the average of the question's own p_g / p_s (as the server
derived them) and the profile's behavioral noise. Each active diagnosis
then adds error probability on the questions it affects (penalties stack,
clipped to [0.02, 0.97]). The rules, and which question features they read,
are listed in docs/test_profiles.md; the numbers live in each profile's
"effects" block.

Feature sources: the question set's source tags (tests/fixtures/questions,
"sim_tags") when the question is known, otherwise the served question DTO
(so the script still works against a server with other questions).

Stress triggers: the client sends stressTrigger=1 on the question right
after a wrong answer in the same match (a lost streak / life). That makes
the engine's stress ratio the post-error error rate over the normal one,
which is the doc's "post-error accuracy collapse".
"""
from __future__ import annotations

import math
import random

BLOOM_ORDER = {'remember': 1, 'understand': 2, 'apply': 3, 'analyze': 4,
               'analyse': 4, 'evaluate': 5, 'create': 6}

#how a student who is NOT rushing picks among wrong options
WRONG_OPTION_WEIGHTS = {'impulsive': 0.35, 'misconception': 1.6, 'other': 1.0}
ERROR_FLOOR, ERROR_CEILING = 0.02, 0.97
#per difficulty step above 3: guess shrinks and slip grows by these factors.
#Kept small on purpose: the engine's CI metrics are raw error differences,
#so a strong difficulty effect alone reads as language/reasoning/WM deficits
#(see docs/test_profiles.md)
HARD_GUESS, HARD_SLIP = 0.05, 0.10


def _bloom(value) -> int:
    return BLOOM_ORDER.get(str(value or '').strip().lower(), 1)


class SimStudent:
    def __init__(self, profile: dict, question_tags: dict | None = None,
                 seed: int = 0):
        self.profile = profile
        self.tags = question_tags or {}
        self.rng = random.Random(seed)
        self.masteries = profile.get('latent_masteries') or {}
        noise = profile.get('behavioral_noise') or {}
        self.guess = float(noise.get('guess', 0.2))
        self.slip = float(noise.get('slip', 0.08))
        self.effects = profile.get('effects') or {}
        gaps = profile.get('content_gaps') or {}
        self.gap_concept = set(gaps.get('gap_concept') or [])
        self.default_mastery = (sum(self.masteries.values()) / len(self.masteries)
                                if self.masteries else 0.6)
        self.last = None          # (unit, lesson, skill) of the previous answer
        self.stress_level = 0.0   # current post-error drop
        self.prev_wrong = False
        self.position = 0

    #--- match lifecycle -----------------------------------------------------

    def start_match(self):
        self.position = 0
        self.prev_wrong = False
        self.stress_level = 0.0

    #--- features --------------------------------------------------------------

    def features(self, q: dict) -> dict:
        tags = self.tags.get(q.get('id')) or {}
        steps = q.get('logical_steps') or 0
        seconds = q.get('theoretical_time') or tags.get('time_allowed') or 30
        cli = tags.get('cli')
        if cli is None:
            cli = q.get('cognitive_load_index') or q.get('cognitive_load') or 1
        if 'language_challenging' in tags:
            lang = bool(tags['language_challenging'])
        else:
            lang = q.get('language_level') == 'Q4'
        difficulty = float(q.get('difficulty_level') or 3)
        if difficulty <= 1 and not tags:  # a 0-1 scale from another question bank
            difficulty = 1 + 4 * difficulty
        return {
            'difficulty': difficulty,
            'skill': q.get('skill_cluster_id'),
            'unit': q.get('unit_id'),
            'lesson': q.get('lesson_id'),
            'bloom': _bloom(q.get('bloom_taxonomy_level')),
            'cli': int(cli),
            'pace': float(steps) / max(float(seconds), 1.0),
            'seconds': float(seconds),
            'language': lang,
            'p_g': q.get('p_g'),
            'p_s': q.get('p_s'),
        }

    #--- one answer ------------------------------------------------------------

    def answer(self, q: dict) -> dict:
        f = self.features(q)
        e = self.effects
        stress_trigger = int(self.prev_wrong)

        unit_switch = self.last is not None and f['unit'] != self.last[0]
        lesson_switch = (self.last is not None and not unit_switch
                         and f['lesson'] != self.last[1])

        mastery = self.masteries.get(f['skill'], self.default_mastery)
        #harder questions: lower guess, higher slip (difficulty 1-5, 3 = neutral)
        hardness = f['difficulty'] - 3
        g = min(0.5, max(0.02, self.guess * (1 - HARD_GUESS * hardness)))
        s = min(0.4, max(0.01, self.slip * (1 + HARD_SLIP * hardness)))
        p_error = 1 - (mastery * (1 - s) + (1 - mastery) * g)

        extra = 0.0
        if 'language' in e and f['language']:
            extra += e['language']['extra_error']
        if 'working_memory' in e:
            if f['cli'] >= 4:
                extra += e['working_memory']['extra_error_cli4plus']
            elif f['cli'] == 3:
                extra += e['working_memory']['extra_error_cli3']
        if 'processing_speed' in e and f['pace'] >= e['processing_speed']['min_pace']:
            #more steps per second -> more errors: scaled by how far the pace is
            #past the 0.08 steps/s baseline, per 0.04 steps/s, capped at 1.5x
            scale = min(1.5, (f['pace'] - 0.08) / 0.04)
            extra += e['processing_speed']['extra_error'] * scale
        if 'attention' in e:
            extra += e['attention']['extra_error_at_end'] * min(self.position, 9) / 9
        if 'flexibility' in e:
            if unit_switch:
                extra += e['flexibility']['extra_error_unit_switch']
            elif lesson_switch:
                extra += e['flexibility']['extra_error_lesson_switch']
        if 'reasoning' in e and f['bloom'] >= e['reasoning'].get('min_bloom', 3):
            extra += e['reasoning']['extra_error']
        if 'gap_concept' in e and f['skill'] in self.gap_concept and f['bloom'] >= 2:
            extra += e['gap_concept']['extra_error']
        if 'stress' in e:
            extra += self.stress_level

        options = q.get('options') or []
        impulsive = [o for o in options
                     if o.get('distractor_impulsive') and not o.get('is_correct')]
        rushed = False
        if 'impulsiveness' in e and impulsive:
            rush = e['impulsiveness']['rush_probability']
            if e['impulsiveness'].get('after_switch_only'):
                rush = rush if (unit_switch or lesson_switch) else 0.0
            rushed = self.rng.random() < rush

        p_error = min(ERROR_CEILING, max(ERROR_FLOOR, p_error + extra))
        wrong = rushed or self.rng.random() < p_error
        option_id = self._pick_option(options, wrong, impulsive if rushed else None)

        seconds = self._response_time(f, mastery, rushed)

        #stress cascade for the next question: a first error drops
        #performance by post_error_drop, each further error in the cascade
        #lets it fade by `decay`, and a correct answer resets it
        if 'stress' in e:
            if not wrong:
                self.stress_level = 0.0
            elif self.stress_level == 0.0:
                self.stress_level = e['stress']['post_error_drop']
            else:
                self.stress_level = max(
                    0.0, self.stress_level - e['stress'].get('decay', 0.10))
        self.prev_wrong = wrong
        self.last = (f['unit'], f['lesson'], f['skill'])
        self.position += 1
        return {'option_id': option_id, 'wrong': wrong, 'seconds': seconds,
                'stress_trigger': stress_trigger, 'rushed': rushed}

    #--- helpers ---------------------------------------------------------------

    def _pick_option(self, options, wrong, rush_pool):
        if not options:
            return None
        right = [o for o in options if o.get('is_correct')]
        wrongs = [o for o in options if not o.get('is_correct')]
        if not wrong or not wrongs:
            return (right or options)[0]['option_id']
        if rush_pool:
            return self.rng.choice(rush_pool)['option_id']
        weights = []
        for o in wrongs:
            if o.get('distractor_impulsive'):
                weights.append(WRONG_OPTION_WEIGHTS['impulsive'])
            elif (o.get('content_gap_type') == 'Gap_Misconception'
                  or o.get('misconception_tag')):
                weights.append(WRONG_OPTION_WEIGHTS['misconception'])
            else:
                weights.append(WRONG_OPTION_WEIGHTS['other'])
        return self.rng.choices(wrongs, weights=weights)[0]['option_id']

    def _response_time(self, f, mastery, rushed):
        base = f['seconds'] * (0.8 + 0.4 * (1 - mastery))
        base *= math.exp(self.rng.gauss(0, 0.25))
        e = self.effects
        if rushed:
            base *= e['impulsiveness'].get('time_multiplier', 1.0)
        elif 'impulsiveness' in e and not e['impulsiveness'].get('after_switch_only'):
            base *= 0.7  # impulsive students are quick even when not rushing
        if 'processing_speed' in e:
            base *= e['processing_speed'].get('time_multiplier', 1.0)
        if 'attention' in e:
            base *= 1 + 0.05 * self.position
        return round(max(1.0, base), 2)
