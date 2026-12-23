import importlib

import numpy as np
import transformers

from conftest import pad
from models import Product


class NoModel:
    def eval(self):
        pass


def test_failed_fetches_are_not_retried(db, monkeypatch):
    #the script loads SigLIP when imported
    monkeypatch.setattr(transformers.SiglipVisionModel, "from_pretrained",
                        lambda name: NoModel())
    monkeypatch.setattr(transformers.AutoImageProcessor, "from_pretrained", lambda name: None)
    script = importlib.import_module("scripts.generate_embeddings_siglip")

    fetched = []

    def fetch(url):
        fetched.append(url)
        #on Postgres a failure is stored as NULL, so without a guard it loops forever
        assert len(fetched) <= 2, "a failed image was fetched again"
        return None if url == "bad" else object()

    monkeypatch.setattr(script, "fetch", fetch)
    monkeypatch.setattr(script, "embed", lambda images: np.array([pad([1.0])] * len(images)))
    db.add_all(Product(id=pid, asin=url, title=url, image_url=url, embedding=b"clip")
               for pid, url in [(1, "good"), (2, "bad")])
    db.commit()

    script.main()

    assert sorted(fetched) == ["bad", "good"]
    db.expire_all()
    assert db.get(Product, 1).embedding_siglip == pad([1.0]).tobytes()
    assert not db.get(Product, 2).embedding_siglip
