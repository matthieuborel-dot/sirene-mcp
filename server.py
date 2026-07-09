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


def _construire_requete(codes_naf, departements, tranches_effectif, actives_uniquement=True):
    """Construit la requête Sirene q= à partir de listes de critères."""
    clauses_periode = []
    if codes_naf:
        naf_clause = " OR ".join(f'activitePrincipaleEtablissement:{c}' for c in codes_naf)
        clauses_periode.append(f"({naf_clause})")
    if actives_uniquement:
        clauses_periode.append("etatAdministratifEtablissement:A")

    partie_periode = f"periode({' AND '.join(clauses_periode)})" if clauses_periode else ""

    autres_clauses = []
    if departements:
        dep_clause = " OR ".join(f'codePostalEtablissement:{d}*' for d in departements)
        autres_clauses.append(f"({dep_clause})")
    if tranches_effectif:
        tr_clause = " OR ".join(f'trancheEffectifsEtablissement:{t}' for t in tranches_effectif)
        autres_clauses.append(f"({tr_clause})")

    toutes_clauses = [c for c in [partie_periode] + autres_clauses if c]
    return " AND ".join(toutes_clauses)


# Champs allégés retournés pour l'export en masse (au lieu du JSON complet INSEE,
# qui inclut tout l'historique des périodes et sature le contexte de conversation).
CHAMPS_EXPORT = ",".join([
    "siren", "siret", "denominationUniteLegale", "trancheEffectifsUniteLegale",
    "categorieEntreprise", "activitePrincipaleUniteLegale", "etatAdministratifUniteLegale",
    "numeroVoieEtablissement", "typeVoieEtablissement", "libelleVoieEtablissement",
    "codePostalEtablissement", "libelleCommuneEtablissement", "etablissementSiege",
])


@mcp.tool()
def exporter_etablissements(
    codes_naf: list[str],
    departements: list[str] | None = None,
    tranches_effectif: list[str] | None = None,
    curseur: str = "*",
    nb_resultats: int = 1000,
) -> str:
    """
    Export en masse d'établissements, avec champs allégés et pagination par curseur
    (pour construire de grandes listes de prospection, ex: 1000-2000 entreprises).

    - codes_naf : liste de codes NAF exacts, ex: ["25.62B", "28.11Z", "30.30Z"]
    - departements : liste de numéros de département (2 chiffres), ex: ["13", "83", "84"].
      Laisser vide ou omettre pour une recherche sur toute la France (recommandé pour le
      national : inclure tous les départements ferait dépasser la taille max de requête).
    - tranches_effectif : liste de codes tranche Sirene à inclure. Grille officielle INSEE :
      21=50-99, 22=100-199, 31=200-249, 32=250-499, 41=500-999, 42=1000-1999,
      51=2000-4999, 52=5000-9999, 53=10000+. Pour "plus de 100 salariés", utiliser
      ["22","31","32","41","42","51","52","53"]. Si non fourni, pas de filtre sur l'effectif.
    - curseur : "*" pour le premier appel. Pour la page suivante, reprendre la valeur
      "curseurSuivant" retournée par l'appel précédent.
    - nb_resultats : nombre de résultats par page (max recommandé 1000).

    Retourne un JSON avec : total (nombre total de résultats pour la requête),
    curseurSuivant (à réutiliser pour paginer), et etablissements (liste allégée).
    """
    q = _construire_requete(codes_naf, departements, tranches_effectif)
    params = {
        "q": q,
        "nombre": nb_resultats,
        "curseur": curseur,
        "champs": CHAMPS_EXPORT,
    }
    with httpx.Client() as client:
        r = client.get(f"{BASE_URL}/siret", headers=_headers(), params=params, timeout=30)
    if r.status_code == 404:
        return '{"total": 0, "curseurSuivant": null, "etablissements": []}'
    if r.status_code != 200:
        return f"Erreur INSEE ({r.status_code}): {r.text[:500]} | requete: {q}"

    data = r.json()
    header = data.get("header", {})
    etabs = data.get("etablissements", [])

    resultats_allegees = []
    for e in etabs:
        ul = e.get("uniteLegale", {}) or {}
        adr = e.get("adresseEtablissement", {}) or {}
        resultats_allegees.append({
            "siren": e.get("siren"),
            "siret": e.get("siret"),
            "denomination": ul.get("denominationUniteLegale"),
            "naf": ul.get("activitePrincipaleUniteLegale"),
            "tranche_effectif": ul.get("trancheEffectifsUniteLegale"),
            "categorie_entreprise": ul.get("categorieEntreprise"),
            "adresse": " ".join(filter(None, [
                adr.get("numeroVoieEtablissement"),
                adr.get("typeVoieEtablissement"),
                adr.get("libelleVoieEtablissement"),
            ])),
            "code_postal": adr.get("codePostalEtablissement"),
            "commune": adr.get("libelleCommuneEtablissement"),
            "siege": e.get("etablissementSiege"),
        })

    import json
    return json.dumps({
        "total": header.get("total", 0),
        "curseurSuivant": header.get("curseurSuivant"),
        "nombre_retourne": len(resultats_allegees),
        "etablissements": resultats_allegees,
    }, ensure_ascii=False)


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
