import pytest

from metrics import metrics


def test_hand_worked_example():
    #five queries: found 1st, 3rd, not at all, 10th and 6th
    rows = [{"rank": rank} for rank in (1, 3, None, 10, 6)]
    result = metrics(rows, k=10)

    assert result["n"] == 5
    assert result["recall@1"] == pytest.approx(1 / 5)   #the 1st only
    assert result["recall@5"] == pytest.approx(2 / 5)   #1st and 3rd
    assert result["recall@10"] == pytest.approx(4 / 5)  #all but the miss
    #(1 + 1/3 + 0 + 1/10 + 1/6) / 5 = (48/30) / 5
    assert result["MRR"] == pytest.approx(0.32)


def test_rank_on_the_cut_counts():
    assert metrics([{"rank": 5}], k=10)["recall@5"] == 1.0
    assert metrics([{"rank": 6}], k=10)["recall@5"] == 0.0
