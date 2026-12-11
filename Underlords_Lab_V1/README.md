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

## Karten-Stack und GSI-Messung

Der eigene Shop zeigt fünf Slots in GSI-Reihenfolge. Der Karten-Stack zählt jede beobachtete Kombination aus Shop-Generation und Slot einmal pro Match. Zwei gleiche Karten in zwei Slots zählen doppelt. Wiederholte Pakete und verschwindende Karten zählen nicht erneut. Die Sichtungen geben an, wie oft eine Karte im eigenen Shop beobachtet wurde. GSI kann Generationen oder bereits gekaufte Karten verpassen. Eigene Einheiten sind beobachtete Instanzen auf Board und Bank.

Die Liste zeigt seit der letzten Sichtung nur tatsächlich beobachtete spätere Shop-Generationen. Unbeobachtete IDs zwischen der ersten und letzten belegten Generation sind separat angegeben. Der höchste eigene Sternrang dient als Bestandsinformation. In den fünf Partien der lokalen SQLite-Datei enthielten acht sequenzgleiche Shop- und Board-Snapshots einen angebotenen Helden, der bereits mit drei Sternen im eigenen Bestand vorkam. Darum wird ein sichtbares Angebot auch bei erreichtem Sternrang gezeigt.

Leere Shop-Slots werden als leer angezeigt. Die Mitschnitte verwenden dafür `unit_id: -1`. Ein **abgeleiteter Kauf** erscheint zusätzlich zur Sichtungszahl, wenn direkt aufeinanderfolgende eigene Shop- und Board-Snapshots derselben Generation einen geleerten Slot, den passenden Goldabzug und einen passenden Bestandszuwachs zeigen. Bei einer Zusammenführung muss auch die Kaufvorschau zum beobachteten neuen Sternrang passen. Sequenzlücken und widersprüchliche Slots sind von der Kaufableitung ausgeschlossen. `GET /api/v2/card-stack` enthält unter `purchase_events` Shop-Generation, Sequenz, Slot, Helden-ID, Kosten und gegebenenfalls den erreichten Sternrang.

