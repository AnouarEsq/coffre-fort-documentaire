# Démonstration locale en cinq minutes

## 1. Démarrer un coffre temporaire

Les [prérequis Windows](../README.md#essayer-le-projet-sous-windows) doivent être installés. Dans PowerShell, depuis la racine du dépôt, lancer la commande suivante.

```powershell
python scripts/demo_locale.py
```

Le lanceur crée une copie de travail dans `%TEMP%`. Il démarre PostgreSQL sur un port local libre et PHP sur le port 8017. La clé, le stockage, les sessions et la base sont réservés à cette instance. La préparation peut prendre quelques dizaines de secondes.

Attendre **Démo isolée**, ouvrir <http://127.0.0.1:8017> dans Brave et garder le terminal ouvert. Copier le chemin du fichier `attestation-jury.pdf` affiché par le lanceur.

## 2. Suivre la même attestation

Ces comptes sont publics. Les utiliser uniquement en local, sur des données fictives. Cliquer sur **Déconnexion** entre deux rôles.

| Rôle | Adresse | Mot de passe de test |
|---|---|---|
| Agent | `agent@test.com` | `Agent#2026!` |
| Médecin | `medecin@test.com` | `Medecin#2026!` |
| Auditeur | `auditeur@test.com` | `Auditeur#2026!` |
| Administrateur | `admin@test.com` | `Admin#2026!` |

1. **Agent.** Choisir *Déposer*, sélectionner le PDF puis *Chiffrer et déposer*. Relever son numéro dans le tableau. Trois exemples sont préchargés, la première pièce ajoutée reçoit donc le numéro 4.
2. **Refus.** Toujours comme agent, ouvrir `/view.php?id=4` en adaptant le numéro. Le serveur renvoie 403. Revenir au tableau de bord.
3. **Médecin.** Sur la ligne de l’attestation, choisir *Déverrouiller* puis *Consulter*. Vérifier la référence `JURY-2026-017`. Revenir au tableau et utiliser *Télécharger*.
4. **Auditeur.** Dans *Journal*, choisir le numéro dans *Document* puis *Filtrer*. Lire les événements de bas en haut. Déplier *Voir le JSON* sur le refus pour identifier le motif `RBAC`.
5. **Administrateur.** Retirer uniquement le PDF fictif. Filtrer à nouveau le journal et retrouver `DELETE`. La consultation du document retiré renvoie 410 à un utilisateur habilité.

## 3. Arrêter et vérifier l’intégrité

Appuyer sur **Entrée** dans le terminal du lanceur. PHP et l’instance PostgreSQL temporaire s’arrêtent. Le répertoire de démonstration est supprimé. Les copies éventuellement enregistrées par le navigateur restent sur le poste.

```powershell
python scripts/demo_locale.py --tests
```

La recette démarre un autre environnement temporaire et l’arrête à la fin. Elle ne nécessite aucune modification manuelle des fichiers. Deux vérifications utilisent des copies.

- **T12** modifie un octet du fichier chiffré. L’empreinte diffère, le serveur répond 409 et l’original redevient lisible après restauration.
- **R07** modifie le tag et recalcule l’empreinte de la copie. La lecture et le téléchargement échouent avec le statut 409. Le serveur ne livre aucun PDF. La source reste intacte.

Le [relevé du 17 décembre](recette-2026-12-17.txt) donne les résultats et le nombre de tests. Les nonces et les empreintes changent à chaque lancement.

## Dépannage

| Symptôme | Action |
|---|---|
| Port 8017 occupé | Exécuter `python scripts/demo_locale.py --port 8018` et suivre l’adresse affichée. |
| PostgreSQL introuvable | Définir `$env:PG_BIN` avec le chemin du dossier contenant `initdb.exe`, `pg_ctl.exe` et `postgres.exe`. |
| Pilote PostgreSQL manquant | Vérifier `php -m` et activer `pdo_pgsql` dans le fichier indiqué par `php --ini`. |
| Module Python manquant | Exécuter `python -m pip install -r requirements.txt` avec le même interpréteur. |
| Visionneuse vide | Utiliser Brave ou ouvrir le fichier reçu par *Télécharger*. |

Pour conserver des données entre deux lancements, consulter le [guide d’installation séparé](INSTALLATION.md). Les scripts `demarrer.ps1` et `arreter.ps1` concernent l’instance persistante.
