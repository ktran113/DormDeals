from io import BytesIO

import pytest
from PIL import Image

import main
from conftest import pad, postgres_only
from database import engine
from models import Product

#inner product with QUERY is the first component, so the rank order is
#product 30, then 10, then 20 — not the order the database returns them in
VECTORS = [[0.5, 0.5], [0.1, 0.9], [0.9, 0.1]]
IDS = [10, 20, 30]  #index position -> product id
QUERY = [1, 0]


@pytest.fixture(params=["faiss", pytest.param("pgvector", marks=postgres_only)])
def backend(request):
    return request.param


@pytest.fixture(autouse=True)
def catalog(db, use_index):
    db.add_all(Product(id=pid, asin=f"asin{pid}", title=f"item {pid}") for pid in IDS)
    db.commit()
    use_index(VECTORS, IDS, QUERY)


def search(client, **params):
    buffer = BytesIO()
    Image.new("RGB", (8, 8)).save(buffer, format="PNG")
    return client.post("/search", params=params,
                       files={"file": ("p.png", buffer.getvalue(), "image/png")})


def test_results_keep_vector_rank_order(client, db):
    #guard the premise: the SQL IN query alone would give a different order
    rows = db.query(Product.id).filter(Product.id.in_([30, 10, 20])).all()
    assert [r.id for r in rows] != [30, 10, 20]

    results = search(client).json()
    assert [r["id"] for r in results] == [30, 10, 20]
    assert [r["score"] for r in results] == pytest.approx([0.9, 0.5, 0.1])
    assert [r["title"] for r in results] == ["item 30", "item 10", "item 20"]


def test_faiss_padding_is_dropped(client):
    #FAISS fills the 7 missing places with -1, which id_map would read as its last entry
    #(pgvector just returns fewer rows)
    results = search(client, k=10).json()
    assert [r["id"] for r in results] == [30, 10, 20]


def test_k_limits_the_results(client):
    assert [r["id"] for r in search(client, k=1).json()] == [30]


@pytest.mark.parametrize("k, status", [(0, 422), (1, 200), (50, 200), (51, 422)])
def test_k_range(client, k, status):
    assert search(client, k=k).status_code == status


def test_health_counts_the_searchable_products(client):
    assert client.get("/health").json() == {"status": "ok", "indexed": 3,
                                            "listings": main.LISTINGS_ENABLED,
                                            "alerts": main.alerts.ENABLED, "alerts_live": False}


def test_no_database_connection_is_held_during_inference(client, db):
    db.close()
    held = []

    def encode(img):
        held.append(engine.pool.checkedout())
        return pad(QUERY)

    main.app.dependency_overrides[main.get_encoder] = lambda: encode
    assert search(client).status_code == 200
    assert held == [0]


@pytest.mark.parametrize("backend", [pytest.param("pgvector", marks=postgres_only)],
                         indirect=True)
def test_a_new_product_is_searchable_without_a_rebuild(client, db):
    db.add(Product(id=40, asin="asin40", title="item 40",
                   embedding_siglip=pad([1.0, 0]).tobytes()))
    db.commit()
    assert [r["id"] for r in search(client, k=2).json()] == [40, 30]
    assert client.get("/health").json()["indexed"] == 4


pgvector_only = pytest.mark.parametrize(
    "backend", [pytest.param("pgvector", marks=postgres_only)], indirect=True)


@pgvector_only
def test_products_without_a_vector_are_not_searched_or_counted(client, db):
    db.add(Product(id=40, asin="asin40", title="no vector"))
    db.commit()
    assert [r["id"] for r in search(client, k=10).json()] == [30, 10, 20]
    assert client.get("/health").json()["indexed"] == 3


@pgvector_only
def test_equal_scores_are_ordered_by_id(client, db):
    #identical vectors, stored from the highest id down
    for pid in range(60, 40, -1):
        db.add(Product(id=pid, asin=f"asin{pid}", title=f"item {pid}",
                       embedding_siglip=pad([1.0, 0]).tobytes()))
        db.commit()
    assert [r["id"] for r in search(client, k=3).json()] == [41, 42, 43]
