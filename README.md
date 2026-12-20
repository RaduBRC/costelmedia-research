# costelmedia-research

Motor de research Instagram pentru CostelMedia, rulat gratis pe GitHub Actions.

## Cum functioneaza
1. Luni dimineata (sau manual din tab-ul Actions), `scripts/run.py` aduce ultimele reels ale conturilor din `accounts.json` prin Apify.
2. Produce `reports/latest.md`: ce merge, ce nu merge, tipare (durata, hook, zile, hashtag-uri).
3. Claude citeste doar acel raport si scrie scripturile de reels pe baza lui.
4. Instructiuni catre motor: se adauga in `tasks.json` (research la conturi noi, postare reel). Se executa automat dupa push.

## Setup (o singura data)
Repo > Settings > Secrets and variables > Actions > New repository secret:
- `APIFY_TOKEN` (obligatoriu): token din contul gratuit Apify (Settings > Integrations). Planul gratuit are 5 USD credit pe luna.
- `IG_USER_ID` si `IG_ACCESS_TOKEN` (optional, doar pentru task-uri `post_reel`): cont Instagram Business/Creator legat de o pagina Facebook si token Meta cu permisiunea de publicare.

## Cost
~275 reels pe rulare, aproximativ 0.7 USD. O rulare pe saptamana inseamna sub 4 USD pe luna. Plafon de siguranta: 1.5 USD per rulare (`MAX_CHARGE_USD`).

## Fisiere
- `accounts.json`: conturile urmarite
- `tasks.json`: comenzi pentru motor
- `reports/latest.md`: raportul (cel pe care il citeste Claude)
- `data/reels.json`: istoric brut
- `scripts/run.py`: motorul (doar biblioteca standard Python)
