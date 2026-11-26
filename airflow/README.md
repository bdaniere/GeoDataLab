# Découvrir Airflow avec GeoDataLab

Cet environnement Docker est destiné à **l'apprentissage local**, pas à la
production. Un **DAG** décrit des tâches et leurs dépendances ; le
**scheduler** décide quand les lancer ; l'**executor** les exécute. Une
exécution du DAG possède ses propres états et journaux, visibles dans
l'interface Airflow.

Le fichier Compose existant démarre les services Airflow avec le profil
`airflow`. Ils utilisent le serveur PostGIS existant et une base distincte
`geodatalab_airflow` pour leurs métadonnées, avec un rôle dédié. La base métier
reste séparée logiquement. L'historique des ingestions existe dans le schéma
`ingestion_meta` de la base métier ; les journaux détaillés des tâches Airflow
sont conservés dans le volume `airflow_logs`, et non dans ce schéma.

> **Sécurité :** le scheduler et le conteneur de sauvegarde accèdent au socket
> Docker. Celui-ci donne un contrôle étendu sur le démon Docker et
> potentiellement sur l'hôte. N'utilisez que des DAGs de confiance et
> n'exposez pas cet environnement à Internet. L'interface écoute uniquement
> sur `127.0.0.1`.

> **Données :** les configurations chaleur et gaz utilisent `overwrite`. Leurs
> exécutions peuvent remplacer `raw_data.consommation_froid_chaud_iris_2025`
> et `raw_data.consommation_gaz_iris_2025`. Le modèle dbt reconstruit aussi sa
> table staging. Vérifiez la cible avant de déclencher un DAG.

## 1. Préparer l'environnement

Prérequis : Docker et Docker Compose, accès au démon Docker local sur Linux,
connexion Internet, espace disque et mémoire suffisants. La documentation
Airflow indique au moins 4 Go disponibles pour Docker, idéalement 8 Go.
Le port 8082 doit être libre ; sinon, renseignez `AIRFLOW_PORT` dans
`docker/.env`. GeoServer continue d'utiliser 8080.

Depuis la racine du dépôt, si `docker/.env` n'existe pas, copiez
`docker/.env.example` vers `docker/.env` et renseignez PostgreSQL et GeoServer.
Conservez ce fichier privé : il est ignoré par Git.
Ajoutez ensuite les variables suivantes dans `docker/.env`. Générez une
valeur différente pour chaque mot de passe et pour le secret JWT. La valeur
`AIRFLOW_DB_PASSWORD` doit être hexadécimale car elle est insérée dans une URL
de connexion.

```text
AIRFLOW_DB_PASSWORD=<valeur hexadécimale>
AIRFLOW_ADMIN_PASSWORD=<mot de passe de l'interface>
AIRFLOW_FERNET_KEY=<clé Fernet>
AIRFLOW_JWT_SECRET=<secret JWT>
```

`openssl rand -hex 32` génère un secret hexadécimal ;
`openssl rand -base64 32 | tr '+/' '-_'` génère une clé Fernet. Exécutez les
commandes séparément et reportez leurs résultats dans le fichier privé. Le
compte de l'interface est `airflow` par défaut ; `AIRFLOW_ADMIN_USER` permet
de le modifier avant l'initialisation. Ne partagez pas ces valeurs.

Gardez ces valeurs entre les redémarrages. Changer
`AIRFLOW_DB_PASSWORD` dans le fichier ne modifie pas automatiquement le
mot de passe du rôle PostgreSQL déjà créé.

Le lanceur `docker/compose.sh` calcule automatiquement les chemins du projet,
l'identifiant utilisateur et le groupe du socket Docker, puis les transmet à
Compose. Il crée au besoin le dossier `backups/` avec des permissions privées.
Un dossier déjà présent conserve ses permissions : vérifiez qu'il est privé.

Ces chemins sont ceux de l'hôte : le démon Docker les utilise pour monter les
configurations en lecture seule et écrire les sauvegardes. La configuration
suppose un démon Docker local avec le socket Linux standard. Le répertoire
`backups/` est ignoré par Git. Les variables `GEODATALAB_DB_ENV_FILE` et
`GEODATALAB_BACKUP_DIR` permettent toujours de choisir d'autres chemins si
nécessaire.

## 2. Construire et démarrer

Depuis la racine du dépôt :

```bash
sh docker/compose.sh --profile airflow --profile tools build ingestion dbt airflow-api
sh docker/compose.sh --profile airflow up -d postgis airflow-api airflow-scheduler airflow-dag-processor airflow-triggerer
sh docker/compose.sh --profile airflow ps -a
```

Au premier démarrage, `airflow-db-init` crée si nécessaire le rôle et la base
Airflow sur le serveur PostGIS ; l'utilisateur PostgreSQL du fichier `.env`
doit donc pouvoir créer des rôles et des bases. `airflow-init` initialise
ensuite les métadonnées et un pool à une place. Les deux services
d'initialisation doivent se terminer avec le code 0. En cas d'erreur :

```bash
sh docker/compose.sh --profile airflow logs airflow-db-init airflow-init
```

