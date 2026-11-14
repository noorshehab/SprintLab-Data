#is mediated by the Diagnosis service takes the diagnoses and priors and constructs the treatment plan and appends it to the student
#every diagnosis window it updates the treatment parameters according to the new deltas
from __future__ import annotations
import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from collections import defaultdict
from typing import Any
from services.log_setup import get_logger
from services.treatment_schema import (
    INTERLEAVE_ATTRIBUTE, ATTENTION_CREEP_ATTRIBUTE, NON_QUERY_TREATMENT_ATTRIBUTES)

log=get_logger('Treatment_Service')

class Treatment_Service:
    def __init__(self, data_service=None)->None:
       self.data_service = data_service
       self.initial_treatment_map: dict[str, list[tuple[str, str, Any]]] = {
            #'language': [('language_level', '==', 'Q1')],
            'working_memory': [('cognitive_load', '<=', 1)],
            #'processing_speed': [('time_pressure_flag', '==', False)],
            'Gap_Absence': [('bloom_taxonomy_level', 'in', ['Remember', 'Understand'])],
            #'Gap_Concept': [('visual_dependency', '==', True)],
            'attention_span': [(ATTENTION_CREEP_ATTRIBUTE, '==', 0)],
            'flexibility': [(INTERLEAVE_ATTRIBUTE, '==', 0)],
            'processing_speed': [('theoretical_time', '<=', 180), ('logical_steps', '<=', 2)],
        }

    def _request(self, request_type: str, student_id: str, default=None, **extra):
        if self.data_service is None:
            return default
        getters = {
            'get_student': self.data_service.get_student,
            'get_diagnoses': self.data_service.get_diagnoses,
            'get_content_gaps': self.data_service.get_content_gaps,
            'get_treatments': self.data_service.get_treatments,
            'get_diagnoses_history': lambda sid: self.data_service.get_diagnoses_history(
                sid, extra.get('window', 2)),
            'get_priors_history': lambda sid: self.data_service.get_priors_history(
                sid, extra.get('window', 2)),
        }
        getter = getters.get(request_type)
        value = getter(student_id) if getter else None
        return default if value is None else value

    def create_treatment(self, student_id: str, diagnosis_id: str,
                         question_attribute: str, query_operator: str,
                         value: Any) -> None:
        self.data_service.create_treatment(
            student_id, diagnosis_id, question_attribute, query_operator, value)

    def _persist_rows(self, student_id: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        self.data_service.clear_treatments(student_id)
        for row in rows:
            self.create_treatment(
                student_id,
                row['diagnosis_id'],
                row['question_attribute'],
                row['query_operator'],
                row['value'],
            )
        return rows

    def set_treatment_plan(self,student_id:str)->list[dict[str, Any]]:
        student=self._request('get_student', student_id)
        if not student:
            return []
        diagnoses=self._request('get_diagnoses', student_id, default=[])
        content_gaps=self._request('get_content_gaps', student_id, default={}) or {}

        rows_by_key: dict[tuple[str, str], dict[str, Any]] = {}
        for diagnosis in diagnoses:
            for attr, op, value in self.initial_treatment_map.get(diagnosis, []):
                rows_by_key[(diagnosis, attr)] = {
                    'diagnosis_id': diagnosis,
                    'question_attribute': attr,
                    'query_operator': op,
                    'value': value,
                }

        for skill_id, gap_type in content_gaps.items():
            diagnosis_id = str(skill_id)
            for attr, op, value in self.initial_treatment_map.get(gap_type, []):
                rows_by_key[(diagnosis_id, attr)] = {
                    'diagnosis_id': diagnosis_id,
                    'question_attribute': attr,
                    'query_operator': op,
                    'value': value,
                }

        rows = list(rows_by_key.values())
        self._persist_rows(student_id, rows)
        log.info("set_treatment_plan | student_id=%s rows=%d", student_id, len(rows))
        return rows

    def update_treatment_plan(self,student_id:str)->list[dict[str, Any]]:
        student=self._request('get_student', student_id)
        if not student:
            return []

        rows = self._request('get_treatments', student_id, default=[]) or []
        if not rows:
            return []

        #diagnosis name -> delta metric recorded in the deltas_history
        delta_metric_map={
            'language':'language',
            'attention_span':'attention',
            'flexibility':'flexibility',
            'working_memory':'working_memory',
            'processing_speed':'processing_speed',
            'time_management':'time_management_ratio',
            'stress':'stress_ratio'
        }

        #percentage improvement of each delta between the last 2 diagnosis windows
        #deltas move towards zero -> (|old|-|new|)/|old| is the fraction improved
        #timestamps may mix ISO strings and epoch floats - sort by string form
        history = self._request('get_diagnoses_history', student_id, default=[])
        deltas = {}
        for snap in history:
            ts = snap.get('timestamp')
            if ts is not None:
                deltas[ts] = snap.get('deltas') or {}
        deltas_timestamps=sorted(deltas.keys(),key=str)
        improvement={}
        if len(deltas_timestamps)>=2:
            old_deltas=deltas[deltas_timestamps[-2]]
            new_deltas=deltas[deltas_timestamps[-1]]
            for metric in set([*old_deltas.keys(),*new_deltas.keys()]):
                o=old_deltas.get(metric)
                n=new_deltas.get(metric)
                if o is None or n is None or o==0:
                    continue
                improvement[metric]=(abs(o)-abs(n))/abs(o)*100.0

        priors_history=self._request('get_priors_history', student_id, default={})
        priors_timestamps=sorted(priors_history.keys(),key=str)
        prior_improvement={}
        if len(priors_timestamps)>=2:
            old_priors=priors_history[priors_timestamps[-2]]
            new_priors=priors_history[priors_timestamps[-1]]
            for skill_id in set([*old_priors.keys(),*new_priors.keys()]):
                o=old_priors.get(skill_id,0.0)
                n=new_priors.get(skill_id,0.0)
                if o==0:
                    continue
                prior_improvement[skill_id]=(n-o)/o*100.0

        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            groups[row['diagnosis_id']].append(row)

        updated_rows: list[dict[str, Any]] = []
        for diagnosis_id, group in groups.items():
            if diagnosis_id in delta_metric_map:
                pct = improvement.get(delta_metric_map[diagnosis_id], 0.0)
            else:
                pct = prior_improvement.get(str(diagnosis_id), 0.0)

            values = {row['question_attribute']: row.get('value') for row in group}
            #ordering levels are escalated below, never percentage-scaled
            scaling_values = {k: v for k, v in values.items()
                              if k not in NON_QUERY_TREATMENT_ATTRIBUTES}
            scaled = self._scale_parameters(scaling_values, pct)

            if diagnosis_id == 'working_memory' and 'cognitive_load' in values:
                scaled['cognitive_load'] = self._escalate__working_memory(values.get('cognitive_load'), pct)
            if (diagnosis_id == 'processing_speed'
                    and isinstance(values.get('theoretical_time', values.get('time_allowed')), (int, float))
                    and isinstance(values.get('logical_steps'), (int, float))):
                new_time, new_steps = self._escalate__processing_speed(
                    (values.get('theoretical_time', values.get('time_allowed')),
                     values.get('logical_steps')), pct)
                scaled['theoretical_time'] = new_time
                scaled['logical_steps'] = new_steps
                if 'time_allowed' in values:
                    scaled['time_allowed'] = new_time
            if diagnosis_id == 'flexibility' and INTERLEAVE_ATTRIBUTE in values:
                scaled[INTERLEAVE_ATTRIBUTE] = self._escalate__stepped(
                    values.get(INTERLEAVE_ATTRIBUTE), pct)
            if diagnosis_id == 'attention_span' and ATTENTION_CREEP_ATTRIBUTE in values:
                scaled[ATTENTION_CREEP_ATTRIBUTE] = self._escalate__stepped(
                    values.get(ATTENTION_CREEP_ATTRIBUTE), pct)

            for row in group:
                attr = row['question_attribute']
                new_value = scaled.get(attr, row.get('value'))
                updated_row = {
                    'diagnosis_id': diagnosis_id,
                    'question_attribute': attr,
                    'query_operator': row.get('query_operator', '='),
                    'value': new_value,
                }
                self.create_treatment(
                    student_id,
                    updated_row['diagnosis_id'],
                    updated_row['question_attribute'],
                    updated_row['query_operator'],
                    updated_row['value'],
                )
                updated_rows.append(updated_row)

        log.info("update_treatment_plan | student_id=%s rows=%d", student_id, len(updated_rows))
        return updated_rows

    def _scale_parameters(self,parameters:dict,pct:float)->dict:
        factor=1.0+pct/100.0
        scaled={}
        for k,v in parameters.items():
            scaled[k]=round(v*factor,4) if isinstance(v,(int,float)) else v
        return scaled


    def _escalate__stepped(self,current,pct:float)->int:
        #improvements of 10/20/40% raise the ordering level by one tier each, never down
        try:
            current=int(current or 0)
        except (TypeError, ValueError):
            current=0
        if pct>=40: return max(current,3)
        if pct>=20: return max(current,2)
        if pct>=10: return max(current,1)
        return current

    def _escalate__working_memory(self,current:int,pct:float)->int:
        #improvements of 10/20/40% raise the cognitive load ceiling by 0.1/0.2/0.4, never down
        if pct>=40: return 4
        if pct>=20: return 3
        if pct>=10: return 2
        return current

    def _escalate__processing_speed(self,current:tuple,pct:float)->tuple:
        #current is the (theoretical_time,logical_steps) pair; improvements of 10/20/40%
        #allow +30s/+60s/+90s and +1/+2/+3 extra steps, never less
        max_time,max_steps=current
        if pct>=40: return (max_time+180,max_steps+6)
        if pct>=20: return (max_time+120,max_steps+4)
        if pct>=10: return (max_time+60,max_steps+2)
        return current
