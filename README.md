# Coffre-fort documentaire sécurisé

Un agent peut déposer une attestation sans pouvoir la relire. Un médecin peut la consulter, un auditeur peut retrouver les accès et un administrateur peut retirer la pièce. Ce prototype montre comment appliquer ces droits côté serveur et détecter une altération avant de restituer un fichier.

**Projet de stage de 2e année du cycle ingénieur à l’UIASS, réalisé pour la Fondation Cheikh Zaïd.**

[Démo guidée](docs/DEMARRAGE_RAPIDE.md) · [Architecture cryptographique](docs/ARCHITECTURE_CRYPTO.md) · [Résultats des tests](docs/recette-2026-12-17.txt) · [Licence MIT](LICENSE)

![Écran de connexion du coffre-fort documentaire](docs/captures/01_connexion.png)

## Essayer le projet sous Windows

Le lanceur démarre un environnement temporaire sur la boucle locale. Il n’utilise ni le fichier `.env` du dépôt, ni la base existante, ni les clés ou les documents du poste. Utiliser exclusivement des données fictives.

| Composant | Configuration vérifiée |
|---|---|
| PHP 8.3 | `php` dans le PATH, avec `pdo_pgsql`, `fileinfo`, `mbstring` et `session` |
| Python 3.12 | Bibliothèque `cryptography` installée via `requirements.txt` |
| PostgreSQL 17 | Binaires `initdb.exe`, `pg_ctl.exe` et `postgres.exe` dans `%USERPROFILE%\pgportable\bin` ou dans `PG_BIN` |
| OpenSSL | Facultatif pour protéger le fichier de clé maître. La démo crée une clé brute temporaire. |

```powershell
git clone https://github.com/AnouarEsq/coffre-fort-documentaire.git
Set-Location coffre-fort-documentaire
python -m pip install -r requirements.txt
python scripts/demo_locale.py
```

