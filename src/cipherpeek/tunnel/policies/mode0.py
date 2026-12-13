"""Mode 0: no defense. Every frame goes out exactly as the mux produced it (P1–P6 behaviour)."""

from cipherpeek.tunnel.framing import Frame
from cipherpeek.tunnel.policies import Policy


class Mode0Passthrough(Policy):
    mode = 0

    def shape(self, frame: Frame) -> list[Frame]:
        return [frame]
