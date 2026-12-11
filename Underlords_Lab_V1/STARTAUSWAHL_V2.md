# V2 · Startauswahl und Ergebnisraum

Die Startauswahl mit Reroll-Historie ist umgesetzt. `GET /api/v2/starter` liefert die Wellen, den Stand nach einem Reroll, das beobachtete Fünferteam und zwei Kandidatenräume. Im Browser stehen die drei Angebote je Welle und die anhand des Startteams abgeleitete Auswahl.

## Befund aus dem Replay

- Die lokale `data/stats.sqlite` enthält fünf Partien mit sieben gültigen eigenen Wellen. In zwei Partien ist der Reroll belegt. Beide Male folgt auf das Angebot bei Sequenz 9 ein neues bei Sequenz 10 mit gesetztem Reroll-Flag. Bei Sequenz 11 erscheint das eigene Fünferteam.
- [starter_reroll.json](tests/fixtures/starter_reroll.json) bildet einen dieser Abläufe mit den relevanten Feldern ab. Sequenz 6 enthält Platzhalter, Sequenz 9 zeigt unter anderem Drachen und Champion mit Snapfire und Legionskommandantin, Sequenz 10 enthält die zweite Welle. Nur deren mittleres Ankerpaar (14, 25) ist vollständig im Board aus Sequenz 11 enthalten. Der Testfall stützt eine abgeleitete Auswahl. Eine separate Auswahlmeldung liegt im Mitschnitt nicht vor.
- In den 40 frühen Fünferteams der lokalen Datenbank kommen 42 der 43 Helden aus Katalogtier 1–3 vor. Tusk ist in dieser Stichprobe der einzige fehlende Held. Alle beobachteten Teams bestehen aus unterschiedlichen Helden. Der Befund reicht weder für den Ausschluss von Tusk noch für ein allgemeines Verbot von Dubletten.

## Modell · Eigene Angebote und Reroll

1. Einen gemeinsamen Python-Reducer aus den eigenen Private-Snapshots speisen. Replay löst die eigene Partie und ihren Slot über `Replay.slot()` auf und liest `snapshots` in Sequenzreihenfolge. Live verwendet die durch den bestehenden GSI-Debugger bestätigte eigene Session und Slot-Zuordnung. Die momentane V1-Ansicht liest weiterhin ihren bisherigen State. Für die V2-Ansicht den Verlauf über einen eigenen JSON-Endpunkt ausliefern.
2. Eine Welle enthält die drei Angebote in GSI-Reihenfolge, je zwei positive Helden- und Allianz-IDs, Sequenz und Herkunft. Wiederholte Pakete derselben Welle zusammenfassen. Ein beobachteter Wechsel des Reroll-Flags kann eine neue Welle mit identischem Inhalt kennzeichnen. Gibt es nach dem Flagwechsel nur Platzhalter, bleibt die vorige Welle in der Historie und die aktuelle Anzeige wartet auf gültige Angebote. Bei einem Matchwechsel den Live-Verlauf zurücksetzen.
3. Das erste passende eigene Fünferteam als beobachtetes Board ausweisen. Ankerpaare der zeitlich letzten gültigen Welle davor per Multiset vergleichen. Nur genau ein Treffer ergibt eine abgeleitete Option. Bei null oder mehreren Treffern bleibt die Option unbekannt. Die drei Karten zeigen zunächst nur die je zwei belegten Anker.
4. Die Fixture muss zwei Wellen und als abgeleitete Auswahl Option 2 der zweiten Welle ergeben. Weitere Tests decken identische Pakete, identische Angebote nach Reroll, eine fehlende zweite Welle, doppelte Anker, mehrdeutige Auswahl und den Matchwechsel ab.

Die vorhandenen SQL-Views bleiben für die Auswertung hilfreich. `start_offer_waves` prüft die Arraylängen und nummeriert Wellen pro Match. Für die Startansicht braucht der Reducer zusätzlich positive IDs, Slotgrenzen und den Übergang ab dem Reroll-Flag. `start_offers` prüft die beiden Anker mit getrennten `EXISTS`-Abfragen. Wenn beide IDs identisch sind, kann dieselbe Board-Einheit beide Abfragen erfüllen. Der Multiset-Vergleich berücksichtigt die erforderliche Anzahl pro ID.

## Modell · Hypothetische Startkombinationen

