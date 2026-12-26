# Collection Tracker

## Kategorien und Felder

**Kategorie hinzufügen** bietet Vorlagen und «Eigene Kategorie». Eine Vorlage ist
nur ein Startpunkt. Über **Kategorie anpassen** lässt sich jederzeit alles ändern:

- Name, Symbol, Farbe, Einheit (Packung, Set, Flasche …), Vorwarnzeit
- Felder hinzufügen, umbenennen, verschieben, ausblenden oder löschen
- Feldtyp, Auswahlwerte und Einheit
- ob ein Feld auf der Karte erscheint und als Filter angeboten wird

Fest sind nur Name, Menge und Foto. Ein ausgeblendetes Feld behält seine Werte,
beim Löschen oder bei einem unpassenden Typwechsel warnt die App vorher.

| Feldtyp | Besonderheit |
|---|---|
| Ablaufdatum, Ablaufjahr | Hinweis «Läuft bald ab» und «Abgelaufen» |
| Mindestbestand | Hinweis «Nachkaufen», wenn die Menge darunter liegt |
| Betrag | Gesamtwert (Betrag × Menge) in der Statistik |
| Auswahlliste, Schlagwörter, Ja/Nein, Bewertung | Aufschlüsselung in der Statistik |

Gelöschte Einträge und Kategorien lassen sich direkt danach über «Rückgängig»
zurückholen.

## Home Assistant

`GET /api/summary` liefert Anzahl, Abgelaufenes, bald Ablaufendes und
Nachzukaufendes pro Kategorie. Dafür im Add-on unter **Netzwerk** einen Port
eintragen (z. B. 5060). Achtung: Über diesen Port ist die App im Heimnetz ohne
Anmeldung erreichbar.

```yaml
rest:
  - resource: http://homeassistant.local:5060/api/summary
    scan_interval: 3600
    sensor:
      - name: "Vorräte bald abgelaufen"
        value_template: "{{ value_json.soon }}"
        json_attributes: [categories]
```

## Daten

Datenbank und Fotos liegen unter `/share/collection-tracker`, getrennt vom Wine
Tracker. Eine Sicherung (ZIP mit Fotos und CSV-Tabellen) gibt es in den Einstellungen.

## Entwicklung

```
uv run --no-project --with-requirements requirements.txt python app/app.py
uv run --no-project --with-requirements requirements.txt --with pytest pytest tests
```
