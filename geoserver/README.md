# Publication des données dans GeoServer

Ce dossier contient les éléments nécessaires à la publication des couches
PostGIS dans GeoServer :

- `publish.py` : création et mise à jour des ressources via l'API GeoServer ;
- `layers/` : un fichier JSON par couche, avec sa requête et ses paramètres de style ;
- `styles/` : styles SLD associés à chaque couche ;
- `pyproject.toml` et `uv.lock` : dépendances Python ;
- `Dockerfile` : image dédiée à la publication ;
- `tests/` : tests de configuration du publisher.

## Catalogue publié

Le publisher crée ou met à jour les ressources suivantes, sans modifier les
tables PostgreSQL :

- workspace : `geodatalab` ;
- datastore : `postgis_viewer` (nom conservé pour les installations existantes),
  configuré en lecture seule sur le schéma `intermediate` ;
- couches : `communes`, `epci`, `iris`, `parcelles`, `batiments`, `adresses`, `ban` ;
- styles par défaut et limites d'échelle : IRIS 1:400 000, parcelles 1:50 000,
  bâtiments, adresses et BAN 1:25 000.

Le [catalogue](layers/) contient les requêtes des vues SQL virtuelles
GeoServer, les attributs autorisés et les paramètres des styles. Chaque fichier
JSON décrit une couche ; tous les fichiers sont chargés par ordre alphabétique.
Les champs requis sont `name`, `title`, `sql` et `geometry`.
Le champ `style` peut désigner un fichier SLD du dossier [styles/](styles/).
Ce fichier est publié tel quel ; il porte ses propres règles et limites d'échelle.
Sans `style`, le publisher génère un SLD avec les champs requis `fill`, `opacity`,
`stroke` et `width` ; `max_scale` est alors facultatif. Leurs valeurs sont des
chaînes de caractères et chaque nom de couche doit être unique.

Les sept styles proviennent d'exports QGIS SLD 1.1 / Symbology Encoding.
Ils ont été adaptés en SLD 1.0 : éléments dans l'espace de noms SLD,
`SvgParameter` remplacé par `CssParameter`. Les symboles, couleurs, tailles,
opacités et pointillés sont conservés. Les limites d'échelle sont définies dans
les règles SLD, avant les symboliseurs.
Les adresses sont des cercles rouges de 7 pixels, la BAN des cercles violets
de 4 pixels. Les limites des communes sont rouges, celles des EPCI vertes ;
les IRIS et parcelles ont des contours sombres et les bâtiments un remplissage
orange clair.
Tous les styles sont chargés et leur XML vérifié avant toute publication ;
un fichier manquant ou invalide interrompt la commande.

Les communes, IRIS et parcelles sont filtrés sur le territoire historique
du 69 : Rhône et Métropole de Lyon. Les EPCI associés gardent leur périmètre
complet. Les adresses et la BAN sont filtrées par leur `commune_id` du 69
et publiées en géométrie `Point`, EPSG:2154.
Les bâtiments sans
rattachement communal sont inclus s'ils intersectent une commune du 69.
Les attributs d'audit techniques ne sont pas publiés.

Les ressources de ce workspace sont gérées par le publisher : une nouvelle
publication réapplique le catalogue et les styles. Ne les modifiez pas
manuellement pour une autre application. Aucune couche supplémentaire n'est
publiée automatiquement, et aucune ressource absente du catalogue n'est supprimée.
Un catalogue vide, une configuration invalide ou un nom de couche en double
interrompt la publication avant toute modification dans GeoServer.

## Configuration et prérequis

PostGIS et GeoServer doivent être disponibles sur le réseau Docker du projet,
et les tables `intermediate` construites.

Le fichier privé `docker/.env`, ou `GEODATALAB_DB_ENV_FILE`, doit contenir :

```text
POSTGRES_USER=...
POSTGRES_PASSWORD=...
POSTGRES_DB=...
GEOSERVER_ADMIN_USER=...
GEOSERVER_ADMIN_PASSWORD=...
```

Il est monté en lecture seule et lu par le publisher ; aucun identifiant n'est
stocké dans les paramètres des DAGs. Dans les conteneurs, PostGIS reste sur
`postgis:5432`, indépendamment du port publié sur l'hôte.

Le publisher utilise sa propre image Python, distincte de l'image dbt. Ses
dépendances sont gérées avec `uv` et verrouillées dans `uv.lock`, comme pour
l'ingestion. Dans l'image, l'environnement virtuel est conservé hors du
dossier du catalogue monté en lecture seule.
GeoServer interroge directement PostGIS : la publication ne lance pas dbt
et suppose seulement que les tables nécessaires existent déjà.

