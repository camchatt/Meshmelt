"""Fatal geometry failures that must cross converter fallback boundaries."""

class AdmittedFairReconstructionError(ValueError):
    """An admitted fair family failed integrity; no substitute recovery is allowed."""


class CADContactTimeout(RuntimeError):
    """A CAD candidate could not finish its bounded surface contact check."""
