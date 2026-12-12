"""Builds tests/fixtures/questions/test_set.json.

    python -m scripts.simulate.build_question_set

Sources: the 7 tagged example questions (text-only versions of the image
stems) and the 20-question Egypt G7 Term 1 pack
(Egypt_Grade7_Science_Diagnostic_Profiles_20Q.docx)."""
import json
import sys
from pathlib import Path

OUT = (sys.argv[1] if len(sys.argv) > 1 else
       Path(__file__).resolve().parents[2] / 'tests' / 'fixtures' / 'questions' / 'test_set.json')

def opt(qid, letter, content, correct=False, gap=None, imp=False, trap=False,
        misc=None, prereq=None, order=0):
    o = {'option_id': f'{qid}_{letter}', 'content': content, 'is_correct': correct,
         'display_order': order, 'distractor_impulsive': imp,
         'distractor_reading_trap': trap}
    if gap: o['content_gap_type'] = gap
    if misc: o['misconception_tag'] = misc
    if prereq: o['prior_skill_reference'] = [prereq]
    return o

def opts(qid, rows):
    return [opt(qid, l, order=i, **kw) for i, (l, kw) in enumerate(rows)]

questions = []

def q(qid, unit, lesson, skill, text, expl, bloom, diff, cli, vars_, steps,
      t_allowed, t_theory, lang, lang_type, prereq, options, source,
      objective=None, curriculum=None, grade=None):
    questions.append({
        'q_id': qid, 'question_type': 'mcq', 'question_text': text,
        'explanation': expl, 'grade': grade, 'subject': 'science',
        'curriculum': curriculum, 'unit_id': unit, 'lesson_id': lesson,
        'skill_cluster_id': skill, 'skill_ids': [skill],
        'tag_source': source, 'question_status': 'test_set',
        'options': options,
        'attrs': {
            'difficulty_level': diff, 'bloom_taxonomy_level': bloom,
            'time_allowed': t_allowed, 'theoretical_solving_time': t_theory,
            'variables_count': vars_, 'logical_steps': steps,
            'cognitive_load_index': cli, 'trick_question': False,
            'visual_dependency': False, 'real_world_context': False,
            'prerequisite_concept_ids': [prereq] if prereq else [],
            'language_challenging': bool(lang), 'language_challenge_type': lang_type,
        },
        # source tags as the doc gives them (the server re-derives CLI); the
        # simulator reads them
        'sim_tags': {
            'time_allowed': t_allowed, 'cli': cli,
            'language_challenging': bool(lang), 'language_challenge_type': lang_type,
            'objective_id': objective,
        },
    })

# ---- A: the 7 tagged example questions (grade 9/10; stems were images) ----
T = 'tagged_examples'
q('EX_BIO_008_YEAST', 'UNIT_RESPIRATION', 'LESSON_ANAEROBIC_RESPIRATION_YEAST',
  'SKILL_YEAST_FERMENTATION_GAS_TEST',
  'A student places a mixture of yeast and glucose solution in a boiling tube and covers '
  'the mixture with a layer of oil. The tube is closed with a stopper fitted with a screw '
  'clip, which is closed when the experiment starts. A delivery tube bubbles any gas '
  'produced by the yeast through limewater in a second tube. After 10 minutes, the '
  'limewater is milky. Why does the limewater go milky?',
  'The oil layer blocks oxygen, so yeast respires anaerobically to produce carbon dioxide, '
  'which turns limewater milky.',
  'Analyze', 3, 4, 5, 3, 55, 35, False, None, 'SKILL_CARBON_DIOXIDE_LIMEWATER_TEST',
  opts('EX_BIO_008_YEAST', [
      ('A', dict(content='The yeast produces carbon dioxide by anaerobic respiration.', correct=True)),
      ('B', dict(content='The yeast produces lactic acid by anaerobic respiration.', gap='Gap_Misconception',
                 misc='Confuses lactic acid production in muscles with yeast fermentation')),
      ('C', dict(content='The yeast produces carbon dioxide by photosynthesis.', gap='Gap_Misconception',
                 misc='Thinks yeast photosynthesises')),
      ('D', dict(content='The yeast produces oxygen by aerobic respiration.', gap='Gap_Concept', imp=True)),
  ]), T)
