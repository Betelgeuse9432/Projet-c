def correction_prompt(violations: list[str]) -> str:
    if not violations:
        return ""

    details = "\n".join(
        f"- {violation}"
        for violation in violations
    )

    return f"""

La sortie précédente a été rejetée.

Violations détectées :
{details}

Produis une nouvelle réalisation de la même intention.
Ne change ni l'intention, ni le contenu autorisé, ni le destinataire.
Retourne uniquement le JSON demandé."""