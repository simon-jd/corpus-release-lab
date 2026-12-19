import pytest
from corpus_release.near_duplicates import evaluate, similarity, cross_split_candidates


def test_order_sensitive_shingles_and_empty_values():
    assert similarity('alpha beta gamma delta', 'alpha beta gamma delta') == 1
    assert similarity('', '') == 0
    assert similarity('alpha beta gamma delta', 'gamma delta alpha beta', 1) == 1
    assert similarity('alpha beta gamma delta', 'gamma delta alpha beta', 3) == 0


def test_precision_recall_and_false_deletion():
    data=[{'id':'true','sentence1':'alpha beta gamma','sentence2':'alpha beta gamma','label':1},
          {'id':'false','sentence1':'New York to Florida','sentence2':'Florida to New York','label':0},
          {'id':'miss','sentence1':'a short car','sentence2':'a small automobile','label':1},
          {'id':'negative','sentence1':'red apples','sentence2':'blue oceans','label':0}]
    result=evaluate(data,width=1,threshold=.8)
    assert [result[k] for k in ('tp','fp','fn','tn')]==[1,1,1,1]
    assert result['precision']==result['recall']==.5
    assert next(r for r in result['predictions'] if r['id']=='false')['outcome']=='fp'
    assert evaluate([],threshold=1)['precision'] is None
    with pytest.raises(ValueError): evaluate(data+data)


def test_cross_split_diagnostic_never_mutates_source():
    records=[{'id':'a','split':'train','text':'alpha beta gamma'}, {'id':'b','split':'test','text':'alpha beta gamma'}]
    assert cross_split_candidates(records)[0]['action']=='review_only'
    assert len(records)==2
    with pytest.raises(ValueError): cross_split_candidates(records,max_records=1)


@pytest.mark.parametrize("width", [1, 3, 8])
@pytest.mark.parametrize("threshold", [0., 1 / 3, 0.8, 1.0])
def test_cross_split_matches_exhaustive_review(width, threshold):
    import random

    rng = random.Random(41)
    words = ["hello", "Hello", "123", "Straße", "STRASSE", "🍀", "ok", "e\u0301", "é", "a_b"]
    records = [
        {"id": str(i), "split": rng.choice(["train", "val", "test"]),
         "text": " ".join(rng.choices(words, k=rng.randrange(9)))}
        for i in range(70)
    ]
    expected = []
    for i, a in enumerate(records):
        for b in records[i+1:]:
            if a["split"] == b["split"]:
                continue
            score = similarity(a["text"], b["text"], width)
            if score >= threshold:
                expected.append({"left": a["id"], "right": b["id"], "score": score,
                                 "action": "review_only", "left_split": a["split"],
                                 "right_split": b["split"]})
    assert cross_split_candidates(records, width=width, threshold=threshold) == expected


def test_review_limits_and_duplicate_keys():
    rows = [{"id": i, "split": i % 2, "text": f"common shared phrase {i}"} for i in range(2000)]
    assert cross_split_candidates(rows, threshold=1.0) == []
    with pytest.raises(ValueError, match="max_records"):
        cross_split_candidates(rows + [rows[0]])
    with pytest.raises(ValueError, match="unique"):
        cross_split_candidates([rows[0], rows[0]])
    with pytest.raises(ValueError, match="width"):
        cross_split_candidates(rows, width=0)
    assert cross_split_candidates(rows[::2], width=0) == []
