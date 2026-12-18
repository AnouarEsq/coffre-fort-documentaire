# Architecture cryptographique

Ce document décrit le cycle de vie de la clé maître et des documents, le format
du fichier chiffré, les contrôles d'intégrité et les hypothèses de sécurité du
prototype.

---

## 1. Principes

| Objectif | Moyen | Fichier(s) |
|---|---|---|
| Confidentialité du contenu | AES-256-GCM (clé 256 bits, nonce 96 bits) | `crypto/crypto.py` |
| Intégrité cryptographique | Tag GCM 128 bits vérifié au déchiffrement | `crypto/crypto.py` |
| Détection de corruption/remplacement | SHA-256 du fichier `.enc` comparé à la base | `src/documents.php` |
| Protection de la clé | Keystore hors code, permissions 0600 ou OpenSSL + variable d'environnement | `crypto/generate_key.py` |
| Séparation contenu/métadonnées | Contenu uniquement sur disque chiffré ; base = métadonnées | `public/upload.php` |
| Traçabilité | Audit append-only | `src/audit.php`, `schema_hardening.sql` |

Aucune primitive cryptographique n'est implémentée à la main : le chiffrement
utilise l'API `cryptography.hazmat.primitives.ciphers.aead.AESGCM`, et la
protection facultative du keystore utilise OpenSSL. La démo utilise une clé brute temporaire.

**Ce qui n'est pas fait :** pas de crypto maison, pas de ECB, pas de nonce
constant, pas de clé dans le code source, pas de mot de passe stocké en clair.

---

## 2. Format d'un fichier `.enc`

Pour un contenu de N octets, les deux formats utilisent la même signature
ASCII. La version est l’octet suivant, à l’offset 4. Les offsets commencent à zéro.

```text
v1   CFV1 | 01 | nonce 12             | chiffré N | tag 16
v2   CFV1 | 02 | key_id 4 | nonce 12  | chiffré N | tag 16
```

- `scripts/seed_demo.php` et la CLI sans `--key-id` produisent du v1.
  Le nonce commence à 5 et le chiffré à 17. Taille totale N + 33.
- `public/upload.php` produit du v2. L’identifiant positif sur quatre octets
  en ordre grand-boutiste commence à 5, le nonce à 9 et le chiffré à 21.
  Taille totale N + 37. Pour l’attestation de 992 octets, le résultat en fait 1 029.
- `crypto/crypto.py` appelle `AESGCM.encrypt` avec un nonce aléatoire et
  l’AAD fixe `coffre-fort-documentaire|document|v1`. La bibliothèque ajoute le tag
  aux 16 derniers octets. `decrypt_file` relit le nonce et le tag sur disque.
- L’empreinte SHA-256 porte sur **tous** les octets du `.enc`, tag inclus.
  Elle est retournée en JSON par le chiffrement et stockée dans `documents.sha256`.
  Elle n’occupe aucun octet dans le fichier. Le champ `sha256` du JSON de
  **déchiffrement** désigne le clair, `sha256_chiffre` désigne le fichier chiffré.
- Le tableau du rapport de novembre, p. 6, inversait le tag et le contenu et
  ajoutait l’empreinte. Le dossier de conception, p. 18, décrivait correctement
  le v1. Aucun changement du format ni réécriture des anciens fichiers.

### Métadonnées en base

| Colonne | Contenu |
|---|---|
| `documents.chemin_chiffre` | `encrypted/<32 hex>.enc` (nom aléatoire, jamais le nom d'origine) |
| `documents.key_id` | NULL en v1, référence logique à `key_versions.key_id` en v2 |
| `key_versions.wrapped_key` | DEK chiffrée (32 octets) suivie du tag de son enveloppe (16 octets) |
| `key_versions.nonce_wrap` | nonce distinct de 12 octets, encodé en 24 caractères hexadécimaux |
| `documents.taille` | taille du fichier **en clair** d'origine |
| `documents.sha256` | SHA-256 du fichier `.enc` complet (hex 64) |
| `documents.nonce` | nonce 12 octets (`BYTEA`) |
| `documents.tag_auth` | tag GCM 16 octets (`BYTEA`) |
| `documents.mime_type` | type MIME réel détecté à l'upload |
| `documents.uploade_par` | clé étrangère utilisateur |

Le nom d'origine est conservé uniquement comme métadonnée d'affichage ; il
n'est jamais utilisé comme chemin de stockage (protection contre le path
traversal et les collisions).

---

## 3. Cycle de vie de la clé maître

```mermaid
flowchart TD
    A[Administrateur] -->|generate_key.py| B{Mode de protection}
    B -->|défaut| C[master.key<br/>32 octets aléatoires<br/>permissions 0600]
    B -->|--openssl| D[master.key.enc<br/>AES-256-CBC + PBKDF2<br/>200 000 itérations]
    D -->|COFFRE_KEY_PASSPHRASE| E[Déverrouillage OpenSSL<br/>au moment de l'usage]
    C --> F[Chargement par crypto.py]
    E --> F
    F --> G[Clé en mémoire du processus Python<br/>durée du chiffrement/déchiffrement]
    G --> H[Processus terminé<br/>clé libérée]
```