q('EX_CHEM_023', 'UNIT_ORGANIC_CHEMISTRY', 'LESSON_FRACTIONAL_DISTILLATION', 'SKILL_PETROLEUM_FRACTIONS',
  'Gasoline and diesel oil are fractions obtained by the fractional distillation of petroleum. '
  'Which statement about the temperature at which each fraction is collected and the size of '
  'its molecules is correct?',
  'Gasoline has smaller molecules with weaker intermolecular forces, so it boils and condenses '
  'higher up at a lower temperature.',
  'Understand', 2, 2, 2, 2, 45, 25, False, None, 'SKILL_BOILING_POINT_INTERMOLECULAR_FORCES',
  opts('EX_CHEM_023', [
      ('A', dict(content='Gasoline is collected at a higher temperature than diesel oil, and gasoline has larger molecules.',
                 gap='Gap_Misconception')),
      ('B', dict(content='Gasoline is collected at a higher temperature than diesel oil, and gasoline has smaller molecules.',
                 gap='Gap_Misconception', trap=True, imp=True)),
      ('C', dict(content='Diesel oil is collected at a higher temperature than gasoline, and diesel oil has larger molecules.',
                 correct=True)),
      ('D', dict(content='Diesel oil is collected at a higher temperature than gasoline, and diesel oil has smaller molecules.',
                 gap='Gap_Prior', prereq='SKILL_BOILING_POINT_INTERMOLECULAR_FORCES')),
  ]), T)
q('EX_BIO_007_LEAF', 'UNIT_PLANT_NUTRITION', 'LESSON_PHOTOSYNTHESIS_INVESTIGATIONS',
  'SKILL_PHOTOSYNTHESIS_LIMITING_REQUIREMENTS',
  'A variegated leaf has a green area in its centre and a white area around its edge. Which '
  'requirement for photosynthesis can be tested using this leaf but NOT using a completely green leaf?',
  'A variegated leaf has green chlorophyll areas and white chlorophyll-free areas, providing a '
  'built-in control to test chlorophyll.',
  'Analyze', 2, 2, 2, 2, 40, 20, True, 'Negation', 'SKILL_EXPERIMENTAL_CONTROLS',
  opts('EX_BIO_007_LEAF', [
      ('A', dict(content='carbon dioxide', gap='Gap_Concept', trap=True)),
      ('B', dict(content='chlorophyll', correct=True)),
      ('C', dict(content='light', gap='Gap_Misconception', trap=True, imp=True)),
      ('D', dict(content='water', gap='Gap_Absence')),
  ]), T)
q('EX_BIO_006', 'UNIT_HUMAN_NUTRITION', 'LESSON_CHEMICAL_DIGESTION_BILE', 'SKILL_BILE_AND_PH_NEUTRALISATION',
  'Which organ produces an alkaline mixture that neutralises gastric juices?',
  'The liver produces alkaline bile, which enters the small intestine to neutralise acidic '
  'gastric juice from the stomach.',
  'Remember', 1, 1, 1, 1, 30, 12, False, None, 'SKILL_ACIDS_ALKALIS_NEUTRALISATION',
  opts('EX_BIO_006', [
      ('A', dict(content='salivary glands', gap='Gap_Concept')),
      ('B', dict(content='large intestine', gap='Gap_Absence')),
      ('C', dict(content='liver', correct=True)),
      ('D', dict(content='stomach', gap='Gap_Misconception', trap=True, imp=True)),
  ]), T)
q('EX_CHEM_016', 'UNIT_ELECTROCHEMISTRY', 'LESSON_ELECTROLYSIS_PRINCIPLES', 'SKILL_ELECTRODE_REDOX_REACTIONS',
  'During electrolysis, reactions occur at the cathode and anode. Which statements are correct? '
  '1: At the anode, anions gain electrons and are reduced. 2: At the anode, anions lose electrons '
  'and are oxidised. 3: At the cathode, cations gain electrons and are reduced. 4: At the cathode, '
  'cations lose electrons and are oxidised.',
  'At the anode, negative anions lose electrons (oxidation); at the cathode, positive cations gain '
  'electrons (reduction).',
  'Understand', 2, 3, 4, 2, 45, 25, False, None, 'SKILL_REDOX_ELECTRON_TRANSFER',
  opts('EX_CHEM_016', [
      ('A', dict(content='1 and 2', gap='Gap_Absence')),
      ('B', dict(content='1 and 4', gap='Gap_Misconception', misc='Reverses oxidation and reduction')),
      ('C', dict(content='2 and 3', correct=True)),
      ('D', dict(content='3 and 4', gap='Gap_Absence')),
  ]), T)
