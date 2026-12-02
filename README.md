# GeoDataLab
Laboratoire de data engineering et d'analyse géospatiale des territoires français

## Présentation

GeoDataLab est un projet personnel et pédagogique visant à explorer les technologies du data engineering et de la géomatique à travers l'intégration, le traitement et la visualisation de données territoriales françaises.

L'objectif est de construire progressivement une plateforme capable de collecter des données issues de sources publiques, de les stocker dans une base géographique, d'en contrôler la qualité, de les transformer et de produire des analyses territoriales.

Ce projet sert également de laboratoire pour expérimenter différentes technologies et comparer leurs usages dans un contexte concret.

## Objectifs

- Découvrir et mettre en pratique les outils du data engineering.
- Automatiser l'ingestion de données issues de sources hétérogènes.
- Expérimenter l'intégration de données géographiques et non géographiques.
- Concevoir une base de données PostgreSQL/PostGIS.
- Développer des traitements de données en Python et SQL.
- Mettre en place des contrôles de qualité et des tests automatisés.
- Découvrir l'orchestration de pipelines avec Apache Airflow.
- Explorer les outils de publication cartographique et de visualisation.
- Documenter les expérimentations, les difficultés rencontrées et les choix techniques.

## Sources de données envisagées

### Bâtiments et énergie

- IMOPE — Observatoire national des bâtiments.
- Diagnostics de performance énergétique (DPE) — ADEME.
- Données de consommation d'énergie par IRIS — SDES.
 
### Référentiels géographiques

- Cadastre.
- Limites communales.
- IRIS.
- Géoportail de l'Urbanisme (GPU).

### Données socio-économiques et équipements

- Base permanente des équipements (BPE) — INSEE.
- Filosofi — INSEE.
- Données relatives aux risques d'inondation.
- Données DFCI.

Cette liste est indicative et sera affinée en fonction de la disponibilité des données, de leurs licences, de leur qualité et des possibilités d'intégration.

## Architecture technique envisagée

### Infrastructure

- Docker Compose.
- PostgreSQL.
- PostGIS.

### Ingestion

- Python.

### Arrêter la plateforme avec une sauvegarde

Depuis la racine du dépôt :

```bash
sh docker/stop.sh
```

Cette commande sauvegarde la base métier dans `backups/` (ou
`GEODATALAB_BACKUP_DIR`), vérifie l'index de l'archive avec `pg_restore --list`,
puis arrête les services Compose de GeoDataLab, y compris le profil `tools`.
Si la sauvegarde échoue, aucun arrêt n'est lancé. Terminez les ingestions,
builds dbt et autres écritures avant de l'utiliser : le dump représente un
instantané, pas les modifications effectuées après son début.

