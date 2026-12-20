# Instructiuni pentru Claude (economie de credite)

- Citeste DOAR `reports/latest.md`. Nu deschide `data/reels.json` (date brute, mare).
- Raspunde in romana fara diacritice, scurt, practic.
- Ca sa dai o comanda motorului: adauga un task in `tasks.json` (status "pending") si fa push. GitHub Actions il executa singur.
  - research: {"id":"t1","type":"research","status":"pending","accounts":["handle"],"limit":20,"add_to_accounts":true (implicit true)}
  - scrape_all: {"id":"t2","type":"scrape_all","status":"pending"}
  - post_reel: {"id":"t3","type":"post_reel","status":"pending","video_url":"https://...mp4","caption":"..."}
- Dupa executie, vezi `status` si `result` in `tasks.json`.
- Costul scraperului e plafonat (MAX_CHARGE_USD, implicit 1.5 USD per rulare). Rulare automata: luni.