q('EX_BIO_007_RUN', 'UNIT_RESPIRATION', 'LESSON_ANAEROBIC_RESPIRATION_MUSCLES', 'SKILL_HUMAN_ANAEROBIC_RESPIRATION',
  "An athlete runs as fast as possible. After 200 m, the athlete cannot continue and is breathing "
  "deeply. What accumulated in the athlete's muscles?",
  'During vigorous sprinting, oxygen supply cannot meet demand, so muscles respire anaerobically '
  'and accumulate lactic acid.',
  'Apply', 1, 1, 2, 1, 30, 15, False, None, 'SKILL_AEROBIC_VS_ANAEROBIC_WORD_EQUATIONS',
  opts('EX_BIO_007_RUN', [
      ('A', dict(content='alcohol', gap='Gap_Misconception')),
      ('B', dict(content='carbon dioxide', gap='Gap_Misconception', imp=True)),
      ('C', dict(content='lactic acid', correct=True)),
      ('D', dict(content='water', gap='Gap_Prior', prereq='SKILL_AEROBIC_VS_ANAEROBIC_WORD_EQUATIONS')),
  ]), T)
q('EX_BIO_008', 'UNIT_RESPIRATION', 'LESSON_ANAEROBIC_RESPIRATION_MICROBES', 'SKILL_BACTERIAL_ANAEROBIC_RESPIRATION',
  'Yogurt is a food made by adding bacteria to milk. The bacteria feed on sugars in the milk and '
  'produce lactic acid. The lactic acid denatures the milk protein. Which process produces the lactic acid?',
  'Bacteria break down milk sugars without oxygen via anaerobic respiration to release energy and '
  'produce lactic acid.',
  'Apply', 1, 1, 1, 1, 30, 15, False, None, 'SKILL_AEROBIC_VS_ANAEROBIC_WORD_EQUATIONS',
  opts('EX_BIO_008', [
      ('A', dict(content='aerobic respiration', gap='Gap_Misconception', imp=True)),
      ('B', dict(content='anaerobic respiration', correct=True)),
      ('C', dict(content='assimilation', gap='Gap_Prior', prereq='SKILL_NUTRITION_ASSIMILATION_DEFINITIONS')),
      ('D', dict(content='decomposition', gap='Gap_Misconception')),
  ]), T)

# ---- B: Egypt G7 Term 1 pack (Q1-Q20) ----
G = 'egypt_g7_pack'
SC = {
    'density': ('u1', 'u1.l1', 'u1.l1.o1', 'u1.l1.o1.sc_density'),
    'atomic_num': ('u1', 'u1.l2', 'u1.l2.o1', 'u1.l2.o1.sc_atomic_num'),
    'config': ('u1', 'u1.l2', 'u1.l2.o1', 'u1.l2.o1.sc_config'),
    'pe_ke': ('u2', 'u2.l1', 'u2.l1.o1', 'u2.l1.o1.sc_pe_ke'),
    'conservation': ('u2', 'u2.l2', 'u2.l2.o1', 'u2.l2.o1.sc_conservation'),
    'heat_transfer': ('u2', 'u2.l3', 'u2.l3.o1', 'u2.l3.o1.sc_heat_transfer'),
    'taxonomy': ('u3', 'u3.l1', 'u3.l1.o1', 'u3.l1.o1.sc_taxonomy'),
    'adaptation': ('u3', 'u3.l2', 'u3.l2.o1', 'u3.l2.o1.sc_adaptation'),
}
PARENT = {'config': 'u1.l2.o1.sc_atomic_num', 'pe_ke': 'u1.l1.o1.sc_density',
          'conservation': 'u2.l1.o1.sc_pe_ke', 'adaptation': 'u3.l1.o1.sc_taxonomy'}

