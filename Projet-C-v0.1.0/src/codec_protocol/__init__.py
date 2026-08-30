"""Contrat de codec partagé entre moteur causal et llm_work."""
from .guard import blocking_expression_violations, expression_violations
from .version import PROTOCOL_VERSION, __version__
__all__ = ["blocking_expression_violations", "expression_violations", "PROTOCOL_VERSION", "__version__"]
