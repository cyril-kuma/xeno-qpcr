"""Marker for behaviour that the roadmap (design section 9) schedules for a later phase."""


class NotImplementedInPhase(NotImplementedError):  # noqa: N818 - reads better as a sentence
    """Raised by every Phase 1+ entry point; the strict-xfail acceptance stubs expect exactly this."""

    def __init__(self, phase: int, what: str):
        super().__init__(f"{what} is scheduled for Phase {phase} (design section 9); Phase 0 ships only the "
                         "skeleton, `fixture generate|verify` and `schema emit`.")
        self.phase = phase
        self.what = what


def todo(phase: int, what: str):
    """Raise `NotImplementedInPhase`; used as the body of every skeleton function."""
    raise NotImplementedInPhase(phase, what)