Ouvrir [le coffre local](http://127.0.0.1:8017) dans Brave. Le terminal affiche les comptes de test et le chemin du fichier `attestation-jury.pdf`. Suivre le [parcours en quatre rôles](docs/DEMARRAGE_RAPIDE.md). Si le port est occupé, utiliser `python scripts/demo_locale.py --port 8018`.

**Arrêt** — Appuyer sur Entrée dans le terminal du lanceur. Les serveurs s’arrêtent et le dossier temporaire est supprimé. Les éventuelles copies téléchargées par le navigateur restent sur le poste.

## Droits appliqués côté serveur

| Permission | Agent | Médecin | Auditeur | Administrateur |
|---|:---:|:---:|:---:|:---:|
| `document.upload` | Oui | Oui | — | Oui |
| `document.view` | — | Oui | — | Oui |
| `document.download` | — | Oui | — | Oui |
| `document.delete` | — | — | — | Oui |
| `audit.read` | — | — | Oui | Oui |
| `user.manage` | — | — | — | Oui |

La [matrice SQL](schema_coffre_fort.sql) définit onze autorisations. [Le contrôle PHP](src/rbac.php) s’exécute aussi lors d’un appel direct à une URL. Le bouton **Déverrouiller** affiche les actions disponibles. Il ne donne aucun droit supplémentaire.

## Parcours d’une pièce

```mermaid
flowchart LR
  U["Navigateur"] -->|"Requête HTTP"| P["PHP · public/"]
  P -->|"PDO"| D[("PostgreSQL")]
  P -->|"proc_open et JSON"| C["Python · AES-256-GCM"]
  C -->|"Lecture et écriture"| S["storage/encrypted/"]
  K["Clé maître hors racine web"] --> C
```

1. **Dépôt.** [upload.php](public/upload.php) vérifie la session, les droits, le jeton CSRF, la taille, l’extension et le type MIME. La limite par défaut est de 10 Mio. Le serveur accepte les PDF, les images et les [formats bureautiques autorisés](src/documents.php).
2. **Chiffrement.** [crypto.py](crypto/crypto.py) crée une clé par document et la protège avec la clé maître. La base enregistre la clé enveloppée, les métadonnées et `UPLOAD` dans une même transaction. Le bloc `finally` supprime le temporaire en clair.
3. **Lecture.** [documents.php](src/documents.php) compare le SHA-256 du fichier à la valeur en base. Python vérifie à nouveau l’empreinte, le format, la référence de clé et les tags GCM. Un échec d’intégrité provoque un refus 409 sans restitution du contenu.
4. **Retrait.** [delete.php](public/delete.php) marque le document comme retiré et journalise `DELETE` avant de tenter l’effacement du fichier. Le journal conserve sa référence. Une consultation ultérieure autorisée renvoie 410.
5. **Audit.** [audit.php](public/audit.php) filtre les événements par date, acteur, action, document et IP. Des [déclencheurs PostgreSQL](schema_hardening.sql) bloquent `UPDATE`, `DELETE` et `TRUNCATE` sur le journal.

### Format des fichiers chiffrés

| Version | Champs dans l’ordre, tailles en octets | Usage |
|---|---|---|
| v1 | `CFV1` (4), `01` (1), nonce (12), contenu chiffré (N), tag (16) | Fichiers historiques et exemples de démonstration |
| v2 | `CFV1` (4), `02` (1), `key_id` (4), nonce (12), contenu chiffré (N), tag (16) | Nouveaux dépôts web |

Le SHA-256 couvre tout le `.enc`, tag inclus. Il est stocké dans `documents.sha256` en 64 caractères hexadécimaux. Seul le tag termine le fichier. Voir [la gestion des clés et les limites du format](docs/ARCHITECTURE_CRYPTO.md).

## Vérification reproductible

Depuis la racine, après avoir arrêté la démo interactive, exécuter la commande suivante.

```powershell
python scripts/demo_locale.py --tests
```

| Campagne du 17 décembre 2026 | Réussis | Échoués | Ignorés |
|---|---:|---:|---:|
| [Formats, intégrité, clés et interface CLI](tests/test_crypto.py) | 19 | 0 | 0 |
| [HTTP, sessions, droits et audit](tests/http_security_tests.py) | 27 | 0 | 0 |
| [Parcours complet et cas d’erreur](tests/test_parcours.py) | 8 | 0 | 0 |
| **Total automatisé** | **54** | **0** | **0** |

La dernière suite vérifie les 24 combinaisons rôle-action dans un seul test. Un autre scénario falsifie le tag d’une copie et recalcule son empreinte. La consultation et le téléchargement sont refusés. [Consulter le relevé de cette exécution](docs/recette-2026-12-17.txt).

Le [rapport de novembre](docs/RAPPORT_TESTS.md) concerne une campagne antérieure. Les six contrôles manuels d’interface M05 à M10 n’ont pas été rejoués intégralement en décembre.

## Installation persistante et limites

Pour une installation séparée, suivre le [guide d’installation](docs/INSTALLATION.md). Les nouveaux dépôts nécessitent [schema_extensions.sql](schema_extensions.sql). Les scripts `init_db.php` et `seed_demo.php` peuvent modifier des comptes existants. Sauvegarder la base, les fichiers et la clé maître séparément avant toute intervention.

Le projet est un prototype pédagogique. Les comptes de démonstration sont publics. Les métadonnées restent lisibles en base et le médecin a accès à toutes les pièces actives. Une mise en service réelle nécessiterait notamment une politique d’accès par dossier, HTTPS, une authentification renforcée, la rotation des clés et des essais de restauration.

[Interface et accessibilité](docs/DESIGN_SYSTEM.md) · [Animations et fonctionnement sans JavaScript](docs/INTERFACE_ANIMATIONS.md) · [Code du lanceur](scripts/demo_locale.py)