L'interface est accessible à <http://localhost:8082> avec les identifiants
configurés. Les DAGs sont initialement en pause, sans calendrier et sans
rattrapage : activez-les puis déclenchez-les manuellement.

Dans `premiere_ingestion`, `schedule=None` désactive le déclenchement
automatique : `None` est une valeur Python, sans guillemets. À l'inverse,
`schedule="@once"` programme une exécution unique en plus d'éventuels
déclenchements manuels. Les anciennes exécutions restent visibles après un
changement de calendrier.

## 3. Premier exercice : ingestion et nouvelle tentative

Dans l'interface, déclenchez `premiere_ingestion`. La tâche `verifier_source`
vérifie d'abord que l'URL HTTP répond ; elle effectue au maximum deux nouvelles
tentatives, espacées de 30 secondes. Une vérification HEAD réussie ne garantit
pas que le téléchargement ou le chargement réussiront ensuite.

La tâche `telecharger_et_importer` exécute le script avec la configuration
chaleur. Elle ne bénéficie **pas** de nouvelles tentatives automatiques : les
garanties de reprise après interruption d'un chargement `overwrite` ne sont
pas supposées acquises. En cas d'échec, lisez les logs et vérifiez la table
avant de relancer.

Pour contrôler la destination :

```bash
sh docker/compose.sh exec postgis \
  sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT count(*) FROM raw_data.consommation_froid_chaud_iris_2025;"'
```

Les fichiers JSON sont montés en lecture seule et relus à chaque exécution.
Après modification du code ou des dépendances de l'ingestion, reconstruisez
son image avec la commande `build` ci-dessus.

## 4. Deuxième exercice : plusieurs sources et dbt

`ingestions_et_dbt` vérifie puis charge séquentiellement la chaleur et le gaz,
avant d'exécuter :

```text
dbt build --select stg_consommation_froid_chaud_iris_2025
```

Cette sélection construit le modèle staging chaleur et ses tests dbt ; elle ne
construit pas les modèles intermediate ni ceux du gaz. Ils nécessitent d'autres
sources ou modèles et pourront faire l'objet d'un exercice ultérieur. Si une
étape échoue, les étapes dépendantes ne démarrent pas. Une tâche verte signifie
qu'elle a réussi ; une tâche rouge signale une erreur à lire dans ses logs.

Les tâches d'import, dbt et sauvegarde partagent un pool Airflow à une place
pour éviter leurs écritures simultanées. Ne lancez pas plusieurs DAGs
d'ingestion en même temps : le pool ne garantit pas une isolation globale entre
les différentes étapes de deux exécutions et ne contrôle pas les commandes
lancées en dehors d'Airflow.

## 5. Troisième exercice : sauvegarder et restaurer

Pour créer manuellement un dump PostgreSQL au format personnalisé dans le
répertoire par défaut, depuis la racine du dépôt :

```bash
sh docker/postgres/backup.sh "$PWD/backups"
```

Le script contrôle que l'archive peut être lue par `pg_restore` avant de
l'enregistrer. Le DAG `sauvegarde_postgis` permet de déclencher la même
sauvegarde depuis l'interface : il reste manuel, sans calendrier ni rétention
automatique. La première exécution télécharge l'image Docker CLI si nécessaire.

Pour tester une restauration, choisissez le chemin d'une archive et un nom
de base **nouveau** commençant par `geodatalab_restore_` :

```bash
sh docker/postgres/restore.sh "$PWD/backups/NOM_DU_FICHIER.dump" geodatalab_restore_essai
```

Le script crée cette base distincte sur le même serveur, restaure sans les
propriétaires ni privilèges d'origine, puis vérifie PostGIS et compte les
tables par schéma. Il ne supprime ni n'écrase une base existante. En cas
d'échec, une base partielle peut rester présente ; vérifiez-la avant toute
intervention. Comparez ensuite les tables et les nombres de lignes attendus
avec ceux de la base métier. Les rôles et privilèges globaux ne sont pas
sauvegardés par `pg_dump`.

Le dump concerne la **base métier uniquement**, pas la base de métadonnées
Airflow ni les logs. Un volume Docker n'est pas une sauvegarde et une copie
sur le même disque ne protège pas de sa perte. Pour un usage plus durable,
prévoir aussi des copies externes, une rétention et des sauvegardes des
métadonnées et configurations Airflow.

## 6. Arrêter Airflow

Pour arrêter uniquement Airflow, sans effacer de volumes ni arrêter PostGIS
ou GeoServer :

```bash
sh docker/compose.sh --profile airflow stop airflow-api airflow-scheduler airflow-dag-processor airflow-triggerer
```

Références : [Airflow avec Docker Compose](https://airflow.apache.org/docs/apache-airflow/stable/howto/docker-compose/index.html),
[LocalExecutor](https://airflow.apache.org/docs/apache-airflow/stable/core-concepts/executor/local.html),
[pg_dump](https://www.postgresql.org/docs/16/app-pgdump.html) et
[pg_restore](https://www.postgresql.org/docs/16/app-pgrestore.html).
