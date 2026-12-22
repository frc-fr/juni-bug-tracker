# juni-bug-tracker

Site statique de suivi des bugs (PR) de Junos OS et de Junos OS Evolved et de leurs corrections,
construit à partir des Release Notes publiques de Juniper Networks.

Site : https://frc-fr.github.io/juni-bug-tracker/

Ce projet est indépendant. Il n'est affilié ni à Juniper Networks ni à HPE.
Les informations sont fournies à titre indicatif : vérifiez toujours la documentation officielle.

## Fonctionnalités

- Recherche par numéro de PR ou mots-clés, par version et par matériel
- Junos OS et Junos OS Evolved, chacun avec ses propres données
- Mise en avant des branches supportées, sans masquer les autres
- Comparaison de deux versions : PR corrigés, nouveaux problèmes ouverts, problèmes toujours présents,
  changements de comportement (« What's Changed ») des notes traversées et chapitres de mise à niveau à lire
- Onglet Matériel : versions dont les notes citent chaque modèle, statut, version suggérée et fin de
  support selon Juniper
- Suivi des nouveautés, avec un flux RSS/Atom
- Page « État du traitement », en bas de page : ce que le dernier traitement n'a pas lu, et pourquoi
- Interface en français et en anglais

Vos recherches et vos filtres restent dans votre navigateur : ils ne sont ni enregistrés ni transmis.

## Ce que disent les notes, et ce qu'elles ne disent pas

- Juniper publie une note par version R (25.4R1, 25.4R2…). Les versions de service (-S1, -S2…) n'ont
  pas de note propre. Quand une note distingue une version de service, elle est indiquée dans
  l'historique du PR.
- Chaque PR est rangé dans le chapitre d'une famille (MX Series, EX Series…). Le modèle précis n'est
  connu que lorsque le texte le cite. Le filtre matériel est donc inclusif : avec un modèle choisi, il
  garde les PR qui le citent, ceux qui ne citent que sa famille et ceux qui ne citent aucun matériel.
- Les avis de sécurité sont écartés et les références CVE retirées des descriptions.
- Chaque PR listé par une note ou un article SRN finit lu, écarté par une règle (sécurité, partie
  « Confidential », SRN vide ou en pièce jointe) ou non compris. Un PR compté nulle part rend le document
  « suspect ». Une ligne de SRN que le code ne sait pas découper est « non comprise » : le reste de
  l'article est publié, et la page « État du traitement » la montre.

## Sources

- Release Notes PDF sur `networkingdocs.hpe.com`, à une adresse prévisible par version. L'adresse
  change à partir de 26.2, première branche publiée sous HPE. Aucune page n'est parcourue : les PDF
  connus sont vérifiés par une requête HEAD, et une nouvelle version est cherchée aux quelques adresses
  qu'elle peut prendre (la version R suivante des trois dernières branches, la R1 des deux branches
  suivantes). Deux secondes séparent deux requêtes.
- `www.juniper.net` n'est jamais interrogé : son robots.txt interdit les robots. Une entrée
  `"manual": true` de `sources/manifest.json`, ajoutée à la main depuis une autre adresse, serait
  téléchargée une fois puis plus jamais interrogée. Aucune n'est nécessaire aujourd'hui.
