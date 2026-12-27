"""Domain exceptions raised by the MADK reference engine."""


class MadkError(Exception):
    """Base exception for protocol violations and invalid state changes."""


class NotFoundError(MadkError):
    """Requested protocol entity does not exist."""


class ConflictError(MadkError):
    """A revision, ownership, or concurrency conflict occurred."""


class PolicyViolation(MadkError):
    """An operation violates an explicit MADK policy."""


class InvalidTransition(MadkError):
    """An entity cannot make the requested state transition."""


class AssignmentPacketMissing(NotFoundError):
    """The assignment event may precede the immutable packet."""


class AssignmentCommentMissing(PolicyViolation):
    """The assignment packet may precede the Issue comment."""