Live ist die Verfügbarkeit im eigenen Shop direkt beobachtbar. Den globalen Restpool liefert GSI nicht. Im Replay gibt es ein bedingtes Knockout-Modell mit 30/20/18/12/10 Kopien pro Tier und nominell 1/2/4 pro Sternstufe. Es verwendet pro Lobby-Slot das letzte öffentliche Board bis zum gewählten Replay-Snapshot. Aktive Boards müssen an derselben Sequenz oder maximal 15 Sekunden davor beobachtet worden sein. Ausscheiden wird erst ab einem entsprechenden Snapshot berücksichtigt. Bei Abdeckungslücken bleibt der Modellrest offen. Starterkarten, temporäre Sternstufen und Shop-Reservierungen sind im Modell nicht kalibriert. „0 im Replay-Modell“ ist daher ein Hinweis unter diesen Annahmen. Ein sichtbares eigenes Angebot hat Vorrang. [Valve-Patchnotizen zum Pool](https://store.steampowered.com/news/posts/?appids=1046930&enddate=1595536087) · [Knockout-Zusammenführungen](https://dotaunderlords.fandom.com/wiki/Knockout)

Die separate **Modell-Obergrenze** ist auch bei Teilabdeckung verfügbar. Pro sichtbarer Einheit wird der Verkaufswert durch den Katalog-Kaufpreis geteilt und aufgerundet. Unter der Annahme, dass der Verkaufswert die gezahlte Summe nicht übersteigt, ergibt das eine Mindestzahl bezahlter Kopien. Die Obergrenze zieht sie von der angenommenen Poolkapazität ab und setzt voraus, dass die bezahlten Kopien aus diesem Pool stammen. Gratis-Starter mit Verkaufswert 0 liefern keine bezahlten Kopien. Es zählen nur aktive, sequenzgleiche Boards. Live verwendet die App dafür ausschließlich den eigenen, zum Shop synchronen Bestand. Im Replay zeigt die App die Anzahl der einbezogenen Boards. Bei einem Konflikt mit einer sichtbaren Karte bleibt die Obergrenze offen. [Valve-Patchnotizen zum Verkaufswert der Starter](https://store.steampowered.com/news/posts/?appids=1046930&enddate=1575321550)

Die Live-UI fragt alle 250 ms ab. Sie zeigt das Alter des privaten Shop-Snapshots, den letzten GSI-Paketabstand, die Verarbeitungszeit des letzten gültigen Pakets inklusive Logs und optionaler SQLite-Schreibvorgänge sowie die Abrufzeit der Browser-API. `/api/v1/health` enthält zusätzlich die Zeit bis zur letzten Aktualisierung des Shop-Modells. Ein Spielzeitpunkt für die einzelne Shopaktion liegt im Mitschnitt nicht vor.

```powershell
python measure_gsi.py data/underlords_raw.jsonl --account-id 84741301
```

Der Befehl trennt Abstände zwischen allen Paketen von Abständen zwischen Paketen, die erstmals eine eigene Shop-Generation mit Karten enthalten. Mehrere erstmals beobachtete Generationen in demselben Paket werden gesondert ausgewiesen. Lücken sind fehlende IDs innerhalb der beobachteten Spanne. Zwischen den neuen Kartenreihen liegen auch Kampf- und Denkpausen.

Im vorhandenen Mitschnitt liegen die 184 Paketabstände im Median bei 3.044 ms und P95 bei 16.386 ms. Die 39 beobachteten Shop-Generationen kamen in 38 Paketen an. Ein Paket enthielt zwei neue Generationen. Der Median zwischen Paketen mit neuen Kartenreihen liegt bei 8.453 ms. Die lokal vorgefundene Konfiguration setzt `buffer` auf 0,1 s, `throttle` auf 0,5 s und `heartbeat` auf 2,5 s. Das Raw-Log selbst enthält diese Einstellungen nicht.

Beim erneuten Verarbeiten der 185 Paketkörper auf diesem PC lag die Serverzeit über je zwei Durchläufe ohne SQLite bei 7,1 ms im Median und 14,3 ms P95. Mit frischer SQLite-Datei waren es 16,3 ms im Median und 35,8 ms P95. Die Zeitwerte beginnen beim Eintritt in den Collector und schließen das Warten auf GSI sowie den Browserabruf aus.

Für einen Vergleich getrennte Raw-Logs pro GSI-Konfiguration aufnehmen und in beiden Läufen dieselbe Serie manueller Rerolls im Freistil verwenden. Die gespiegelte Valve-Beispielkonfiguration dokumentiert `buffer`, `throttle` und `heartbeat` sowie den Empfangsendpunkt. [GSI-Beispielkonfiguration](https://github.com/SteamTracking/GameTracking-Underlords/blob/master/game/dac/pak01_dir/cfg/gamestate_integration/gamestate_integration_sample.cfg)

### Reroll bis Anzeige messen

Für einen Durchlauf einen eigenen Raw-Mitschnitt mit genau einer Partie verwenden. Pro Lauf neue Dateinamen wählen, da der Collector an vorhandene Dateien anhängt.

```powershell
python app.py --live --account-id 84741301 --raw-log data/reroll_raw.jsonl --log data/reroll_gsi.jsonl
```

Das Dashboard unter `http://127.0.0.1:8765/?timing=1` zeigt eine UTC-Uhr. Spiel, Uhr und Dashboard gemeinsam aufnehmen. Die Zeit des manuellen Reroll-Klicks und optional die Zeit der ersten Anzeige im Browser aus der Aufnahme markieren. Die Browser-Zeile unter dem Shop zeigt die neue Generation zum Zuordnen. Die Aktions- und Anzeigemarken als ISO-Zeit mit Zeitzone in eine CSV eintragen. Das folgende Beispiel enthält illustrative Marken.

```csv
generation,action_at,visible_at
12,2026-12-11T20:01:02.100+01:00,2026-12-11T20:01:02.850+01:00
13,2026-12-11T20:01:05.200+01:00,
```

```powershell
python measure_gsi.py data/reroll_raw.jsonl --account-id 84741301 --markers data/reroll_markers.csv
```

Der Befehl ordnet jeder Marke das erste GSI-Paket mit Karten der betreffenden Generation zu. Mit `visible_at` gibt er zusätzlich GSI bis Anzeige und Klick bis Anzeige aus. Fehlende Generationen oder widersprüchliche Zeitstempel stehen separat in der Ausgabe. Bei Video-Marken begrenzt die Bildrate die Genauigkeit.

## Startauswahl

Live öffnet sich die eigene Startauswahl beim ersten gültigen Angebot. Im Replay ist sie im Abschnitt **Startauswahl** abrufbar. Die Wellen bleiben im Dropdown verfügbar. Nach einem Reroll ohne gültiges Folgeangebot wartet die Anzeige auf das neue Angebot. Die Anker beider Wellen werden aus dem GSI-Mitschnitt übernommen. Ein eindeutig passendes Ankerpaar verbindet das beobachtete Fünferteam mit einer Option. Die Anzeige kennzeichnet diese Zuordnung als abgeleitet.

Der Ergebnisraum verwendet die 43 statischen Helden mit Goldkosten 1–3. Für zwei verschiedene Anker ergibt das vor Allianzfiltern 14.190 Fünferteams mit erlaubten Wiederholungen und 10.660 ohne Wiederholungen. Das zusätzliche Allianzmodell und die historische Replay-Stichprobe werden separat angezeigt. Die Detailansicht zeigt wenige Beispiele und Anteile innerhalb des gleichgewichteten Modells. Die tatsächlichen Ziehungswahrscheinlichkeiten sind aus dem Mitschnitt nicht bestimmbar.

## HTTP-API

| Methode | Pfad | Inhalt |
|---|---|---|
| POST | /gsi | GSI-Body (nur Live) |
| GET | /api/v1/health | Modus, Heartbeat, Fehler |
| GET | /api/v1/state | Eigenes Board, Bank, Items, Allianzen, Shop, Spieler-Metriken |
| GET | /api/v1/catalog | ID-Katalog nach Typ |
| GET | /api/v2/catalog | Offline-Katalog mit Einheiten, Itemvarianten, Allianzen und Quellenmanifest |
| GET | /api/v2/card-stack | Shop-Slots, beobachtete Sichtungen, eigene Einheiten und Replay-Poolmodell. Im Replay optional `match` und `round` |
| GET | /api/v2/starter | Eigene Startangebote und Reroll-Historie, beobachtetes Fünferteam und hypothetische Kandidatenräume. Im Replay optional `match` und `round` |
| GET | /api/v2/item-rewards | Eigene Item-Angebote samt Verfügbarkeit, Katalogvarianten und Angebotswellen. Im Replay optional `match` und `round` |
| GET | /api/v1/matches | Eigene aufgezeichnete Partien (Replay) |
| GET | /api/v1/rounds?match=ID | Beobachtete Rundenergebnisse (Replay) |
| GET | /api/v1/state?match=ID&round=8 | Snapshot vor Ergebniswechsel Runde 8 (Replay) |

State-Revision und GSI-Sequenz sind getrennt. Der Karten-Stack kennzeichnet im Live-Modus abweichende Shop- und Board-Sequenzen. Im Replay erscheint der Shop des gewählten Snapshots bei passender Private-Sequenz. Ursprüngliche Koordinaten bleiben erhalten; eigene Seite y=0…3, Bank y=-1. Unbekannte IDs werden als Nummern angezeigt.

## Tests

```powershell
python -m unittest discover -s tests -v
```

Die Tests decken unter anderem Raw-Logging, REST, Replay und den Karten-Stack ab. Die Shop-Tests prüfen wiederholte oder verspätete Snapshots, doppelte Karten, Matchwechsel und das Replay-Poolmodell bei fehlenden oder widersprüchlichen Beobachtungen.

Datenbefund, Replay-Fixture und offene Annahmen zur Startauswahl stehen im [V2-Plan](STARTAUSWAHL_V2.md).

**Item-Ansicht.** Das Dashboard zeigt die Wahl aus `oldest_unclaimed_reward` in GSI-Reihenfolge. Ältere Wellen und beobachtete Reroll-Flags sind in der Historie sichtbar. Unterschiedliche Katalog-Tiers erscheinen als Varianten. Das Inventar darunter zeigt erworbene Items und ihren Träger, soweit die Zuordnung vorliegt.

**Merge-Ansicht.** Jede Shopkarte kann ein Merge-Ziel mit Quelle anzeigen. GSI-Vorschauen haben Vorrang. Bei fehlenden Flags kann das Knockout-Modell mit synchronem eigenem Board einen regulären Merge ableiten. Im Replay stehen nominell gebundene Basiskopien aus öffentlichen Boards direkt auf der Shopkarte. Die Karten-Stack-Liste schlüsselt den Wert nach eigenem Bestand und anderen sichtbaren Haltern auf. Live bleibt die Anzeige auf eigenen Bestand und eigene Angebote begrenzt.
