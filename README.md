# Surveillance d'annonces Complétude

Bot Python qui envoie une alerte e-mail lorsqu'une annonce de cours Complétude est publiée dans une des villes choisies.

## Version Docker avec interface web

L'interface permet de configurer les villes, les identifiants Complétude, l'adresse de recherche, les paramètres e-mail et l'intervalle de vérification. La configuration reste enregistrée dans le volume Docker même après redémarrage. Les paramètres du bot, dont les identifiants et mots de passe, sont chiffrés avec la clé `CONFIG_ENCRYPTION_KEY`.

### Démarrage

1. Installer Docker et Docker Compose.
2. Créer le fichier local `.env` :

   ```powershell
   Copy-Item .env.example .env
   ```

3. Générer les trois secrets nécessaires :

   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   python -c "import base64, secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
   ```

   Utiliser une valeur générée pour `ADMIN_PASSWORD`, une autre pour `APP_SECRET_KEY` et la clé Fernet pour `CONFIG_ENCRYPTION_KEY` dans `.env`. Ne pas partager ni versionner ce fichier.

4. Construire et démarrer le service :

   ```powershell
   docker compose up -d --build
   ```

5. Ouvrir `http://<adresse-du-serveur>:8081`, se connecter avec `ADMIN_PASSWORD`, puis remplir les paramètres dans l'interface.

Le port publié par Docker est défini par `APP_PORT` dans `.env` (8081 par défaut). Le port interne du conteneur est également 8081.

Les paramètres sont conservés dans le volume Docker `alerte-data`. Sauvegarder ce volume ainsi que les valeurs `APP_SECRET_KEY` et `CONFIG_ENCRYPTION_KEY` : sans ces clés, les mots de passe enregistrés ne pourront pas être récupérés.

L'interface est protégée par mot de passe, les formulaires utilisent une protection CSRF et les tentatives de connexion sont limitées en mémoire. Au début, ne rendre le port accessible que sur le réseau privé et ne pas rediriger le port 8081 depuis le routeur. Avant toute exposition sur Internet, utiliser un reverse proxy configuré en HTTPS avec sa propre limitation des tentatives, définir `COOKIE_SECURE=true` et `BIND_ADDRESS=127.0.0.1` dans `.env`, puis redémarrer le service. Conserver un mot de passe administrateur fort et mettre en place les règles réseau et sauvegardes adaptées.

## Exécution locale du script

1. Installer les dépendances : `pip install -r requirements.txt`
2. Installer Chromium : `python -m playwright install chromium`
3. Définir les variables d'environnement décrites ci-dessous, ou les renseigner dans un fichier `.env` local.
4. Lancer une vérification : `python alerte_bot.py`

Le tableau de bord peut aussi être lancé localement avec les variables `ADMIN_PASSWORD`, `APP_SECRET_KEY` et `CONFIG_ENCRYPTION_KEY` définies, puis `python app.py`. Il est disponible sur `http://localhost:8081`. Si tu le lances avec Waitress, utilise `waitress-serve --host=127.0.0.1 --port=8081 app:app`.

## Déploiement historique via GitHub Actions

Le workflow `.github/workflows/workflows.yml` exécute directement le script. Il faut configurer le calendrier `schedule` dans ce fichier et ajouter les secrets de la liste ci-dessous dans **Settings > Secrets and variables > Actions** du dépôt.

**Guide schedule :**
![Guide du calendrier GitHub Actions](resources/shedule_alerte_completude.png)

## Paramètres du bot

- **VILLE_CIBLES** : villes à surveiller, séparées par des virgules
- **EMAIL_SENDER** : adresse e-mail utilisée pour envoyer les alertes
- **EMAIL_PASSWORD** : mot de passe ou mot de passe d'application de l'adresse d'envoi
- **EMAIL_RECIPIENTS** : destinataires des alertes, séparés par des virgules
- **ADRESSE_PERSONNELLE** : adresse utilisée pour trouver les annonces
- **USER_ID** : identifiant de connexion Complétude
- **USER_PASSWORD** : mot de passe de connexion Complétude

L'interface Docker demande ces paramètres dans son formulaire. Pour GitHub Actions et le script local, ils restent fournis sous forme de variables d'environnement.