def g(n, sc, bloom, cli, steps, secs, lang, lang_type, text, rows, expl):
    unit, lesson, obj, skill = SC[sc]
    qid = f'EG7_Q{n:02d}'
    # difficulty is not tagged in the pack: CLI is used as the 1-5 proxy;
    # variables_count is not tagged either: set equal to CLI
    q(qid, unit, lesson, skill, text, expl, bloom, cli, cli, cli, steps,
      None, secs, lang, lang_type, PARENT.get(sc),
      opts(qid, rows), G, objective=obj, curriculum='EG', grade=7)

def R(*spec):
    rows = []
    for letter, content, flag in spec:
        rows.append((letter, dict(content=content, correct=flag == 'c', imp=flag == 'i')))
    return rows

g(1, 'density', 'Remember', 1, 1, 15, False, None, 'What is the measuring unit of density?',
  R(('A', 'g/cm3', 'c'), ('B', 'cm3', ''), ('C', 'g', ''), ('D', 'N/m2', '')),
  'Density is mass divided by volume, so it is measured in g/cm3.')
g(2, 'density', 'Apply', 3, 3, 45, True, 'Negation',
  'An iron piece (mass 78g) is placed in 50 cm3 of water, raising the level to 60 cm3 '
  '(water density = 1 g/cm3). Which statement is NOT true?',
  R(('A', 'Volume is 10 cm3', ''), ('B', 'Density is 7.8 g/cm3', ''), ('C', 'It floats on water', 'c'),
    ('D', 'It sinks in water', 'i')),
  'Volume = 60 - 50 = 10 cm3 and density = 78 / 10 = 7.8 g/cm3, which is more than water, so it sinks; '
  '"It floats" is the false statement.')
g(3, 'density', 'Analyze', 3, 4, 30, False, None,
  'Two cubes A and B have the same mass (40g). Cube A has volume 10 cm3 and Cube B has volume 50 cm3. '
  'Which cube has the higher density and by how much?',
  R(('A', 'Cube A by 3.2 g/cm3', 'c'), ('B', 'Cube B by 3.2 g/cm3', ''), ('C', 'Cube A by 40 g/cm3', 'i'),
    ('D', 'Both have equal density', '')),
  'Cube A: 40 / 10 = 4 g/cm3; cube B: 40 / 50 = 0.8 g/cm3; A is denser by 3.2 g/cm3.')
g(4, 'atomic_num', 'Remember', 1, 1, 15, False, None, 'The mass number of an atom equals the sum of ________.',
  R(('A', 'Protons and electrons', ''), ('B', 'Protons and neutrons', 'c'), ('C', 'Neutrons and electrons', ''),
    ('D', 'Electrons only', '')),
  'The mass number counts the particles in the nucleus: protons plus neutrons.')
g(5, 'atomic_num', 'Apply', 2, 2, 20, False, None,
  'The nucleus of a Sodium atom (23/11 Na) contains how many neutrons?',
  R(('A', '11', 'i'), ('B', '23', 'i'), ('C', '12', 'c'), ('D', '34', '')),
  'Neutrons = mass number - atomic number = 23 - 11 = 12.')
g(6, 'atomic_num', 'Evaluate', 3, 3, 40, True, 'Indirect_Phrasing',
  'A neutral atom has 17 negatively charged particles revolving around its nucleus and 18 neutral '
  'particles inside it. What is its mass number?',
  R(('A', '17', 'i'), ('B', '18', ''), ('C', '35', 'c'), ('D', '1', '')),
  '17 electrons means 17 protons in a neutral atom; mass number = 17 protons + 18 neutrons = 35.')
g(7, 'config', 'Apply', 2, 2, 25, False, None,
  'How many electrons occupy the M energy level in a Chlorine atom (atomic number 17)?',
  R(('A', '2', ''), ('B', '8', ''), ('C', '7', 'c'), ('D', '17', 'i')),
  'Chlorine has 17 electrons: K = 2, L = 8, M = 7.')
