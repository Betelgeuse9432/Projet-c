# Contrôleur de campagnes CPU

## But

`campaign_controller` orchestre une campagne de calcul sur la machine qui l'exécute, sans dépendre d'un fournisseur cloud. Le même code fonctionne sur un PC local, un serveur dédié ou une VM.

Le contrôleur **ne décide pas de la durée de la campagne**. En fonctionnement normal, la transition `RUNNING -> DRAINING` n'arrive qu'après une commande `stop` explicite. Une impossibilité de synchroniser ou de récupérer les données depuis un autre PC n'a aucun effet sur la campagne : elle continue à calculer.

Les seuls arrêts automatiques sont des arrêts de sécurité (`FAILED`) en cas d'erreur fatale, de disque sous le seuil configuré ou d'une série anormale d'échecs de jobs. Ils ne finalisent pas la campagne comme un arrêt utilisateur.

## États

```text
IDLE -> CALIBRATING -> RUNNING
                        |
                  stop manuel
                        v
                    DRAINING
                        |
               jobs actifs finis
                        v
                      READY

Erreur fatale -> FAILED
```

`stop` ne tue jamais un job déjà lancé. Il interdit seulement toute nouvelle distribution, puis attend que les jobs actifs terminent.

## Contrat d'un job

La commande est un tableau d'arguments JSON, sans shell implicite. Les placeholders disponibles sont `{python}`, `{seed}`, `{run_dir}`, `{campaign_dir}`, `{campaign_id}` et `{calibration}`.

Le contrôleur fournit aussi les variables d'environnement `PROJECT_C_SEED`, `PROJECT_C_RUN_DIR`, `PROJECT_C_CAMPAIGN_DIR`, `PROJECT_C_CAMPAIGN_ID` et `PROJECT_C_CALIBRATION`.

Chaque job travaille d'abord dans `running/`. Une fois terminé, son dossier est déplacé atomiquement dans `completed/` ou `failed/`. `metadata.json` contient le code retour, la durée et les SHA-256 des artefacts.

## Calibration automatique

Si `fixed_workers` est `null` et `calibration.enabled=true`, le contrôleur teste plusieurs niveaux de parallélisme sur la vraie commande configurée. Il retient le plus petit nombre de workers situé à moins de 2 % du meilleur débit mesuré.

Avec `candidates: "auto"`, les niveaux sont dérivés du nombre de CPU logiques de la machine. `max_workers` permet de poser un plafond.

## Test immédiat

Depuis `Projet-C-v0.1.0` :

```powershell
$env:PYTHONPATH="src"
python -m campaign_controller doctor --config config/campaign_controller.example.json
python -m campaign_controller start --config config/campaign_controller.example.json --campaign-id test-local-001
```

Dans un second terminal :

```powershell
$env:PYTHONPATH="src"
python -m campaign_controller status --config config/campaign_controller.example.json --campaign-id test-local-001
python -m campaign_controller stop --config config/campaign_controller.example.json --campaign-id test-local-001
```

Le premier terminal passe alors en `DRAINING`, laisse finir les jobs actifs, produit `manifest.json` puis passe à `READY`.

Enfin :

```powershell
python -m campaign_controller verify --config config/campaign_controller.example.json --campaign-id test-local-001
```

Sous Windows, `launchers\05_CONTROLEUR_CAMPAGNE.bat` évite de définir `PYTHONPATH` à la main.

## Reprise après interruption

Un verrou PID empêche deux contrôleurs d'exécuter simultanément la même campagne. Après un crash ou un redémarrage, un verrou devenu orphelin est récupéré. Les dossiers restés dans `running/` sont déplacés dans `failed/` avec la marque `interrupted`, et leurs seeds sont remises en tête de file.

Les données déjà présentes dans `completed/` ne sont pas recalculées.

## Séparation volontaire

Le contrôleur ne provisionne pas et ne détruit pas un serveur cloud. Cette responsabilité reste dans une couche fournisseur séparée. Il ne couple pas non plus `FETCH` à `STOP` : la réplication des données peut avoir lieu pendant `RUNNING`, après `READY`, ou pas du tout pendant plusieurs jours.

Cette séparation permet de tester exactement le même contrôleur sur la machine locale avant de l'utiliser sur un serveur loué.
