from dataclasses import dataclass

from app.models import User


@dataclass(frozen=True)
class Principal:
    """The caller: who they are (user) and what they may do (permission codes)."""

    user: User
    permissions: frozenset[str]

    def has_any(self, *codes: str) -> bool:
        return not self.permissions.isdisjoint(codes)