g(8, 'config', 'Analyze', 4, 4, 45, True, 'Indirect_Phrasing',
  'An element atom has 3 energy levels occupied by electrons, and its outermost level contains half '
  'the electrons of its first level (K). What is its atomic number?',
  R(('A', '11', 'c'), ('B', '13', 'i'), ('C', '10', ''), ('D', '3', '')),
  'K holds 2, so the outer level holds 1: K = 2, L = 8, M = 1, giving 11 electrons and atomic number 11.')
g(9, 'pe_ke', 'Remember', 1, 1, 15, False, None,
  'Potential energy of an object increases by increasing its ________.',
  R(('A', 'Speed only', ''), ('B', 'Weight and height', 'c'), ('C', 'Mass and speed', ''), ('D', 'Temperature', '')),
  'Potential energy = weight x height, so it rises with weight and height.')
g(10, 'pe_ke', 'Apply', 3, 4, 35, False, None,
  'An object of mass 2 kg is at a height of 5 m above the ground (g = 10 m/s2). Calculate its Potential Energy.',
  R(('A', '10 J', 'i'), ('B', '100 J', 'c'), ('C', '50 J', ''), ('D', '20 J', '')),
  'PE = m x g x h = 2 x 10 x 5 = 100 J.')
g(11, 'pe_ke', 'Analyze', 4, 5, 40, True, 'Grammatical_Complexity',
  'If the mass of a moving body is doubled while its velocity is reduced to half of its original value, '
  'its kinetic energy will ________.',
  R(('A', 'Remain unchanged', ''), ('B', 'Decrease to half', 'c'), ('C', 'Double', 'i'), ('D', 'Decrease to quarter', '')),
  'KE = 1/2 m v2; doubling m and halving v gives 2 x (1/2)2 = 1/2 of the original.')
g(12, 'conservation', 'Remember', 1, 1, 15, False, None,
  'In the simple electric cell, chemical energy is converted directly into ________ energy.',
  R(('A', 'Heat', ''), ('B', 'Electric', 'c'), ('C', 'Mechanical', ''), ('D', 'Light', '')),
  'A simple electric cell turns chemical energy into electric energy.')
g(13, 'conservation', 'Apply', 3, 3, 35, True, 'Indirect_Phrasing',
  'A pendulum with mechanical energy 40 J reaches the midpoint of its oscillation where its potential '
  'energy drops to 12 J. What is its kinetic energy at that instant?',
  R(('A', '52 J', 'i'), ('B', '28 J', 'c'), ('C', '12 J', ''), ('D', '40 J', '')),
  'Mechanical energy is conserved: KE = 40 - 12 = 28 J.')
g(14, 'heat_transfer', 'Remember', 1, 1, 15, False, None,
  'Heat transfers through solid metals primarily by ________.',
  R(('A', 'Convection', ''), ('B', 'Radiation', ''), ('C', 'Conduction', 'c'), ('D', 'Evaporation', '')),
  'In solids heat passes from particle to particle by conduction.')
g(15, 'heat_transfer', 'Apply', 2, 2, 25, True, 'Negation',
  'Why is the freezer compartment placed at the top of a refrigerator? Which explanation is NOT '
  'scientifically accurate?',
  R(('A', 'Cold air has higher density and sinks', ''), ('B', 'Warm air rises to be cooled', ''),
    ('C', 'Heat transfers downward by conduction through air', 'c'),
    ('D', 'Convection currents cool the whole fridge', 'i')),
  'The fridge is cooled by convection currents; air is a poor conductor, so "conduction through air" is wrong.')
g(16, 'heat_transfer', 'Analyze', 3, 3, 30, False, None,
  'Sun heat reaches Earth across the vacuum of space and then warms a metal car roof. Which two heat '
  'transfer methods occur in sequence?',
  R(('A', 'Convection then Conduction', ''), ('B', 'Radiation then Conduction', 'c'),
    ('C', 'Conduction then Radiation', 'i'), ('D', 'Radiation then Convection', '')),
  'Only radiation crosses a vacuum; the roof then passes the heat on by conduction.')
g(17, 'taxonomy', 'Apply', 2, 2, 20, True, 'Exception',
  'All of the following arthropods are classified as insects EXCEPT the ________.',
  R(('A', 'Ant', ''), ('B', 'Scorpion', 'c'), ('C', 'Bee', 'i'), ('D', 'Locust', '')),
  'A scorpion is an arachnid with 4 pairs of legs; ants, bees and locusts are insects.')
