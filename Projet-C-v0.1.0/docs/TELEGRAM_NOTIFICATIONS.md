# Notifications Telegram du contrôleur de campagne

Le contrôleur peut envoyer une alerte Telegram lorsqu'une campagne passe en `FAILED`.

## Principe

Le canal Telegram est un mécanisme d'alerte uniquement. Une panne Telegram ne modifie jamais l'état de la campagne et ne masque jamais l'erreur originale.

Le token du bot et le `chat_id` ne sont jamais stockés dans le dépôt. Ils sont lus depuis des variables d'environnement.

Variables par défaut :

- `PROJECT_C_TELEGRAM_BOT_TOKEN`
- `PROJECT_C_TELEGRAM_CHAT_ID`

## 1. Créer le bot

Dans Telegram, ouvrir `@BotFather`, utiliser `/newbot`, choisir un nom et un nom d'utilisateur, puis conserver le token fourni comme un secret.

Ne jamais ajouter ce token dans un fichier suivi par Git.

## 2. Configurer la campagne

Dans le JSON de campagne :

```json
{
  "notifications": {
    "telegram": {
      "enabled": true,
      "bot_token_env": "PROJECT_C_TELEGRAM_BOT_TOKEN",
      "chat_id_env": "PROJECT_C_TELEGRAM_CHAT_ID",
      "timeout_seconds": 10
    }
  }
}
```

## 3. Définir le token sur Windows PowerShell

Pour la session courante :

```powershell
$env:PROJECT_C_TELEGRAM_BOT_TOKEN = "TOKEN_DU_BOT"
```

Le token ne doit pas être copié dans le JSON de campagne.

## 4. Trouver le chat_id

Envoyer d'abord `/start` au bot dans Telegram.

Puis :

```powershell
project-c-campaign telegram-discover --config config/campaign_controller.example.json
```

La commande utilise le token présent dans l'environnement et affiche les chats visibles dans les mises à jour du bot.

Choisir le `chat_id` correspondant puis :

```powershell
$env:PROJECT_C_TELEGRAM_CHAT_ID = "123456789"
```

## 5. Tester le canal

```powershell
project-c-campaign notify-test --config config/campaign_controller.example.json --campaign-id smoke-local
```

Le téléphone doit recevoir un message `Projet C — test Telegram`.

## 6. Fonctionnement en cas d'échec

Si `CampaignController.run()` échoue et que le contrôleur a enregistré l'état `FAILED`, le CLI tente immédiatement d'envoyer un message contenant notamment :

- identifiant de campagne ;
- nom de machine ;
- erreur ;
- runs terminés ;
- runs échoués ;
- runs encore actifs ;
- nombre de workers ;
- timestamp d'état.

Si Telegram est inaccessible ou mal configuré, l'erreur de notification est écrite sur stderr mais l'erreur originale de campagne reste prioritaire.

## Limite importante

Cette alerte couvre les erreurs détectées par le contrôleur. Si la machine s'éteint brutalement, perd totalement le réseau ou subit une panne empêchant le processus Python de s'exécuter, elle ne peut pas envoyer sa propre alerte.

Pour couvrir ce cas, il faudra ajouter un heartbeat supervisé par une machine ou un service externe.