- Versions de service (-S) : chacune a un article « Software Release Notification » (SRN) sur
  `supportportal.juniper.net`, dont le robots.txt autorise les robots. Le site renvoie vers cet article.
  Les articles sont découverts par le sitemap du portail, complété par une requête HEAD sur l'adresse
  prévisible de chaque numéro (200 s'il existe, 404 sinon). Leur contenu étant affiché en JavaScript, il
  est rendu par [Lightpanda](https://lightpanda.io), un navigateur sans interface. Seules les listes
  « Fixed issues » et « Known issues » sont lues ; une partie marquée « Confidential », les entrées de
  sécurité et les notes internes ne le sont jamais. Le champ « Resolved In » indique les autres versions
  corrigées. Un article n'est rendu que s'il est nouveau, si sa date de modification dans le sitemap a
  changé ou si son dernier rendu a échoué : un rendu échoué est retenté au passage suivant et l'article
  compte comme inaccessible, alors qu'un article qui s'affiche sans liste est mémorisé comme vide. Le résultat est commité dans `data/` : vider le cache de la CI ne relance pas le rendu de tous les
  articles. Les numéros suivants ne sont vérifiés que sur la dernière version R de chaque branche.
- Dates de support : page [Junos OS Dates & Milestones](https://support.juniper.net/support/eol/software/junos/).
  Juniper n'y publie pas de table distincte pour Junos OS Evolved : le site applique les mêmes dates
  et le signale.
- Matériel : tableaux « Hardware Dates & Milestones » des séries ACX, EX, MX (page « M Series »), NFX,
  PTX, QFX et SRX sur `support.juniper.net/support/eol/product/`. Ils annoncent la fin de vie SKU par
  SKU : seuls les SKU de châssis sont gardés (EX4300-48MP, MX2010-BASE-AC), rattachés au modèle du site
  (EX4300) et à leur variante. Ils donnent la dernière version logicielle (LSV) et la fin de support.
  Résultat dans `sources/hardware.json`.
- Version suggérée : article KB21476 « Junos Software Versions - Suggested Releases to Consider and
  Evaluate », rendu par Lightpanda comme les SRN. Une ligne par plateforme, avec « (LSV) » quand c'est la
  dernière version supportée. Résultat dans `sources/recommended.json`. Une page illisible garde les
  dernières valeurs.

## Mise à jour

Un traitement GitHub Actions s'exécute du lundi au vendredi à 9 h 15, 14 h 15 et 19 h 00, heure de
Paris, et sur lancement manuel. Cet horaire est décrit dans `sources/schedule.yml`, que le site lit pour
l'afficher. Il collecte, extrait, publie le site sur GitHub Pages, puis contrôle. Ce que le code ne sait pas
lire est publié dans `data/report.json` et sur la page « État du traitement » ; le passage finit en échec
pour le signaler. Un document ou une source
qui ne répond pas ne le met en échec que si cela dure (7 jours, 48 heures). La mise à jour ne s'arrête que si moins de 75 % des documents sont lus : le site garde
alors sa version précédente.

À chaque passage, les PDF déjà connus ne sont vérifiés que par une requête HEAD, et seuls les articles
SRN nouveaux ou modifiés depuis le dernier passage sont affichés et relus.

## Liens utiles chez Juniper

- [Junos Software Versions - Suggested Releases to Consider and Evaluate](https://supportportal.juniper.net/s/article/Junos-Software-Versions-Suggested-Releases-to-Consider-and-Evaluate) (KB21476)
- [Junos OS Dates & Milestones](https://support.juniper.net/support/eol/software/junos/) : dates de support des branches
- [SRN Definitions of Severity](https://supportportal.juniper.net/s/article/SRN-Definitions-of-Severity) : sévérités affichées sur le site
- [Portail de support](https://supportportal.juniper.net/) : compte requis pour certains contenus

## Développement

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
node --test tests/site/logic.test.js
```

Le rendu des articles SRN demande [Lightpanda](https://github.com/lightpanda-io/browser/releases)
(glibc 2.35 ou plus récente). La variable `JUNIBUGS_LIGHTPANDA` donne la commande à lancer si le binaire
n'est pas dans le `PATH`, par exemple un script qui le lance dans un conteneur.

Pour récupérer les documents puis prévisualiser le site :

```sh
.venv/bin/junibugs collect
.venv/bin/junibugs extract
.venv/bin/junibugs check
.venv/bin/junibugs --base-url http://localhost:8010/ build
python3 -m http.server 8010 --directory dist
```

## Licence

Le code est distribué sous licence [GNU AGPL 3.0 ou ultérieure](LICENSE).

Cette licence ne couvre pas les contenus de tiers, notamment les textes issus de la documentation
Juniper. Juniper, Juniper Networks et Junos sont des marques de Juniper Networks, Inc.

## Contact

Outil créé et maintenu par [FR Consulting](https://fr-consulting.fr).
Pour toute demande : contact@fr-consulting.fr
