# Regime Terminal

Eigenes Krypto-Terminal für die Perps auf Hyperliquid: sieben Modelle stimmen pro Kerze ab, daraus entsteht ein Konsens (Bullish / Neutral / Bearish). Läuft als Web-App, also auf Handy, Mac und Windows per Link.

## Ansichten

- **Start:** Marktlage des Tages (Konsens über alle Coins), Kachel-Übersicht nach Open Interest, die 5 heißesten Coins, KI-Einschätzung mit Terminen und Szenarien (kein Trading-Signal), Rückfragen an die KI, Wirtschaftstermine, Krypto- und Makro-News.
- **Terminal:** Kurs auf Regime-Bändern, Stimm-Heatmap aller Modelle, Modell-Detail mit einstellbarer Schwelle, aktueller Konsens, Hyperliquid-Kennzahlen (Funding, Open Interest, Premium).
- **Scanner:** alle Coins auf einen Blick, sortierbar nach Open Interest, Konsens oder 24h.
- **Backtest:** Konsens-Strategie gegen Buy & Hold, mit Hyperliquid-Gebühren und echtem Funding; jedes Modell einzeln mit Trefferquote und Vorsprung.

## Modelle

| Modell | Kern |
|---|---|
| Sentiment | Crypto Fear & Greed Index |
| Momentum | volatilitätsbereinigter Trend über mehrere Zeiträume |
| Crash | Logit-Modell über alle Coins, Wahrscheinlichkeit eines Einbruchs |
| HMM | Hidden-Markov-Modell, 2 Regime auf kurzem und mittlerem Trend |
| ATR Flux | Wilder-DMI, Anteil der Aufwärtsbewegung |
| MS-AR | Markov-Switching-AR(1) nach Hamilton |
| Funding | Positionierung über Hyperliquid-Funding, kontra gelesen |

Alles wird walk-forward gerechnet: jede Kerze sieht nur Daten bis zu ihrem Schluss, HMM, MS-AR und Crash werden monatlich nur mit Vergangenheitsdaten neu geschätzt.

## Lokal starten

```bash
pip install -r requirements.txt
python -m collector.fetch_all --full      # erster Lauf: komplette Historie (dauert wegen Rate-Limits ca. 40 Min.)
python -m models.build                    # Modelle rechnen, schreibt web/data/
uvicorn server:app --port 8000            # http://localhost:8000
```

Danach aktualisiert der Server selbst: jede Stunde kurz nach der vollen Stunde (UTC) Daten holen, Modelle neu rechnen, News und Termine laden. Mit `ANTHROPIC_API_KEY` schreibt Claude alle 4 Stunden eine neue Einschätzung und beantwortet Rückfragen auf der Startseite (Modell über `CLAUDE_MODEL`, Standard `claude-sonnet-5-5`).

## Online auf Railway (ein Link für Handy, Mac und PC)

1. Auf railway.com mit GitHub anmelden, **New Project → Deploy from GitHub repo → regiem-terminal**. Railway erkennt `Dockerfile` und `railway.json` (Health-Check `/healthz`) selbst.
2. Im Service **Settings → Region: EU West (Amsterdam)** wählen (kurze Wege nach Frankfurt, keine Sperren bei Börsen-APIs).
3. **Volume anlegen** (Rechtsklick auf den Service → Attach Volume), Mount-Pfad `/data`. Dort liegen Historie und Modelle, sie überstehen jedes Update.
4. Unter **Variables → Raw Editor** eintragen:
   ```
   DATA_DIR=/data
   TERMINAL_USER=luis
   TERMINAL_PASSWORD=<langes Passwort>
   COINALYZE_API_KEY=<key>
   COINGLASS_API_KEY=<key>
   LUNARCRUSH_API_KEY=<key>
   SOSO_API_KEY=<key>
   ANTHROPIC_API_KEY=<key>        # optional: KI-Einschätzung und Rückfragen
   FRED_API_KEY=<key>             # kostenlos auf fredaccount.stlouisfed.org; nötig, weil FRED Server-Anfragen ohne Key oft blockt
   ```
5. **Settings → Networking → Generate Domain**: das ist der Link (z. B. `regiem-terminal.up.railway.app`). Der Browser fragt einmal nach Benutzer und Passwort.

Beim ersten Start ist das Volume leer: Kerzen, Quellen und Modelle sind nach wenigen Minuten da, die Derivate aller Börsen nach etwa 20 Minuten, die Funding-Historie nach etwa 40 Minuten. Danach läuft alles automatisch (stündlich, Derivate alle 4 Stunden). Jeder Push auf `main` löst ein neues Deployment aus. Stand aller Quellen: Ansicht **Info → Status der Datenquellen** oder `/api/status`.

## Auf einem eigenen Server (Docker)

```bash
docker build -t regime-terminal .
docker run -d --name terminal --restart unless-stopped -p 8000:8000 \
  -e DATA_DIR=/data -e TERMINAL_USER=luis -e TERMINAL_PASSWORD='langes-passwort' \
  -e COINALYZE_API_KEY=... -e COINGLASS_API_KEY=... -e LUNARCRUSH_API_KEY=... -e SOSO_API_KEY=... \
  -v $(pwd)/data:/data regime-terminal
```

## Struktur

```
collector/   Datenquellen: Hyperliquid, Binance-Historie, Fear & Greed, News, Termine, Makro (FRED, Polymarket, Deribit,
             DefiLlama, OKX, GPR-Index, IMF PortWatch), Coinalyze, CoinGlass, LunarCrush, SoSoValue
models/      Modell-Engine, Build, Startseite (home.py) und KI-Einschätzung (briefing.py)
web/         Oberfläche (HTML, CSS, JS)
server.py    Web-Server mit Zugangsschutz und stündlichem Update
```

## Nächste Ausbaustufen

1. Derivate-Modell (Open Interest, Liquidationen, Taker-Kaufdruck aller Börsen) walk-forward getestet in den Konsens aufnehmen
2. Gewichtungsmodell statt Mehrheitsabstimmung, Push-Alarme
3. Trade-Journal über die Wallet-Adresse (nur lesend)

Kein Anlagerat. Backtests zeigen die Vergangenheit, nicht die Zukunft.
