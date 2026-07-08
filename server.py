"""
Serveur MCP pont vers l'API Sirene (INSEE).
Expose des outils utilisables par Claude pour rechercher des entreprises
et établissements français (SIREN/SIRET) via l'API publique de l'INSEE.

La clé API Sirene est lue depuis la variable d'environnement INSEE_API_KEY
et injectée automatiquement dans chaque requête — elle n'est jamais
transmise à Claude ni visible dans la conversation.
"""

import os
import httpx
from fastmcp import FastMCP

INSEE_API_KEY = os.environ.get("INSEE_API_KEY", "")
BASE_URL = "https://api.insee.fr/api-sirene/3.11"

mcp = FastMCP("Sirene INSEE")


def _headers():
    return {
        "X-INSEE-Api-Key-Integration": INSEE_API_KEY,
        "Accept": "application/json",
    }


@mcp.tool()
def rechercher_entreprise(nom_ou_mots_cles: str, nb_resultats: int = 10) -> str:
    """
    Recherche des entreprises (unités légales) par nom, mots-clés ou dénomination.
    Exemple : "CNIM Systèmes Industriels" ou "Amphenol Provens".
    """
    params = {
        "q": f'denominationUniteLegale:"{nom_ou_mots_cles}"',
        "nombre": nb_resultats,
    }
    with httpx.Client() as client:
        r = client.get(f"{BASE_URL}/siren", headers=_headers(), params=params, timeout=15)
    if r.status_code != 200:
        return f"Erreur INSEE ({r.status_code}): {r.text[:500]}"
    return r.text


@mcp.tool()
def rechercher_par_siren(siren: str) -> str:
    """
    Récupère les informations légales d'une entreprise à partir de son numéro SIREN (9 chiffres).
    """
    with httpx.Client() as client:
        r = client.get(f"{BASE_URL}/siren/{siren}", headers=_headers(), timeout=15)
    if r.status_code != 200:
        return f"Erreur INSEE ({r.status_code}): {r.text[:500]}"
    return r.text


@mcp.tool()
def rechercher_par_siret(siret: str) -> str:
    """
    Récupère les informations d'un établissement à partir de son numéro SIRET (14 chiffres).
    """
    with httpx.Client() as client:
        r = client.get(f"{BASE_URL}/siret/{siret}", headers=_headers(), timeout=15)
    if r.status_code != 200:
        return f"Erreur INSEE ({r.status_code}): {r.text[:500]}"
    return r.text


@mcp.tool()
def rechercher_etablissements(critere: str, nb_resultats: int = 10) -> str:
    """
    Recherche multicritère d'établissements (ex: par activité NAF, commune, nom).
    critere doit suivre la syntaxe de requête Sirene, ex:
    'activitePrincipaleUniteLegale:70.22Z AND codeCommuneEtablissement:13001'
    """
    params = {"q": critere, "nombre": nb_resultats}
    with httpx.Client() as client:
        r = client.get(f"{BASE_URL}/siret", headers=_headers(), params=params, timeout=15)
    if r.status_code != 200:
        return f"Erreur INSEE ({r.status_code}): {r.text[:500]}"
    return r.text


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    # host_origin_protection=False : nécessaire car ce serveur est accédé via un
    # domaine public (Render), pas en local. Sans cela, fastmcp renvoie 421
    # Misdirected Request (protection anti DNS-rebinding conçue pour les serveurs
    # locaux, pas pour un déploiement cloud derrière un reverse proxy).
    mcp.run(
        transport="http",
        host="0.0.0.0",
        port=port,
        host_origin_protection=False,
    )
