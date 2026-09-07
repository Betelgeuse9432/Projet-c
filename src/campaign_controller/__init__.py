"""Contrôleur générique de campagnes de calcul Projet C."""

from .core import CampaignConfig, CampaignController, load_status, request_stop, verify_campaign
from .version import __version__

__all__ = [
    "CampaignConfig",
    "CampaignController",
    "load_status",
    "request_stop",
    "verify_campaign",
    "__version__",
]
