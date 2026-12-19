"""Track consecutive calls within one turn without retaining their arguments."""

import hashlib
import json
from dataclasses import dataclass

REPEAT_THRESHOLD = 10


@dataclass
class CallStreak:
    previous: bytes | None = None
    count: int = 0

    def observe(self, name: object, arguments: object) -> None:
        if not isinstance(name, str) or not name or arguments is None or arguments == "":
            self.previous, self.count = None, 0
            return
        try:
            if isinstance(arguments, str) and arguments.lstrip().startswith(("{", "[")):
                try:
                    arguments = json.loads(arguments)
                except ValueError:
                    pass  # Plain text tools may also start with a bracket.
            data = json.dumps([name, arguments], sort_keys=True, separators=(",", ":"))
        except (RecursionError, ValueError, TypeError):
            self.previous, self.count = None, 0
            return
        digest = hashlib.blake2s(data.encode(), digest_size=16).digest()
        self.count = self.count + 1 if digest == self.previous else 1
        self.previous = digest