1. Pro Option zwei feste Anker und drei offene Plätze modellieren. Als erste Kandidatenliste die 43 statischen Helden mit Goldkosten 1–3 heranziehen. Die 40 beobachteten Fünferteams stützen diese Liste als Ausgangspunkt. Vor der Berechnung beide Anker gegen diesen Pool prüfen und unauflösbare Angebote als unbekannt ausweisen.
2. Die drei offenen Plätze kanonisch ergänzen und jedes resultierende Fünfer-Multiset einmal zählen. Solange die Dublettenregel offen ist, liefert die Variante mit Wiederholung eine hypothetische Obermenge **unter der Annahme dieses Pools**. Bei zwei verschiedenen Ankern ergeben sich darin 14.190 Ergänzungen vor Allianzfiltern. Das Szenario ohne Wiederholung hat 10.660. Die beiden Zahlen eignen sich als Prüffälle für den Generator.
3. Der zusätzliche Allianzraum zählt unterschiedliche Helden-IDs. Valve beschreibt die erste Stufe beider angebotenen Allianzen als Knockout-Regel. Das Modell verwendet für Drachen zwei und für Champion ein Mitglied. Für die übrigen Allianzen gilt im Modell ein Mitglied als Mindestbedingung, solange die genaue Schwelle im Projekt unbestätigt ist. [Valve-Patchnotizen](https://store.steampowered.com/news/posts/?appgroupname=Dota+Underlords&appids=1046930&enddate=1574882581) · [Drachen](https://liquipedia.net/underlords/Dragon_Alliance) · [Champion](https://dotaunderlords.fandom.com/wiki/Champion)
4. Die UI fasst den Raum mit gestrichelten offenen Plätzen, Anzahl, garantierten Ergänzungen im Modell und bis zu drei Beispielen zusammen. Im Detailbereich geben Balken den Anteil der jeweiligen Ergänzung an gleichgewichteten Modellkombinationen an. Das ist eine explizite Modellannahme. Spielerische Ziehungswahrscheinlichkeiten sind unbekannt.
5. Replay zählt kanonische Fünferteams mit dem jeweiligen Ankerpaar aus früheren Partien der Replay-Datenbank. Es weist Stichprobengröße, passende Beobachtungen und die Zahl verschiedener Teams separat aus. Bei der Prüfung der fünf ausgewählten eigenen Teams lagen alle im Modell ohne Wiederholungen. Für ein Ankerpaar gab es zwei Treffer in 32 früheren Teams. Andere Paare waren bei den vorhandenen Stichprobengrößen seltener oder unbeobachtet. Die Teams belegen keine Häufigkeit der angebotenen Optionen.

Die Startauswahl kann mit dem Mitschnitt implementiert und geprüft werden. Der Katalog ist der statische Ausgangspunkt. Für engere Aussagen zum tatsächlich generierten Ergebnisraum fehlen Belege zur Auswahlregel des Spiels.

## Item-Ansicht

Die eigene offene Item-Auswahl, die Angebotsgeschichte mit Reroll-Flag und das aus dem Board gelesene Inventar stehen in einer Ansicht. Auseinanderlaufende statische Tiers werden als Katalogvarianten angezeigt. Die Item-ID und der Verfügbarkeitsstatus stammen aus GSI.

## Shopkarten, Merge und Pool

Die fünf Karten zeigen Namen, beobachtete Goldkosten und einen sichtbaren Merge-Hinweis mit Zielstern und Quelle. Explizite GSI-Flags gehen vor. Sind beide Flags unbekannt, darf die Vorschau aus dem synchronen eigenen Knockout-Bestand einen regulären Merge ableiten. Ein vorhandener Dreisterner allein sperrt weitere Angebote nicht.

In der eigenen Ansicht stehen physische Einheiten nach Sternstufen und im erkannten Knockout-Modus die nominellen eigenen Basiskopien. Das Replay ergänzt pro Held nominell sichtbare Basiskopien insgesamt, den eigenen Anteil und den Anteil anderer beobachteter Halter. Die Rechnung gewichtet 1/2/3 Sterne mit 1/2/4 Basiskopien. Der Restwert ist nur bei vollständiger Abdeckung als Szenario verfügbar. Eine separate Obergrenze ist auch bei Teilabdeckung möglich. Beides bleibt wegen Gratis-Startern, Spezialeffekten, unsichtbaren Angeboten und Reservierungen ein Modell. Die Live-Ansicht bezieht für den Pool nur den eigenen Bestand ein.
