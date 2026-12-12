from services.question_processing import language_tools


def test_normalize_arabic_strips_diacritics_and_unifies_letters():
    raw = 'أُنْظُرْ إِلَى الْبِنَاءِ الضَّوْئِيّ'
    normalized = language_tools.normalize_arabic(raw)
    assert normalized == 'انظر الي البناء الضوئي'
    assert 'ة' not in language_tools.normalize_arabic('طاقة')
    assert 'ى' not in language_tools.normalize_arabic('مستوى')


def test_strip_arabic_article():
    assert language_tools.strip_arabic_article('البناء') == 'بناء'
    assert language_tools.strip_arabic_article('الطاقة') == 'طاقة'
    #too short to be article + stem, keep as-is
    assert language_tools.strip_arabic_article('الي') == 'الي'
    assert language_tools.strip_arabic_article('ضوئي') == 'ضوئي'


def test_arabic_scoring_matches_with_or_without_article_and_diacritics():
    scorer = language_tools._scorer_for('biology', '10', 'ar')
    assert scorer is not None
    bare = scorer.score_text('اشرح عملية بناء ضوئي داخل بلاستيدة خضراء')
    with_article = scorer.score_text(
        'اشرح عملية البِنَاء الضَّوْئِيّ داخل البلاستيدة الخضراء'
    )
    assert bare > 0
    assert with_article > 0


def test_arabic_taxonomy_is_separate_from_english():
    arabic = language_tools._taxonomy_for('biology', '10', 'ar')
    english = language_tools._taxonomy_for('biology', '10', 'en')
    assert arabic
    assert english
    assert 'البناء الضوئي' in arabic
    assert 'photosynthesis' in english
    assert 'photosynthesis' not in arabic


def test_arabic_negation_is_flagged_after_normalization():
    result = language_tools.language_challenge_flag(
        'هذه ليست خلية نباتية', 'ar', '10', 'biology', 'Egyptian'
    )
    assert result['language_challenge'] is True
    assert result['language_challenge_type'] == 'Negation'


def test_arabic_negation_uses_token_boundaries():
    #لا/بلا inside البلاستيدة must not count as negation
    result = language_tools.language_challenge_flag(
        'اشرح البلاستيدة الخضراء', 'ar', '10', 'biology', 'Egyptian'
    )
    assert result['language_challenge_type'] != 'Negation'
