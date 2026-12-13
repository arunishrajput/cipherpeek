"""CONTROL frame messages (ARCHITECTURE §6.4): live mode switching between the tunnel ends.

    client → exit   {"op": "set_mode", "seq": n, "mode": m, "config_id": "<id>" | null}
    exit → client   {"op": "ack", "seq": n, "ok": true|false, "mode": m', "config_id": ...,
                     "error": null | "unsupported_mode" | "config_mismatch"}

The exit applies a `set_mode` only if it supports the mode and its own config id for it matches
(both ends read the same `configs/tunnel.yaml`), then acknowledges in the *new* mode. Otherwise it
answers ok=false with an error code and keeps its current mode. Every session starts in Mode 0 at
both ends; the client re-sends its mode first thing after a reconnect. CONTROL frames carry no
stream id and travel only inside TLS. Anything malformed is a protocol error (over TLS it can only
be a bug), so the session is dropped.
"""

import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from cipherpeek.tunnel.framing import Frame, FrameType

ErrorCode = Literal["unsupported_mode", "config_mismatch"]


class _Msg(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SetMode(_Msg):
    op: Literal["set_mode"] = "set_mode"
    seq: int = Field(ge=1)
    mode: int = Field(ge=0)
    config_id: str | None


class Ack(_Msg):
    op: Literal["ack"] = "ack"
    seq: int = Field(ge=1)
    ok: bool
    mode: int = Field(ge=0)  # the exit's mode after handling the request
    config_id: str | None
    error: ErrorCode | None = None


Message = Annotated[SetMode | Ack, Field(discriminator="op")]
_ADAPTER: TypeAdapter[SetMode | Ack] = TypeAdapter(Message)


class ControlError(ValueError):
    """A CONTROL payload that is not one of our messages."""


def encode(msg: SetMode | Ack) -> Frame:
    body = json.dumps(msg.model_dump(mode="json"), separators=(",", ":")).encode()
    return Frame(FrameType.CONTROL, 0, body)


def decode(payload: bytes) -> SetMode | Ack:
    try:
        return _ADAPTER.validate_json(payload)
    except ValidationError as exc:
        raise ControlError(f"bad CONTROL message: {exc.errors()[0]['msg']}") from None
