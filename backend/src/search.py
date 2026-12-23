"""
Vector search behind one small interface, so /search does not care which is used.

Both return [(product_id, score)], best first, score being the inner product of
L2-normalised vectors, which is their cosine similarity. Both are exact.
"""

from sqlalchemy import Float

from models import Product


class FaissSearcher:
    """A prebuilt index file. New products need scripts/build_index.py."""

    def __init__(self, index, id_map):
        self.index = index
        self.id_map = id_map

    def search(self, vector, k):
        scores, positions = self.index.search(vector[None, :], k)
        #FAISS pads positions with -1 when it can't fill k results
        return [(int(self.id_map[pos]), float(score))
                for pos, score in zip(positions[0], scores[0]) if pos != -1]

    def count(self):
        return int(self.index.ntotal)


class PgvectorSearcher:
    """Queries the products table, so a new row is searchable once committed."""

    def __init__(self, session_factory):
        self.session_factory = session_factory

    def search(self, vector, k):
        #<#> is the NEGATIVE inner product, so ascending order is best first.
        #No index on the column, so this scans every row and is exact.
        distance = Product.embedding_siglip.op("<#>", return_type=Float)(vector)
        with self.session_factory() as db:
            rows = db.query(Product.id, distance)\
                .filter(Product.embedding_siglip.is_not(None))\
                .order_by(distance, Product.id)\
                .limit(k).all()
        return [(pid, -float(d)) for pid, d in rows]

    def count(self):
        with self.session_factory() as db:
            return db.query(Product.id).filter(Product.embedding_siglip.is_not(None)).count()
