# Underlords Lab V1 – Collector und Browser-Dashboard

Erster lokal lauffähiger Prototyp für die Etappen 1 und 2. Python 3.10+; keine Node-Abhängigkeiten, kein Docker, kein Build-Schritt. Flask ist der vorgesehene HTTP-Server; ohne Flask läuft derselbe REST-Dispatcher via Python-Standardbibliothek.

## 1. Sofort testen (ohne laufendes Spiel)

ZIP in einen **neuen Ordner** entpacken und in PowerShell öffnen:

```powershell
python -m pip install -r requirements.txt
python app.py
```

Browser: **http://127.0.0.1:8765/**. Alternativ START_REPLAY.cmd (auch ohne Flask).

Die mitgelieferte Demo enthält einen echten Matchausschnitt aus Desmodulus GSI-Log vom 11.12.2026 (Platz 3, 5 Siege, 4 Niederlagen). Die neun Runden sind im Dropdown wählbar. Angezeigt wird der letzte beobachtete eigene öffentliche Zustand vor jedem Ergebniswechsel, keine vollständige Kampfanimation. Die Demo-SQLite ist technisch eine kleine V3-Datenbank für genau diesen Match.

Mit einer vorhandenen SQLite-Datei:
```powershell
python app.py --replay-db "C:\Pfad\underlords_stats.sqlite"
```
Replay öffnet SQLite ausdrücklich read-only. Der bestehende Collector kann gleichzeitig weiterlaufen, wenn der Replay-Server einen anderen Port bekommt (z. B. `--port 8766`).

## 2. Live-Modus

Den alten GSI-Listener zuerst beenden, falls er Port 8765 verwendet. Die Spielkonfiguration bleibt wie bisher auf `http://127.0.0.1:8765/gsi`.

```powershell
python app.py --live --account-id 84741301
```

Optional den bewährten V3-Statistik-Collector aktivieren, am besten zunächst mit einer **neuen** Datei:
```powershell
python app.py --live --account-id 84741301 --stats-db data\stats.sqlite
```

Später kann per `--stats-db "C:\Pfad\underlords_stats.sqlite"` bewusst die bestehende Datenbank fortgeschrieben werden. Vorher sichern; nicht gleichzeitig den alten schreibenden Collector betreiben. Ohne Option werden nur Logs geschrieben. Der Live-Modus zeigt ausschließlich den eigenen validierten Spieler. Lobbypool/andere Spieler werden derzeit nicht live dargestellt.

## Dateien

- `data/underlords_raw.jsonl`: vollständige HTTP-Request-Bodies als Base64; Empfangszeit, Capture-ID, monotoner Paketindex je Lauf. Auch nicht parsebare Requests werden zuerst gespeichert.
- `data/underlords.jsonl`: parsebare GSI-Objekte inklusive `_gsi`-Metadaten für den bisherigen Collector.
- `raw_to_jsonl.py`: Raw-Archiv erneut decodieren; ungültige Zeilen werden übersprungen und gezählt. Ausgabe darf noch nicht existieren: `python raw_to_jsonl.py data/underlords_raw.jsonl recovered.jsonl`.
- `state_model.py`: zentrales normiertes Eigenzustandsmodell und ID-Katalog.
- `collector_service.py`: Capture, Parsing, Logging und optional SQLite.
- `replay.py`: SQLite read-only Adapter.
- `app.py`: REST/HTTP-Transport und statische UI; wird nur an 127.0.0.1 gebunden.
- `underlords_stats.py`, `underlords_gsi_debug.py`, `underlords_id_catalog.csv`: bestehende V3-Basis unverändert übernommen.
- `web/`: Vanilla JS, CSS Grid, HTML.
- `tests/`: Tests für Raw-Logging, REST-Dispatcher und Replay.

Raw-Logging ist verlustfrei für die empfangenen Body-Bytes, kein HTTP-Netzwerkdump. Base64 braucht etwa 33 % mehr Platz als die ursprünglichen Bytes; das parallele Normal-Log kommt dazu. Logs wachsen derzeit unbegrenzt; bei Bedarf archivieren und rotieren. Die App speichert Daten lokal, keine externen Dienste.

## Statischer Helden- und Item-Katalog