Les conteneurs et volumes sont conservés, notamment les données PostGIS,
la configuration GeoServer et les métadonnées Airflow. Le dump ne contient
que la base métier ; sa vérification d'index ne remplace pas un
[essai de restauration](airflow/README.md#backup_database).
Copiez les sauvegardes sur un autre support pour vous protéger d'une perte du disque.

Les arrêts directs via Docker, Compose ou l'interface Docker ne déclenchent
pas cette sauvegarde : utilisez cette commande. N'utilisez pas `down -v`,
qui supprime les volumes.

Pour redémarrer uniquement PostGIS et GeoServer, sans lancer Airflow ni le bootstrap :

```bash
sh docker/compose.sh start postgis geoserver
```

Seuls les ports publiés sur l'hôte peuvent entrer en conflit avec un autre
projet : PostGIS utilise `POSTGRES_PORT` (5432 par défaut), GeoServer 8080,
Airflow `AIRFLOW_PORT` (8082 par défaut) et dbt 8081 lorsqu'il tourne.
Les ports internes peuvent être identiques sur des réseaux Docker distincts.
L'arrêt libère les ports publiés par ces services, mais ne touche pas aux
autres projets ni aux clusters Kubernetes locaux, dont Airbyte.
Deux projets actifs doivent aussi utiliser des noms de projet Compose et
des noms de conteneur distincts ; GeoDataLab fixe actuellement `dbt` et `ingestion`.

### Transformation et qualité

- SQL.
- dbt

Le projet dbt se trouve dans `dbt/` et son profil de connexion dans
`config/dbt/profiles.yml`. Docker Compose monte ce répertoire de configuration en
lecture seule et transmet les variables PostgreSQL définies dans `docker/.env`.
Pour vérifier la configuration et la connexion depuis la racine du projet :

```bash
docker compose -f docker/docker-compose.yml --profile tools run --rm dbt debug
```

Les modèles dbt de staging contiennent `created_at`, `updated_at` et `updated_by`
avant leur éventuelle colonne géométrique. Les dates déjà présentes dans les sources
de bâtiments et de parcelles sont conservées ; les autres sont initialisées lors de
la construction. Un déclencheur renseigne la date de modification et le rôle
PostgreSQL actif lors de chaque modification effective. Les insertions bénéficient
des mêmes valeurs par défaut.

Ces modèles sont matérialisés en tables : une reconstruction dbt les recrée et
réinitialise les champs calculés, sans conserver l'historique des modifications
directes. `updated_by` correspond au rôle PostgreSQL actif, pas nécessairement à
un utilisateur applicatif individuel.

### Orchestration

- Apache Airflow.

### Publication géographique

- GeoServer.

La [publication GeoServer](geoserver/README.md) expose les communes, EPCI, IRIS,
parcelles, bâtiments, adresses et BAN du Rhône et de la Métropole de Lyon à partir
du schéma `intermediate`, avec des attributs sélectionnés et des styles SLD.
Dans Airflow, elle suit automatiquement un build dbt complet réussi et peut
aussi être déclenchée seule. Hors Airflow, les services Docker dbt et publication
s'exécutent séparément.

![Aperçu des couches publiées dans GeoServer : bâtiments, parcelles, territoires et points BAN à Lyon](docs/images/geoserver-preview.png)

*Exemple de rendu des services WMS dans la [page de prévisualisation OpenLayers](geoserver-preview.html).*

Ce dépôt s'arrête à la publication des données. Les interfaces cartographiques,
fiches attributaires mises en forme et graphiques relèvent d'une application
distincte qui consommera les services GeoServer.

### Technologies complémentaires

- Databricks et Spark, dans une phase exploratoire ultérieure.

## Tests automatisés

Le workflow [Tests](.github/workflows/tests.yml) exécute les tests à chaque push
sur toutes les branches et à chaque pull request. Il peut aussi être lancé
manuellement depuis l'onglet **Actions** de GitHub.

Trois jobs indépendants vérifient `ingestion/tests/`, `docker/tests/` et
`airflow/tests/`. Les tests restent près de leur composant : chacun utilise
son environnement et ses dépendances, sans nécessiter un dossier commun.
L'ingestion utilise Python 3.13 et les dépendances verrouillées dans
`ingestion/uv.lock` ; Airflow utilise le Dockerfile du projet.

Pour reproduire les tests d'ingestion et de Docker en local :

```bash
(cd ingestion && uv run --locked pytest)
python3 -m unittest discover -s docker/tests -v
```

Docker Compose doit être disponible pour les tests de configuration des ports.
Pour Airflow, les commandes de construction et d'exécution sont dans le workflow ;
en local, remplacez `$GITHUB_WORKSPACE` par le chemin absolu du dépôt.
Le conteneur de test n'a ni accès réseau ni accès au socket Docker.

Ces tests ne démarrent pas la plateforme, ne lancent aucune ingestion réelle et
n'utilisent ni fichier `.env` privé ni secret GitHub. Ils ne remplacent pas les
tests dbt exécutés sur la base par `dbt build`.
Pour rendre leur réussite obligatoire avant fusion, configurez une règle de
protection de branche exigeant les checks **Ingestion**, **Docker** et **Airflow**.

## Feuille de route

### Étape 1 — Infrastructure et stockage

- [x] Mettre en place l'environnement Docker.
- [x] Déployer PostgreSQL et PostGIS.
- [x] Importer un premier jeu de données géographiques.
- [x] Réaliser les premières requêtes spatiales.

### Étape 2 — Découverte d'Airbyte

- [x] Installer Airbyte.
- [x] Configurer une première source et une destination.
- [x] Réaliser une synchronisation.
- [x] Comparer l'utilisation d'Airbyte et d'un script Python.
- [x] Developpement d'un outil python pour les données non geographique
- [x] Exclusion de Airbyte du projet

### Étape 3 — Qualité et transformations

- [x] Mettre en place des tests automatisés.
- [x] Contrôler la qualité des données.
- [x] Structurer les transformations SQL et Python.
- [x] Évaluer l'intérêt de dbt.
- [x] Structurer les transformations avec DBT

### Étape 4 — Premier pipeline de données

- [x] Sélectionner un périmètre géographique restreint.
- [x] Corrgier les reférénces (FK) invalides.
- [x] Intégrer des données territoriales et des données métier.
- [x] Réaliser les premiers traitements.

### Étape 5 — Orchestration

- [x] Découvrir Apache Airflow.
- [x] Orchestrer plusieurs étapes du pipeline.
- [x] Gérer les erreurs, les logs et les nouvelles tentatives.

### Étape 6 — Visualisation

- [ ] Publier des données géographiques.

### Étape 7 — Technologies avancées

- [ ] Étudier les architectures de traitement distribué.
- [ ] Explorer Spark et Databricks.
- [ ] Documenter les avantages et les limites des différentes approches.

## Principes du projet

- Privilégier des expérimentations concrètes et reproductibles.
- Documenter les choix techniques.
- Séparer les données brutes des données transformées.
- Ne pas versionner les gros fichiers de données dans Git.
- Contrôler la qualité des données avant leur exploitation.
- Introduire les technologies progressivement.
- Vérifier les licences et les conditions de réutilisation des sources.

## Statut

Projet en cours de définition. Les choix techniques et la feuille de route évolueront au fil des expérimentations.