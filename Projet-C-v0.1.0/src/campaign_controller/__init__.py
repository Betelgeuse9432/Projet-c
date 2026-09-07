"""Contrôleur générique de campagnes de calcul Projet C."""

from .core import CampaignConfig, CampaignController, load_status, request_stop, verify_campaign

__all__ = ["CampaignConfig", "CampaignController", "load_status", "request_stop", "verify_campaign"]
