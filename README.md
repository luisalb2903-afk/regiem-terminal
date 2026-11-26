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

## Auf einem Server (Docker)

```bash
docker build -t regime-terminal .
docker run -d --name terminal --restart unless-stopped -p 8000:8000 \
  -e TERMINAL_USER=luis -e TERMINAL_PASSWORD='langes-passwort' \
  -e ANTHROPIC_API_KEY='sk-ant-...' \
  -v $(pwd)/data:/app/data -v $(pwd)/web/data:/app/web/data \
  regime-terminal
```

Für einen Link mit HTTPS davor einen Reverse-Proxy (z. B. Caddy) mit eigener Domain setzen.

## Struktur

```
collector/   Datenquellen (Hyperliquid, Binance-Historie, Fear & Greed, News, Termine) und Download
models/      Modell-Engine, Build, Startseite (home.py) und KI-Einschätzung (briefing.py)
web/         Oberfläche (HTML, CSS, JS)
server.py    Web-Server mit Zugangsschutz und stündlichem Update
```

## Nächste Ausbaustufen

1. Whale-Positionen und Liquidationszonen (CoinGlass-API), Open-Interest-Modell aus der gesammelten Historie
2. Makro und Geopolitik (Zinsen, Dollar, Öl, VIX, Krieg-Index, Schiffs-Engpässe), News-Auswertung mit Claude
3. Gewichtungsmodell statt Mehrheitsabstimmung, Push-Alarme, Trade-Journal über die Wallet-Adresse (nur lesend)

Kein Anlagerat. Backtests zeigen die Vergangenheit, nicht die Zukunft.
