from app.rag.retriever import lexical_score, tokenize


def test_chinese_question_matches_phrase_inside_longer_evidence():
    query = "如何准备后端面试"
    relevant = "后端面试需要掌握数据库事务和缓存一致性"
    unrelated = "周末天气晴朗适合户外运动"
    assert lexical_score(query, relevant) > lexical_score(query, unrelated)
    assert lexical_score(query, unrelated) == 0


def test_mixed_technical_terms_preserve_whole_english_keywords():
    assert {"python", "c++", "后端", "开发"} <= tokenize("Python C++ 后端开发")
    assert lexical_score("Redis 缓存", "使用 Redis 实现缓存一致性") > 0


def test_chinese_tokens_do_not_cross_punctuation_or_match_single_characters():
    assert "端面" not in tokenize("后端，面试")
    assert lexical_score("", "面试") == 0
    assert lexical_score("后", "后端") == 0