`data/catalog/catalog.json` enthält auf GSI-IDs indizierte Einheiten, Itemvarianten und Allianzen mit deutschen und englischen Namen. Einheiten mit `kind: "placeable"` sind platzierte Objekte. Bei Items steht die jeweilige Variante unter `items[ID].set_base` bzw. `items[ID].set_balance`. Klingenpanzer (10124) hat dort beispielsweise Tier 3 bzw. Tier 2. `description_token` verweist auf den Item-Text der Quelle. Tooltips und Bilder sind im Katalog nicht enthalten.

Der Katalog enthält statische Referenzdaten. Aktives Set und Ranked-Verfügbarkeit stehen auf `null`, bis sie im Spiel geprüft wurden. Der Abgleich mit der lokalen `data/stats.sqlite` deckte die beobachteten positiven Einheiten-IDs aus Board, Shop und Startangeboten sowie Item-IDs aus Inventar und Angeboten ab. Die SQLite-Datei wird für den Import nicht benötigt.

Der Katalog ist beim normalen App-Start offline verfügbar. Der V1-Katalog aus `underlords_id_catalog.csv` ist weiterhin unter `/api/v1/catalog` erreichbar. Der statische Katalog wird über `GET /api/v2/catalog` ausgeliefert.

Zum Reproduzieren aus diesem Ordner einmalig die in `catalog_sources.json` gepinnten Quellen abrufen oder lokal bereitstellen. Das Datum im Beispiel entspricht dem ausgelieferten Katalogstand.

```powershell
python import_catalog.py --download --import-date 2026-12-11
python import_catalog.py --source-dir data/catalog-source --import-date 2026-12-11
```

Für den Offline-Import erwartet `--source-dir` die fünf Quelldateien unter ihren Dateinamen. Beide Wege prüfen SHA-256 und ersetzen die Katalogdatei erst nach erfolgreichem Import. Das eingebettete Manifest dokumentiert Importdatum, Quell-Commits, Dateihashes und Lizenzhinweise. Die Rohquellen liegen außerhalb der Versionsverwaltung. Das Community-Projekt nennt MIT im README, der SteamTracking-Bestand archiviert Valve-Spieldateien. [Community-Quelle](https://github.com/Johannes-T-E/dota-underlords_game-state-interface) · [SteamTracking](https://github.com/SteamTracking/GameTracking-Underlords)

## HTTP-API

| Methode | Pfad | Inhalt |
|---|---|---|
| POST | /gsi | GSI-Body (nur Live) |
| GET | /api/v1/health | Modus, Heartbeat, Fehler |
| GET | /api/v1/state | Eigenes Board, Bank, Items, Allianzen, Shop, Spieler-Metriken |
| GET | /api/v1/catalog | ID-Katalog nach Typ |
| GET | /api/v2/catalog | Offline-Katalog mit Einheiten, Itemvarianten, Allianzen und Quellenmanifest |
| GET | /api/v1/matches | Eigene aufgezeichnete Partien (Replay) |
| GET | /api/v1/rounds?match=ID | Beobachtete Rundenergebnisse (Replay) |
| GET | /api/v1/state?match=ID&round=8 | Snapshot vor Ergebniswechsel Runde 8 (Replay) |

State-Revision und GSI-Sequenz sind getrennt. Shop wird nur gezeigt, wenn private und öffentliche Sequenz zusammenpassen. Ursprüngliche Koordinaten bleiben erhalten; eigene Seite y=0…3, Bank y=-1. Unbekannte IDs werden als Nummern angezeigt. Live-UI pollt einmal pro Sekunde. Es werden keine Shop-Aktionen automatisiert.

## Tests

```powershell
python -m unittest discover -s tests -v
```

Im Entwicklungssystem geprüft: 3 automatisierte Tests, HTTP-Replay über stdlib, 190 echte GSI-Pakete über den Capture-Service mit aktiviertem V3-SQLite-Collector (0 Fehler), Python- und JS-Syntax. Flask und ein lauffähiger Chromium waren dort nicht verfügbar; Flask-Transport und tatsächliche Browserdarstellung sind deshalb noch auf dem Ziel-PC zu prüfen.

Nächste Etappe sind die eigene Startauswahl mit Reroll-Historie und der Ergebnisraum der Startkombinationen. Datenbefund, Replay-Fixture und Umsetzungsschritte stehen im [V2-Plan](STARTAUSWAHL_V2.md).
