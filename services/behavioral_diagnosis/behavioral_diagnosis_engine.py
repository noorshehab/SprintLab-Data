import pandas as pd
import numpy as np
from datetime import datetime
import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from services.log_setup import get_logger
from services.answer_tagging import normalize_atags
from services.behavioral_diagnosis.behavioral_diagnosis import diagnosis
from services.analytics_mode import DIAG_FLAGS, analytics_mode, enabled_diagnoses

log=get_logger('behavioral_diagnosis_engine')


class behavioral_diagnosis_engine:
    FIRST_DIAGNOSIS_RESPONSES = 100
    REDIAGNOSIS_RESPONSE_WINDOW = 10

    def __init__(self, data_service=None)->None:
        self.data_service = data_service
        log.info("constructed behavioral_diagnosis_engine | data=%s",
                 type(data_service).__name__ if data_service else None)

    def should_diagnose(self, student_id: str, force: bool = False) -> bool:
        if self.data_service is None:
            return False
        if force:
            return True
        total = self.data_service.count_responses(student_id)
        if total < self.FIRST_DIAGNOSIS_RESPONSES:
            return False
        last_timestamp = self.data_service.get_last_diagnosis_timestamp(student_id)
        if last_timestamp is None:
            return not bool(self.data_service.get_diagnoses(student_id))
        return self.data_service.count_responses_since(
            student_id, last_timestamp) >= self.REDIAGNOSIS_RESPONSE_WINDOW

    def diagnose_student(self, student_id:str, force:bool=False):
        enabled = enabled_diagnoses()
        if not enabled:
            # ANALYTICS_MODE=bkt: BKT and the bandit only, no behavioral run
            log.info("diagnose_student skipped | student_id=%s mode=%s (behavioral diagnosis off)",
                     student_id, analytics_mode())
            return None
        if not self.should_diagnose(student_id, force=force):
            log.info("diagnose_student skipped | student_id=%s force=%s responses=%s",
                     student_id, force,
                     self.data_service.count_responses(student_id)
                     if self.data_service else 0)
            return None
        log.info("diagnose_student | running behavioral diagnosis for %s",student_id)
        responses = self.data_service.get_responses(student_id)
        if not responses:
            return None

        df = self.build_dataframe(responses)
        if df.empty:
            return None

        thresholds = self.data_service.get_diagnostic_thresholds() or {}
        result = diagnosis(df, thresholds)
        # keep only the diagnoses this mode enables; metrics stay in the
        # history for later, but a disabled diagnosis is never stored
        result['diagnoses'] = [d for d in result['diagnoses'] if d in enabled]
        for name, flag in DIAG_FLAGS.items():
            if name not in enabled and flag in result.index:
                result[flag] = False

        deltas = {k: result[k] for k in result.index if not k.endswith('_diag') and k != 'diagnoses'}
        timestamp = datetime.now().isoformat()

        self.data_service.add_diagnosis(
            student_id, result['diagnoses'], deltas=deltas, timestamp=timestamp)
        log.info("diagnose_student complete | student_id=%s diagnoses=%s deltas=%s",
                 student_id,result.get('diagnoses'),deltas)
        return result

    def build_dataframe(self, responses:list)->pd.DataFrame:
        rows = []
        for i, response in enumerate(responses):
            _, _, q_id, _, error, _, response_time, stress_triggers, _, atags = response
            atags = normalize_atags(atags)
            question = self.data_service.get_question(q_id)
            if isinstance(question, list):
                question = question[0] if question else None
            if not question:
                continue

            row = question.get_atts()
            row.pop('question_text', None)

            row['question_id'] = q_id
            row['unit'] = question.get_unit()
            row['response'] = response[3]
            row['error'] = int(bool(error))
            row['response_time'] = response_time
            # language and processing speed read these pipeline-set fields
            # None = not known yet (an Atlas catalog question before text
            # enrichment): language() leaves it out of both groups rather
            # than counting it as plain
            challenging = getattr(question, 'language_challenging', False)
            row['language_challenging'] = None if challenging is None else bool(challenging)
            row['time_pressure_index'] = getattr(question, 'time_pressure_index', None)
            # working_memory_delta reads `cognitive_load`; get_atts() only
            # carries `cognitive_load_index` (what MySQL stores), so without
            # this the working-memory metric was always NaN
            load = row.get('cognitive_load_index')
            row['cognitive_load'] = load if load is not None else getattr(
                question, 'cognitive_load', None)
            row['stress_triggers'] = stress_triggers
            row['timestamps'] = i
            # attention measures fading within each match
            row['match_id'] = response[0]
            row['atag'] = atags[0] if atags else None
            row['atags'] = atags

            rows.append(row)

        return pd.DataFrame(rows)