## Publication manuelle

Depuis la racine du dépôt :

```bash
sh docker/compose.sh --profile tools build geoserver-publish
sh docker/compose.sh up -d postgis geoserver
sh docker/compose.sh --profile tools run --rm --no-deps geoserver-publish
```

Ces commandes ne lancent ni ingestion ni bootstrap. Une erreur HTTP, une
configuration absente ou une table manquante produit un code de sortie non nul.
La publication n'est pas transactionnelle entre toutes les ressources :
si elle échoue à mi-parcours, certaines couches peuvent déjà être actualisées.
Corrigez la cause puis relancez ; la commande est réexécutable.
Le DAG Airflow `geoserver_publish` permet également de déclencher la publication
seule depuis l'interface, sans lancer dbt.

## Publication automatique

### Dans Airflow

Le DAG `dbt_build` enchaîne le build complet et la tâche `publier_geoserver`.
Le DAG `full_pipeline` applique les dépendances suivantes :

```text
ingestions → dbt build → publication GeoServer
                      ↘ sauvegarde PostgreSQL
```

Publication et sauvegarde attendent uniquement la réussite du build. Un échec
de publication n'empêche pas la sauvegarde, mais rend le DAG en échec.
Le pool partagé peut sérialiser ces tâches : elles sont indépendantes dans
le graphe, pas nécessairement exécutées simultanément.

Le runner dbt Airflow ne publie pas lui-même : une tâche distincte réalise la
publication avec son image dédiée, sans double appel. Construisez cette image
avant de lancer les DAGs ; elle est aussi construite par le bootstrap.

### Depuis les services Docker

```bash
sh docker/compose.sh --profile tools run --rm dbt build
sh docker/compose.sh --profile tools run --rm --no-deps geoserver-publish
```

Le service `dbt` exécute uniquement dbt. Hors Airflow, la publication est une
commande séparée, à lancer lorsqu'elle est souhaitée, que le build soit
complet ou partiel. Elle cible la base du fichier privé et le schéma
`intermediate` ; vérifiez que les tables disponibles correspondent au catalogue.

## Consommer les couches

Service WMS local :

<http://localhost:8080/geoserver/geodatalab/wms>

Capacités :

<http://localhost:8080/geoserver/geodatalab/wms?service=WMS&version=1.3.0&request=GetCapabilities>

Les applications utilisent les identifiants `geodatalab:communes`,
`geodatalab:epci`, etc. Elles peuvent afficher les cartes et légendes et
interroger les attributs avec `GetFeatureInfo`.
Les styles de base restent dans ce dépôt ; les fiches HTML, graphiques et
interfaces métier appartiennent à l'application consommatrice.
La même origine ou une configuration CORS/proxy adaptée doit être prévue
dans ce futur déploiement.

## Tests et dépannage

```bash
(cd geoserver && uv run --locked python -m unittest discover -s tests -v)
python3 -m unittest discover -s docker/tests -v
docker build -t geodatalab-geoserver-publish-tests geoserver
docker run --rm --network none --entrypoint python \
  --mount "type=bind,source=$PWD/geoserver,target=/workspace/geoserver,readonly" \
  geodatalab-geoserver-publish-tests \
  -B -m unittest discover -s /workspace/geoserver/tests -v
```

Ces tests sont exécutés dans le job Docker de GitHub Actions, sans base réelle.
Ils couvrent aussi les échecs de publication et la lecture de la configuration.

En cas d'erreur HTTP 401, vérifiez que les identifiants du fichier privé
correspondent à ceux de GeoServer actif. Modifier les variables d'un fichier
ne garantit pas que les identifiants d'une installation déjà initialisée
changent. Ne supprimez pas le volume GeoServer pour résoudre ce problème.

Pour les autres erreurs, consultez `sh docker/compose.sh logs geoserver`.
Après un changement de colonnes dbt, vérifiez le catalogue et republiez.

## Limites du déploiement local

Le datastore est configuré en lecture seule mais utilise le compte PostgreSQL
du fichier privé. Avant une exposition publique, prévoir un rôle PostgreSQL
dédié en lecture seule, HTTPS, authentification et droits GeoServer adaptés,
ainsi que la restriction des ports directs. Aucun composant de cette
publication ne constitue à lui seul un déploiement public sécurisé.