g(18, 'taxonomy', 'Analyze', 3, 3, 30, True, 'Uncommon_Vocabulary',
  'Which organism belongs to edentates (toothless mammals) rather than rodents or lagomorphs?',
  R(('A', 'Squirrel', ''), ('B', 'Rabbit', 'i'), ('C', 'Armadillo', 'c'), ('D', 'Jerboa', '')),
  'The armadillo is an edentate; squirrels and jerboas are rodents and the rabbit is a lagomorph.')
g(19, 'adaptation', 'Analyze', 2, 2, 25, False, None,
  'A bird has a sharp, strong, hooked beak and four toes ending in sharp curved claws. What type of food '
  'is it adapted to eat?',
  R(('A', 'Nectar from flowers', ''), ('B', 'Worms from shallow water', ''), ('C', 'Flesh of prey', 'c'),
    ('D', 'Hard seeds', '')),
  'A hooked beak tears flesh and curved claws grip prey: it is a bird of prey.')
g(20, 'adaptation', 'Evaluate', 3, 3, 35, True, 'Negation + Indirect_Phrasing',
  'A stick insect rests motionless on a tree branch. Which statement does NOT correctly classify the '
  'type or purpose of its adaptation?',
  R(('A', 'Structural adaptation for camouflage', ''), ('B', 'Behavioral adaptation to hide from predators', 'c'),
    ('C', 'Helps it escape detection by birds', ''), ('D', 'Resembles the surrounding plant branches', 'i')),
  "The stick insect's shape and colour are a structural adaptation, so calling it behavioral is the incorrect statement.")

# ---- curriculum records for the existing /curriculum routes ----
units = {}
lessons = {}
objectives = {}
skills = {}
for item in questions:
    u, l, s = item['unit_id'], item['lesson_id'], item['skill_cluster_id']
    o = item['sim_tags']['objective_id'] or f'{l}_O1'
    item['sim_tags']['objective_id'] = o
    units.setdefault(u, {'unit_id': u, 'language': 'en',
                         'curriculum': item['curriculum'] or 'IGCSE',
                         'grade': str(item['grade'] or 10), 'unit_name': u})
    lessons.setdefault(l, {'lesson_id': l, 'unit_id': u, 'lesson_name': l})
    objectives.setdefault(o, {'learning_objective_id': o, 'lesson_id': l})
    skills.setdefault(s, {'skill_cluster_id': s, 'lesson_id': l, 'unit_id': u,
                          'learning_objective_id': o, 'skill_cluster_content': s})

# prerequisite (parent) clusters: no questions of their own; placed in their
# child's lesson so the curriculum routes accept them
prereqs = {}
for item in questions:
    for p in item['attrs']['prerequisite_concept_ids']:
        prereqs.setdefault(p, set()).add(item['skill_cluster_id'])
    for o in item['options']:
        for p in o.get('prior_skill_reference', []):
            prereqs.setdefault(p, set()).add(item['skill_cluster_id'])
for parent, children in sorted(prereqs.items()):
    if parent in skills:
        continue
    child = skills[sorted(children)[0]]
    skills[parent] = {'skill_cluster_id': parent, 'lesson_id': child['lesson_id'],
                      'unit_id': child['unit_id'],
                      'learning_objective_id': child['learning_objective_id'],
                      'skill_cluster_content': parent}

doc = {
    'description': 'Preliminary test set: the 7 tagged example questions (text-only stems) '
                   'plus the 20-question Egypt G7 Term 1 pack. Questions is posted as-is to '
                   'POST /questions/batch; curriculum goes to the /curriculum routes first.',
    'curriculum': {'units': list(units.values()), 'lessons': list(lessons.values()),
                   'objectives': list(objectives.values()), 'skills': list(skills.values())},
    'prerequisites': {p: sorted(c) for p, c in sorted(prereqs.items())},
    'sim_tags': {item['q_id']: item.pop('sim_tags') for item in questions},
    'Questions': questions,
}
json.dump(doc, open(OUT, 'w', encoding='utf8'), indent=1, ensure_ascii=False)
print(len(questions), 'questions', len(units), 'units', len(skills), 'skills')
