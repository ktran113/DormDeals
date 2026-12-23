import pytest

from metrics import metrics, rank_hits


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


def test_rank_is_one_based_and_counts_positions_in_order():
    id_map = [10, 20, 30]  #index position -> product id
    assert rank_hits([2, 0, 1], id_map, 30) == ([30, 10, 20], 1)
    assert rank_hits([2, 0, 1], id_map, 20) == ([30, 10, 20], 3)


def test_rank_ignores_padding_and_misses():
    #without the filter, -1 would read as the last product and count as a hit
    assert rank_hits([0, -1, -1], [10, 20, 30], 30) == ([10], None)