### Génération

```powershell
# Mode 1 : fichier brut 0600 (simple, adapté au poste de démo)
python crypto/generate_key.py

# Mode 2 : keystore chiffré par OpenSSL (recommandé si disponible)
$env:COFFRE_KEY_PASSPHRASE = "phrase-de-passe-de-12-caracteres-minimum"
$env:COFFRE_MASTER_KEY_FILE = "$PWD\crypto\keystore\master.key.enc"
python crypto/generate_key.py --openssl
```

Le script :

1. tire 32 octets avec `secrets.token_bytes(32)` (CSPRNG de l'OS) ;
2. écrit le fichier de façon atomique (fichier temporaire + `os.replace`) ;
3. applique `chmod 0600` (POSIX) et documente les ACL Windows ;
4. en mode OpenSSL, chiffre la clé avec :
   ```bash
   openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -md sha256 -salt \
       -in master.key -out master.key.enc \
       -pass env:COFFRE_KEY_PASSPHRASE
   ```
5. vérifie immédiatement que la clé peut être relue ;
6. supprime le fichier brut temporaire ;
7. n'affiche **jamais** la clé, seulement le chemin et l'empreinte du keystore.

### Chargement (ordre de priorité)

1. `COFFRE_MASTER_KEY` : 64 caractères hexadécimaux (variable d'environnement).
2. `COFFRE_MASTER_KEY_FILE` : chemin du keystore.
3. `crypto/keystore/master.key` : emplacement par défaut.

Si le fichier commence par `Salted__`, il est considéré comme un keystore
OpenSSL. La phrase de passe est lue dans `COFFRE_KEY_PASSPHRASE` et passée à
OpenSSL via `-pass env:...` : elle n'apparaît jamais dans la ligne de commande
ni dans les logs.

### Ce que la clé ne doit jamais faire

- être committée (`.gitignore` exclut `crypto/keystore/*`) ;
- être affichée dans une page web ou un journal ;
- être envoyée au navigateur ;
- être stockée dans PostgreSQL.

### Clés par document et rotation

En v1, la clé maître chiffre directement le document. En v2, `encrypt_file`
génère une clé aléatoire de 32 octets par document (DEK). `wrap_dek` la chiffre
avec la clé maître (KEK), AES-256-GCM, un nonce indépendant et l’AAD
`coffre-fort-documentaire|dek|v1`. La base enregistre cette enveloppe,
les métadonnées et UPLOAD dans la même transaction. Seule une enveloppe
au statut `active` est utilisée. `unwrap_dek` contrôle son propre tag.

La rotation n’est pas implémentée. Une future rotation de la clé maître
devrait traiter les fichiers v1 et réenvelopper les DEK v2. La sauvegarde
doit associer base et stockage avec une copie protégée de la clé à part.
Les ACL NTFS doivent être contrôlées sous Windows, où `chmod` ne reproduit
pas les permissions POSIX.

---

## 4. Cycle de vie d'un document

```mermaid
sequenceDiagram
    autonumber
    participant N as Navigateur
    participant P as PHP
    participant F as stockage
    participant X as crypto.py
    participant D as PostgreSQL

    N->>P: POST /upload.php (multipart + CSRF)
    P->>P: session + permission document.upload
    P->>P: extension + MIME finfo + taille <= 10 Mo
    P->>F: déplacement vers storage/uploads/<aléatoire>.upl
    P->>X: proc_open(chiffrer.py, [entrée, sortie, --key-id, id])
    X->>X: DEK aléatoire et nonce de 12 octets
    X->>X: AES-256-GCM avec la DEK puis wrap_dek
    X->>F: écriture atomique <32 hex>.enc (0600)
    X-->>P: JSON {nonce, tag, sha256, chemin, wrapped_key, nonce_wrap}
    P->>D: Transaction key_versions + documents + audit_log(UPLOAD)
    P->>F: suppression immédiate du .upl en clair (finally)
    P-->>N: 302 /dashboard.php
```

### Consultation / téléchargement

```mermaid
sequenceDiagram
    autonumber
    participant N as Navigateur
    participant P as PHP
    participant D as PostgreSQL
    participant X as crypto.py
    participant F as stockage

    N->>P: GET /view.php?id=42
    P->>P: session + permission document.view
    P->>D: SELECT document
    P->>F: lecture .enc
    P->>P: SHA-256(.enc) == documents.sha256 ?
    alt SHA-256 invalide
        P->>D: INSERT audit_log(ACCESS_DENIED, INTEGRITY_CHECK_FAILED)
        P-->>N: 409 Intégrité compromise
    else SHA-256 valide
        P->>D: En v2, chercher l’enveloppe active
        P->>X: dechiffrer.py avec empreinte, identifiant et enveloppe si v2
        X->>X: vérification tag GCM
        alt tag invalide
            P->>D: INSERT audit_log(ACCESS_DENIED, controle_python)
            P-->>N: 409 Intégrité compromise
        else tag valide
            X->>F: fichier temporaire 0600
            P->>D: INSERT audit_log(VIEW / DOWNLOAD)
            P->>N: flux du fichier clair
            P->>F: suppression du temporaire
        end
    end
```

---

## 5. Double contrôle d'intégrité

Deux barrières indépendantes sont appliquées :

1. **SHA-256 du fichier `.enc`**, stocké en base, vérifié par PHP **avant** tout
   déchiffrement. Il détecte une corruption accidentelle, une troncature ou le
   remplacement du fichier par un autre `.enc` valide produit avec la même clé.
2. **Tag GCM**, vérifié par la librairie `cryptography` pendant le déchiffrement. Il
   authentifie le contenu chiffré avec le nonce, la clé et l’AAD. L’en-tête
   complet ne fait pas partie de l’AAD. Le serveur transmet aussi l’identifiant
   attendu à Python pour rejeter un désaccord avec la base avant toute écriture.

Une empreinte publique peut être recalculée. Une copie au tag falsifié reste
refusée même avec une empreinte recalculée. Une substitution coordonnée de
l’ensemble des métadonnées, de l’enveloppe et du fichier sort de ce modèle.
Le tag ne lie pas le contenu à l’identifiant métier du document.

---

## 6. Gestion du nonce

- 12 octets = 96 bits, taille recommandée par NIST SP 800-38D pour GCM.
- Génération par `secrets.token_bytes`, donc CSPRNG de l'OS.
- Aucun compteur, aucune valeur déterministe, aucune réutilisation.
- Stocké avec le document (fichier + base) pour permettre le déchiffrement.
- Test automatisé : 1000 chiffrements du même fichier produisent 1000 nonces
  distincts (`tests/test_crypto.py::test_nonce_uniqueness`).

**Limite théorique :** avec des nonces aléatoires de 96 bits, la probabilité de
collision devient non négligeable autour de 2^32 chiffrements avec la même clé.
Pour ce prototype (< quelques milliers de documents), la marge est énorme. Une
production à grande échelle devrait utiliser un compteur par clé ou changer de
clé avant cette limite.

---

## 7. Menaces couvertes

| Menace | Contre-mesure | Vérification |
|---|---|---|
| Lecture du disque / vol de `.enc` | AES-256-GCM sans clé | Scénario G : copie hors système illisible |
| Modification d'un octet | Tag GCM + SHA-256 | Test automatisé + scénario G |
| Remplacement par un autre `.enc` | SHA-256 en base | `sha256_du_fichier_chiffre` |
| Accès URL directe sans session | `require_login` + log | Scénario G |
| Élévation de privilèges via URL | `require_permission` à chaque page | Scénario G (agent -> view) |
| Injection SQL | PDO préparé partout | Revue de code |
| XSS | `e()` sur toutes les sorties + CSP | Revue de code |
| Fixation de session | `session_regenerate_id(true)` après login | Code + test |
| CSRF | Jeton de session vérifié sur chaque POST | Code |
| Injection de commande | `proc_open` avec tableau d'arguments | `src/crypto_bridge.php` |
| Altération du journal | Triggers append-only | Test SQL |
| Fuite du contenu en clair | Suppression immédiate + temporaires 0600 | Code + inspection disque |

## 8. Menaces hors périmètre / limites

- Compromission de l'hôte pendant le déchiffrement (la clé et le clair sont en
  mémoire du processus) : un HSM/KMS et un serveur dédié réduiraient ce risque.
- Administrateur PostgreSQL malveillant : il peut lire les métadonnées, pas le
  contenu ; il pourrait toutefois désactiver les triggers (séparation des
  privilèges recommandée).
- Perte de la clé maître : les documents deviennent **définitivement**
  illisibles. Une sauvegarde chiffrée hors ligne est indispensable.
- Pas de MFA, pas de contrôle de réutilisation, pas de verrouillage
  de compte : à ajouter en production.
- Le nom original et les métadonnées restent en clair en base (choix assumé du
  sujet : contenu chiffré, métadonnées en base).

---

## 9. Codes d'erreur du module crypto

| Code | Signification | Code de sortie CLI |
|---|---|---|
| `INTEGRITY_CHECK_FAILED` | Tag GCM ou SHA-256 invalide, en-tête altéré | 3 |
| `MASTER_KEY_NOT_FOUND` | Keystore absent | 4 |
| `MASTER_KEY_PASSPHRASE_REQUIRED` | Keystore OpenSSL sans phrase de passe | 4 |
| `MASTER_KEY_UNWRAP_FAILED` | Phrase de passe incorrecte / OpenSSL | 4 |
| `INVALID_FORMAT` | Fichier `.enc` mal formé | 3 |
| `IO_ERROR` | Lecture/écriture impossible | 5 |
| `CRYPTO_TIMEOUT` | Subprocess trop long | 1 (PHP) |

PHP traduit ces codes en réponses HTTP 409 (intégrité) ou 500 (erreur interne)
et journalise les échecs d'intégrité comme `ACCESS_DENIED` avec le motif
`INTEGRITY_CHECK_FAILED`.
