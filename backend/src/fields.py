"""Checks for text that arrives in JSON or form fields."""

import json
import re
from typing import Annotated

from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response
from pydantic import AfterValidator

#NUL, which Postgres text cannot hold, and half of a surrogate pair, which JSON
#can spell (\ud800) but UTF-8 cannot
_UNSTORABLE = re.compile("[\x00\ud800-\udfff]")


def _storable(value):
    if _UNSTORABLE.search(value):
        raise ValueError("contains characters that cannot be stored")
    return value


#for a field with its own constraints, list this after them:
#Annotated[str, StringConstraints(...), STORABLE]
STORABLE = AfterValidator(_storable)
SafeStr = Annotated[str, STORABLE]


def validation_error(request, exc):
    """FastAPI's usual 422 body, but pure ASCII.

    It echoes the input back, and the default response cannot encode a lone
    surrogate, which turns the 422 into a 500.
    """
    #a body sent as something other than JSON is echoed as bytes, not always UTF-8
    detail = jsonable_encoder(exc.errors(), exclude={"ctx"},
                              custom_encoder={bytes: lambda b: b.decode(errors="replace")})
    body = json.dumps({"detail": detail})
    return Response(body, status_code=422, media_type="application/json")
