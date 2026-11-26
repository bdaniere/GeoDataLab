# Orchestration Airflow

Airflow orchestre les ingestions, les transformations dbt et les sauvegardes
de GeoDataLab. Un **DAG** décrit une suite de tâches et leurs dépendances ; le
scheduler organise leur exécution et l'interface affiche leur état et leurs
journaux. Cet environnement Docker est destiné à un usage local, pas à la
production.

## DAGs disponibles

| DAG | Rôle | Exécution |
| --- | --- | --- |
| `ingestion_batch` | Ingère toutes les configurations JSON disponibles, avec un parallélisme limité. | Manuelle |
| `dbt_build` | Construit et teste l'ensemble du projet dbt sans relancer les ingestions. | Manuelle |
| `full_pipeline` | Enchaîne toutes les ingestions, le build dbt complet et une sauvegarde. | Manuelle |
| `ingestions_et_dbt` | Ingère séquentiellement les données chaleur, gaz et électricité, puis lance une sélection de modèles et tests dbt. | Manuelle |
| `sauvegarde_postgis` | Sauvegarde la base de données métier. | Manuelle |

Les DAGs sont sans calendrier (`schedule=None`) et sans rattrapage.
Ils ne sont donc pas lancés automatiquement. Le détail de chacun est présenté
dans la section [Fonctionnement des DAGs](#fonctionnement-des-dags).

> **Attention aux données :** les configurations chaleur, gaz et électricité
> utilisent `overwrite` et peuvent remplacer leurs tables dans `raw_data`.
> dbt reconstruit également les modèles sélectionnés. Vérifiez la base cible
> et les modes d'import avant toute exécution.

## Prérequis et configuration

- Docker et Docker Compose, avec accès au démon Docker local sur Linux.
- Connexion Internet et espace disque suffisant pour les données et les images.
- Au moins 4 Go de mémoire disponibles pour Docker, idéalement 8 Go.
- Port `8082` disponible ; sinon, définissez `AIRFLOW_PORT` dans `docker/.env`.
  GeoServer continue d'utiliser le port `8080`.

Depuis la racine du dépôt, si `docker/.env` n'existe pas, copiez
`docker/.env.example` vers `docker/.env` et renseignez PostgreSQL et GeoServer.
Ce fichier est ignoré par Git : gardez-le privé. Renseignez également :

```text
AIRFLOW_DB_PASSWORD=<valeur hexadécimale>
AIRFLOW_ADMIN_PASSWORD=<mot de passe de l'interface>
AIRFLOW_FERNET_KEY=<clé Fernet>
AIRFLOW_JWT_SECRET=<secret JWT>
```

Générez une valeur différente pour chaque mot de passe et pour le secret JWT.
La valeur `AIRFLOW_DB_PASSWORD` doit être hexadécimale car elle est insérée dans
une URL de connexion. `openssl rand -hex 32` génère un secret hexadécimal ;
`openssl rand -base64 32 | tr '+/' '-_'` génère une clé Fernet. Exécutez les
commandes séparément et reportez leurs résultats dans le fichier privé.

L'identifiant de l'interface est `airflow` par défaut. Il peut être modifié
avec `AIRFLOW_ADMIN_USER` avant l'initialisation ; le mot de passe est celui
de `AIRFLOW_ADMIN_PASSWORD`. Conservez ces valeurs entre les redémarrages :
modifier `AIRFLOW_DB_PASSWORD` dans le fichier ne change pas automatiquement
le mot de passe du rôle PostgreSQL déjà créé.

Le lanceur `docker/compose.sh` transmet à Compose les chemins du projet et
les identifiants nécessaires au socket Docker. Il crée au besoin `backups/`
avec des permissions privées, sans modifier celles d'un dossier existant.
Les variables `GEODATALAB_DB_ENV_FILE` et `GEODATALAB_BACKUP_DIR` permettent
de choisir d'autres chemins sur l'hôte.

> **Sécurité :** le scheduler et le conteneur de sauvegarde accèdent au socket
> Docker, qui donne un contrôle étendu sur le démon et potentiellement sur
> l'hôte. N'utilisez que des DAGs de confiance et n'exposez pas cet
> environnement à Internet. L'interface écoute uniquement sur `127.0.0.1`.

## Démarrer Airflow

Exécutez les commandes suivantes depuis la racine du dépôt :

```bash
sh docker/compose.sh --profile airflow --profile tools build ingestion dbt airflow-api
sh docker/compose.sh --profile airflow up -d postgis airflow-api airflow-scheduler airflow-dag-processor airflow-triggerer
sh docker/compose.sh --profile airflow ps -a
```

Au premier démarrage, `airflow-db-init` crée si nécessaire un rôle et une base
de métadonnées `geodatalab_airflow` sur le serveur PostGIS ; l'utilisateur
PostgreSQL du fichier `.env` doit pouvoir créer des rôles et des bases.
`airflow-init` initialise Airflow et le pool `geodatalab_pipeline` à deux
places. Les deux services d'initialisation doivent se terminer avec le code 0.
En cas d'erreur :

```bash
sh docker/compose.sh --profile airflow logs airflow-db-init airflow-init
```

Ouvrez <http://localhost:8082> (ou le port configuré) et connectez-vous avec
les identifiants ci-dessus. La base métier est distincte de la base de
métadonnées Airflow. L'historique des ingestions est conservé dans le schéma
`ingestion_meta` de la base métier ; les journaux des tâches Airflow sont
stockés dans le volume `airflow_logs`.

## Lancer et suivre un DAG

1. Dans l'interface, ouvrez la liste des DAGs et repérez le DAG souhaité.
2. S'il est en pause, activez-le à l'aide de son interrupteur.
3. Ouvrez le DAG, puis utilisez **Trigger DAG** pour le déclencher manuellement.
4. Consultez l'exécution et ses tâches dans l'interface. Sélectionnez une tâche
   pour accéder à ses logs : une tâche verte a réussi, une tâche rouge a échoué.
   Si une tâche échoue, ses tâches dépendantes ne démarrent pas.

Chaque déclenchement crée une nouvelle exécution. Consultez les logs et
vérifiez les données avant de relancer une tâche ayant échoué.

## Fonctionnement des DAGs

### `ingestion_batch`

Ce DAG découvre les fichiers `.json` de `ingestion/config/` lors de son
chargement et crée une vérification HTTP et un import pour chaque
configuration. À l'exécution, il prépare d'abord le schéma `raw_data` et
l'historique d'ingestion. Il ne lance pas dbt.

- Deux tâches du DAG peuvent s'exécuter à la fois et le pool limite aussi les
  imports simultanés à deux. Airflow dispose de quatre créneaux au total :
  les deux autres restent disponibles pour d'autres tâches, mais ne
  constituent pas une réservation de processeurs.
- Les sources susceptibles de produire les mêmes tables sont sérialisées.
  Les noms de fichiers doivent utiliser des minuscules ASCII, chiffres ou `_` ;
  les noms de source doivent commencer par une lettre, utiliser ces mêmes
  caractères sans `_` consécutifs ni final, et compter au maximum
  63 caractères. Le schéma doit être `raw_data`.
- Une modification de configuration après le chargement du DAG fait échouer
  la tâche concernée. Attendez le rechargement du DAG avant de le relancer.
- Les modes de chaque fichier sont respectés. En particulier, `imope_69.json`
  utilise `create` : si les tables IMOPE existent déjà, l'import échoue sans
  les remplacer. Les autres branches restent indépendantes, mais le DAG est
  marqué en échec. IMOPE représente plusieurs gigaoctets : vérifiez aussi
  l'espace disponible.

### `ingestions_et_dbt`

Ce DAG vérifie et importe successivement les configurations chaleur, gaz et
électricité, puis exécute :

```text
dbt build --select +int_consommation_froid_chaud_iris_2025 +int_consommation_electricite_iris_2025
```

Le `+` ajoute les dépendances en amont : dbt construit les modèles staging et
intermediate de chaleur et d'électricité ainsi que leurs référentiels IRIS,
communes et EPCI, et exécute les tests sélectionnés. Les tables
`raw_data.imope_iris`, `raw_data.imope_commune` et `raw_data.imope_epci`
doivent déjà exister : ce DAG ne les ingère pas.

Il ne s'agit pas d'un `dbt build` de tout le projet : les autres modèles peuvent
rester anciens. En particulier, `stg_gaz` utilise la source distincte
`imope_gaz`, et non le fichier gaz chargé par ce DAG.

### `full_pipeline`

Ce DAG exécute les mêmes ingestions que `ingestion_batch`, puis lance le build
dbt complet et enfin la sauvegarde. Le build ne démarre que si tous les imports
réussissent ; la sauvegarde ne démarre que si le build réussit. Les imports
restent limités à deux tâches en parallèle.

Il est manuel : le démarrage de Docker ne le déclenche pas automatiquement et
ne restaure pas automatiquement une sauvegarde. Ne lancez pas d'autres DAGs
d'ingestion, de build ou de sauvegarde simultanément : le pool limite les
écritures concurrentes, mais ne verrouille pas le pipeline entre ses étapes.

Ce pipeline respecte les modes des configurations. Notamment, si les tables
IMOPE existent déjà, leur configuration `create` échouera ; le build et la
sauvegarde ne seront pas lancés. Consultez les logs et vérifiez l'état de la
base avant toute reprise.

### `dbt_build`

Ce DAG exécute `dbt build` sur l'ensemble du projet, sans télécharger ni
importer de données. Les sources nécessaires doivent déjà être présentes :
lancez `ingestion_batch` au préalable et vérifiez sa réussite. dbt construit
les modèles et exécute leurs tests en respectant les dépendances ; un échec
est visible dans les logs Airflow et peut empêcher les modèles dépendants
d'être construits. Certains modèles peuvent donc avoir été mis à jour même si
le DAG échoue.

Le profil `config/dbt/profiles.yml` configure quatre threads dbt : les modèles
et tests indépendants peuvent être exécutés en parallèle par dbt. Ce sont des
threads, pas quatre processus Airflow ni une réservation de cœurs CPU.
L'exécution peut solliciter fortement PostgreSQL et l'espace disque.

Les clés étrangères des modèles intermediate sont déclarées dans l'ordre
alphabétique des tables référencées. Cet ordre commun limite les interblocages
PostgreSQL lors de leur création en parallèle ; conservez-le en ajoutant des
contraintes.

### `sauvegarde_postgis`

Ce DAG crée une archive PostgreSQL au format personnalisé dans `backups/` par
défaut, ou dans le chemin défini par `GEODATALAB_BACKUP_DIR`. L'archive est
contrôlée avec `pg_restore` avant son enregistrement. La première exécution
télécharge l'image Docker CLI si nécessaire. Il n'y a ni calendrier ni
rétention automatique.

La sauvegarde concerne uniquement la base métier : elle ne comprend ni les
métadonnées et logs Airflow, ni les rôles et privilèges globaux. Une copie
sur le même disque ne protège pas de sa perte ; prévoyez des copies externes
et une politique de rétention.

Pour lancer la sauvegarde directement depuis la racine du dépôt, sans Airflow :

```bash
sh docker/postgres/backup.sh "$PWD/backups"
```

Pour tester une restauration dans une **nouvelle** base distincte :

```bash
sh docker/postgres/restore.sh "$PWD/backups/NOM_DU_FICHIER.dump" geodatalab_restore_essai
```

Le script ne supprime ni n'écrase une base existante. Il restaure sans les
propriétaires ni privilèges d'origine, puis vérifie PostGIS et compte les
tables par schéma. En cas d'échec, une base partielle peut rester présente.
Comparez ensuite les tables et nombres de lignes attendus avec la base métier.

Pour restaurer explicitement dans la base métier configurée par `POSTGRES_DB` :

```bash
sh docker/postgres/restore.sh "$PWD/backups/NOM_DU_FICHIER.dump" --main
```

**Cette commande remplace les objets présents dans l'archive.** Arrêtez les
DAGs et autres clients qui accèdent à la base avant de la lancer et choisissez
une sauvegarde correspondant aux données souhaitées. La restauration utilise
une transaction PostgreSQL ; une erreur annule la transaction. Elle ne
supprime pas nécessairement les objets absents de l'archive : ceux-ci peuvent
empêcher la restauration, qui échoue alors sans les effacer. Vérifiez la base
et les journaux en cas d'échec.

## Exploitation et dépannage

Les vérifications des URL HTTP effectuent au maximum deux nouvelles tentatives,
espacées de 30 secondes. Une réponse HEAD réussie ne garantit pas la réussite
du téléchargement ou du chargement. Les imports, dbt et sauvegardes ne sont
pas automatiquement relancés en cas d'échec.

Les tâches d'import, dbt et sauvegarde partagent le pool
`geodatalab_pipeline` : chaque import du batch utilise une place ; les autres
imports, dbt et la sauvegarde utilisent les deux. Cela limite leurs écritures
simultanées, sans garantir une isolation globale entre deux exécutions ni
contrôler les commandes lancées en dehors d'Airflow.

Les configurations sont montées en lecture seule. Après modification du code
ou des dépendances de l'ingestion, reconstruisez son image avec la commande
`build` ci-dessus. Pour vérifier le nombre de lignes d'une table importée :

```bash
sh docker/compose.sh exec postgis \
  sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT count(*) FROM raw_data.consommation_froid_chaud_iris_2025;"'
```

## Arrêter Airflow

Pour arrêter uniquement Airflow, sans effacer de volumes ni arrêter PostGIS
ou GeoServer :

```bash
sh docker/compose.sh --profile airflow stop airflow-api airflow-scheduler airflow-dag-processor airflow-triggerer
```

## Références

- [Airflow avec Docker Compose](https://airflow.apache.org/docs/apache-airflow/stable/howto/docker-compose/index.html)
- [LocalExecutor](https://airflow.apache.org/docs/apache-airflow/stable/core-concepts/executor/local.html)
- [pg_dump](https://www.postgresql.org/docs/16/app-pgdump.html)
- [pg_restore](https://www.postgresql.org/docs/16/app-pgrestore.html)
