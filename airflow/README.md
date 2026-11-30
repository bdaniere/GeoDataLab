# Orchestration Airflow

Airflow orchestre les ingestions, les transformations dbt, la publication
GeoServer et les sauvegardes de GeoDataLab. Un **DAG** décrit une suite de tâches
et leurs dépendances ; le scheduler organise leur exécution et l'interface affiche leur état et leurs
journaux. Cet environnement Docker est destiné à un usage local, pas à la
production.

## DAGs disponibles

| DAG | Rôle | Exécution |
| --- | --- | --- |
| `ingestion_batch` | Ingère toutes les configurations JSON disponibles, avec un parallélisme limité. | Manuelle |
| `dbt_build` | Construit et teste le projet dbt puis publie les couches GeoServer, sans relancer les ingestions. | Manuelle |
| `full_pipeline` | Enchaîne les ingestions et le build dbt complet, puis publie les couches et sauvegarde indépendamment. | Manuelle ou initialisation automatique |
| `geoserver_publish` | Publie les couches GeoServer depuis les tables existantes, sans lancer dbt. | Manuelle |
| `backup_database` | Sauvegarde la base de données métier. | Manuelle |

Les DAGs sont sans calendrier (`schedule=None`) et sans rattrapage.
Ils peuvent être lancés manuellement ; au démarrage complet de Compose,
`full_pipeline` est aussi déclenché si la base est vide et qu'aucune
sauvegarde n'est disponible. Le détail de chacun est présenté dans la section
[Fonctionnement des DAGs](#fonctionnement-des-dags).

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

> **Sécurité :** le scheduler, le service `bootstrap` et le conteneur de
> sauvegarde accèdent au socket Docker, qui donne un contrôle étendu sur le
> démon et potentiellement sur l'hôte. N'utilisez que des DAGs de confiance
> et n'exposez pas cet environnement à Internet. L'interface écoute
> uniquement sur `127.0.0.1`.

## Démarrer Airflow

Exécutez les commandes suivantes depuis la racine du dépôt :

```bash
sh docker/compose.sh --profile tools build ingestion dbt geoserver-publish airflow-api
sh docker/compose.sh up -d
sh docker/compose.sh ps -a
```

Le démarrage complet lance aussi le service `bootstrap`. Le service
`ingestion` est réservé au profil `tools` : il ne lance plus une ingestion
indépendante lors d'un `up` normal.

Au premier démarrage, `airflow-db-init` crée si nécessaire un rôle et une base
de métadonnées `geodatalab_airflow` sur le serveur PostGIS ; l'utilisateur
PostgreSQL du fichier `.env` doit pouvoir créer des rôles et des bases.
`airflow-init` initialise Airflow et le pool `geodatalab_pipeline` à deux
places. Les deux services d'initialisation doivent se terminer avec le code 0.
En cas d'erreur :

```bash
sh docker/compose.sh logs airflow-db-init airflow-init
```

Ouvrez <http://localhost:8082> (ou le port configuré) et connectez-vous avec
les identifiants ci-dessus. La base métier est distincte de la base de
métadonnées Airflow. L'historique des ingestions est conservé dans le schéma
`ingestion_meta` de la base métier ; les journaux des tâches Airflow sont
stockés dans le volume `airflow_logs`.

## Initialisation automatique

Au démarrage complet avec `sh docker/compose.sh up -d`, `bootstrap` vérifie la
base métier. Redémarrer uniquement PostGIS ou le démon Docker ne relance pas
ce service :

1. Si elle contient déjà des objets utilisateur, il ne la modifie pas.
2. Si elle est vide et qu'une archive `geodatalab_*.dump` est présente dans
   `backups/` ou `GEODATALAB_BACKUP_DIR`, il restaure la plus récente selon sa
   date de modification.
3. Si elle est vide et qu'aucune archive n'est présente, il construit les
   images nécessaires puis déclenche `full_pipeline` : ingestions, dbt,
   publication GeoServer et sauvegarde.

Le service se termine après restauration ou après la fin du pipeline.
Consultez son état et ses logs avec :

```bash
sh docker/compose.sh ps -a
sh docker/compose.sh logs bootstrap
```

Le téléchargement peut être volumineux. Une archive peut être ancienne ou
incomplète même si elle est lisible : avant le démarrage, vérifiez que la plus
récente correspond aux données attendues, notamment si les sources ont changé.
Une archive illisible ou une restauration échouée ne déclenche pas l'ingestion
à la place.

En cas d'échec ou d'interruption, un marqueur
`backups/.bootstrap_<nom-du-projet>.state` (ou dans le répertoire de sauvegarde
personnalisé) bloque toute nouvelle tentative automatique. Vérifiez les logs,
l'exécution Airflow et l'état de la base,
terminez ou restaurez manuellement si nécessaire, puis supprimez ce marqueur
avant de relancer Compose. Une base partiellement remplie n'est pas effacée
automatiquement. Ne lancez pas d'autres DAGs pendant l'initialisation.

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

### `full_pipeline`

Ce DAG exécute les mêmes ingestions que `ingestion_batch`, puis lance le build
dbt complet. Après réussite du build, la publication GeoServer et la sauvegarde
forment deux branches indépendantes : l'échec de la publication ne bloque pas
la sauvegarde, mais le DAG est en échec. Un build échoué bloque les deux.
Les imports restent limités à deux tâches en parallèle.

Il peut être lancé manuellement et est aussi utilisé par l'initialisation
automatique lorsqu'aucune sauvegarde n'est disponible. Ne lancez pas d'autres
DAGs d'ingestion, de build ou de sauvegarde simultanément : le pool limite les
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
le DAG échoue. Après réussite du build complet, la tâche `publier_geoserver`
actualise les cinq couches et leurs styles. Elle ne s'exécute pas si le build
échoue et son propre échec rend le DAG en échec.

La [documentation de publication](../geoserver/README.md) décrit le catalogue,
les identifiants requis et la commande manuelle pour republier sans refaire dbt.
Le publisher utilise sa propre image Python et le fichier privé monté en lecture
seule, pas des mots de passe dans la définition du DAG. Le DAG
`geoserver_publish` permet de republier indépendamment de dbt.

Le modèle `stg_gaz` utilise la source `imope_gaz`, distincte du fichier
`consommation_gaz_iris_2025.json`.

Le profil `config/dbt/profiles.yml` configure quatre threads dbt : les modèles
et tests indépendants peuvent être exécutés en parallèle par dbt. Ce sont des
threads, pas quatre processus Airflow ni une réservation de cœurs CPU.
L'exécution peut solliciter fortement PostgreSQL et l'espace disque.

Les clés étrangères des modèles intermediate sont déclarées dans l'ordre
alphabétique des tables référencées. Cet ordre commun limite les interblocages
PostgreSQL lors de leur création en parallèle ; conservez-le en ajoutant des
contraintes.

### `backup_database`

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
du téléchargement ou du chargement. Les imports, dbt, publications et sauvegardes ne sont
pas automatiquement relancés en cas d'échec.

Les tâches d'import, dbt, publication GeoServer et sauvegarde partagent le pool
`geodatalab_pipeline` : chaque import utilise une place ; la préparation des
ingestions, dbt, la publication et la sauvegarde utilisent les deux. Cela limite
leurs écritures simultanées, sans garantir une isolation globale entre deux exécutions ni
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
sh docker/compose.sh stop bootstrap airflow-api airflow-scheduler airflow-dag-processor airflow-triggerer
```

Interrompre `bootstrap` pendant une initialisation laisse le marqueur décrit
ci-dessus ; une ingestion en cours peut laisser des données partielles.

## Références

- [Airflow avec Docker Compose](https://airflow.apache.org/docs/apache-airflow/stable/howto/docker-compose/index.html)
- [LocalExecutor](https://airflow.apache.org/docs/apache-airflow/stable/core-concepts/executor/local.html)
- [pg_dump](https://www.postgresql.org/docs/16/app-pgdump.html)
- [pg_restore](https://www.postgresql.org/docs/16/app-pgrestore.html)
