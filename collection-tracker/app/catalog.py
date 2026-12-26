"""Category templates and field types.

Templates are only starting points: they are copied into the database when a
category is created, and every field can be changed, hidden or removed there.
"""
import re
from datetime import date
from urllib.parse import urlparse

FIELD_TYPES = {
    "text": "Text",
    "textarea": "Mehrzeiliger Text",
    "number": "Zahl",
    "price": "Betrag",
    "select": "Auswahlliste",
    "tags": "Schlagwörter (mehrere)",
    "bool": "Ja / Nein",
    "rating": "Bewertung (Sterne)",
    "date": "Datum",
    "year": "Jahr",
    "expiry": "Ablaufdatum (mit Warnung)",
    "expiry_year": "Ablaufjahr (mit Warnung)",
    "minstock": "Mindestbestand (mit Warnung)",
    "url": "Link",
}

# Icons offered in the picker. Every name must be part of static/lucide.css
# (see scripts/build-icons.py).
CATEGORY_ICONS = """
package archive box snowflake refrigerator apple carrot soup beef fish milk egg
wheat cookie wine beer martini coffee cup-soda leaf flower-2 sprout blocks
toy-brick puzzle dices gamepad-2 joystick film clapperboard tv disc disc-3
disc-album music guitar headphones book book-open library newspaper layers
stamp coins gem watch crown trophy medal car bike plane train-front rocket
wrench hammer drill plug battery-full lightbulb laptop smartphone camera
printer cable pill briefcase-medical spray-can shirt footprints backpack
shopping-bag baby paw-print ticket gift credit-card key file-text palette
scissors tent dumbbell house sofa star heart
""".split()


def f(key, label, type="text", options=None, unit="", card=False, filter=False):
    return {"key": key, "label": label, "type": type, "options": options or [],
            "unit": unit, "card": card, "filter": filter, "hidden": False}


# ── Fields shared by many templates ──────────────────────────────────────────

def location(label="Lagerort"):
    return f("location", label, card=True, filter=True)


def rating():
    return f("rating", "Bewertung", "rating", card=True, filter=True)


def notes():
    return f("notes", "Notizen", "textarea", card=True)


def purchase():
    return [
        f("purchased_on", "Gekauft am", "date"),
        f("purchased_at", "Gekauft bei"),
        f("price", "Kaufpreis", "price", card=True),
    ]


def lent():
    return f("lent_to", "Verliehen an", card=True, filter=True)


def value():
    return f("value", "Aktueller Wert", "price", card=True)


CONDITION = ["Neu / OVP", "Sehr gut", "Gut", "Gebraucht", "Beschädigt"]
MEDIA_CONDITION = ["Mint (M)", "Near Mint (NM)", "Very Good Plus (VG+)",
                   "Very Good (VG)", "Good (G)", "Poor (P)"]
AGE_RATING = ["0", "6", "12", "16", "18"]


def condition(options=None):
    return f("condition", "Zustand", "select", options or CONDITION, card=True, filter=True)


def template(id, group, name, icon, color, units, name_label, fields, warn_days=30, description=""):
    return {"id": id, "group": group, "name": name, "icon": icon, "color": color,
            "unit_one": units[0], "unit_many": units[1], "name_label": name_label,
            "warn_days": warn_days, "description": description, "fields": fields}


FOOD, MEDIA, GAMES, COLLECT, HOME = (
    "Essen & Trinken", "Medien", "Spiel & Spass", "Sammeln", "Haushalt & Alltag")

TEMPLATES = [
    # ── Essen & Trinken ──────────────────────────────────────────────────────
    template("freezer", FOOD, "Tiefkühler", "snowflake", "#38a3d1", ("Packung", "Packungen"), "Produkt", [
        f("kind", "Art", "select", ["Fleisch", "Fisch", "Gemüse", "Früchte", "Brot & Gebäck",
                                    "Fertiggericht", "Selbst gekocht", "Glace", "Kräuter", "Anderes"],
          card=True, filter=True),
        f("frozen_on", "Eingefroren am", "date", card=True),
        f("best_before", "Haltbar bis", "expiry", card=True),
        f("weight", "Gewicht pro Packung", "number", unit="g", card=True),
        f("portions", "Portionen pro Packung", "number"),
        location("Schublade / Fach"),
        f("homemade", "Selbst gemacht", "bool", filter=True),
        f("preparation", "Zubereitung", "textarea"),
        notes(),
    ], description="Was liegt wo, seit wann und wie lange noch gut?"),
    template("pantry", FOOD, "Vorratskammer", "soup", "#f08c3a", ("Stück", "Stück"), "Produkt", [
        f("kind", "Art", "select", ["Konserven", "Teigwaren & Reis", "Backzutaten", "Saucen & Öle",
                                    "Müesli & Frühstück", "Snacks & Süsses", "Getränke", "Notvorrat", "Anderes"],
          card=True, filter=True),
        f("brand", "Marke", card=True),
        f("content", "Inhalt", card=True),
        f("best_before", "Haltbar bis", "expiry", card=True),
        f("min_stock", "Mindestbestand", "minstock"),
        location("Regal / Fach"),
        f("opened_on", "Geöffnet am", "date"),
        f("allergens", "Allergene", "tags", filter=True),
        f("price", "Preis", "price"),
        notes(),
    ], description="Mit Haltbarkeit und Mindestbestand zum Nachkaufen."),
    template("wine", FOOD, "Wein", "wine", "#a8324a", ("Flasche", "Flaschen"), "Name", [
        f("kind", "Typ", "select", ["Rotwein", "Weisswein", "Rosé", "Schaumwein", "Dessertwein",
                                    "Likörwein", "Anderes"], card=True, filter=True),
        f("year", "Jahrgang", "year", card=True, filter=True),
        f("producer", "Produzent", card=True),
        f("region", "Region", card=True, filter=True),
        f("grape", "Rebsorten", "tags", card=True, filter=True),
        f("drink_from", "Trinken ab", "year"),
        f("drink_until", "Trinken bis", "expiry_year", card=True),
        f("format", "Flaschengrösse", "number", unit="l"),
        f("alcohol", "Alkohol", "number", unit="%"),
        f("pairing", "Passt zu", "tags"),
        rating(), location(), *purchase(), notes(),
    ], description="Einfacher Weinkeller, ohne die Spezialfunktionen des Wine Trackers."),
    template("spirits", FOOD, "Spirituosen", "martini", "#e0569b", ("Flasche", "Flaschen"), "Name", [
        f("kind", "Art", "select", ["Whisky", "Gin", "Rum", "Vodka", "Tequila & Mezcal", "Cognac & Brandy",
                                    "Obstbrand", "Likör", "Bitter & Aperitif", "Anderes"], card=True, filter=True),
        f("producer", "Destillerie / Marke", card=True, filter=True),
        f("origin", "Herkunft", card=True, filter=True),
        f("age", "Alter", "number", unit="Jahre", card=True),
        f("alcohol", "Alkohol", "number", unit="% Vol.", card=True),
        f("volume", "Inhalt", "number", unit="cl"),
        f("cask", "Fassart"),
        f("fill_level", "Füllstand", "select", ["Ungeöffnet", "Fast voll", "Halb voll", "Fast leer"],
          card=True, filter=True),
        f("opened_on", "Geöffnet am", "date"),
        f("aroma", "Aromen", "tags"),
        rating(), location(), *purchase(), notes(),
    ]),
    template("beer", FOOD, "Bier", "beer", "#eab308", ("Flasche", "Flaschen"), "Name", [
        f("style", "Bierstil", "select", ["Lager", "Pils", "Weizen", "IPA", "Pale Ale", "Stout & Porter",
                                          "Sauerbier", "Amber", "Belgisch", "Alkoholfrei", "Anderes"],
          card=True, filter=True),
        f("brewery", "Brauerei", card=True, filter=True),
        f("origin", "Herkunft", card=True),
        f("alcohol", "Alkohol", "number", unit="%", card=True),
        f("ibu", "Bittere", "number", unit="IBU"),
        f("volume", "Inhalt", "number", unit="cl"),
        f("best_before", "Haltbar bis", "expiry", card=True),
        rating(), location(), f("price", "Preis", "price"), notes(),
    ]),
    template("coffee", FOOD, "Kaffee & Tee", "coffee", "#0ea5a4", ("Packung", "Packungen"), "Sorte", [
        f("kind", "Art", "select", ["Kaffeebohnen", "Kaffee gemahlen", "Kapseln", "Schwarztee", "Grüntee",
                                    "Kräutertee", "Früchtetee", "Anderes"], card=True, filter=True),
        f("brand", "Rösterei / Marke", card=True, filter=True),
        f("origin", "Herkunft", card=True),
        f("roast", "Röstgrad", "select", ["Hell", "Mittel", "Dunkel"], card=True, filter=True),
        f("roasted_on", "Geröstet am", "date"),
        f("best_before", "Haltbar bis", "expiry", card=True),
        f("weight", "Gewicht", "number", unit="g"),
        f("aroma", "Aromen", "tags", card=True),
        f("recipe", "Mahlgrad / Rezept", "textarea"),
        rating(), f("min_stock", "Mindestbestand", "minstock"), f("price", "Preis", "price"), notes(),
    ]),
    template("spices", FOOD, "Gewürze", "leaf", "#5b9a3c", ("Glas", "Gläser"), "Gewürz", [
        f("form", "Form", "select", ["Ganz", "Gemahlen", "Gerebelt", "Mischung", "Paste"], card=True, filter=True),
        f("brand", "Marke", card=True),
        f("best_before", "Haltbar bis", "expiry", card=True),
        f("heat", "Schärfe", "select", ["Mild", "Mittel", "Scharf", "Sehr scharf"], card=True, filter=True),
        f("uses", "Passt zu", "tags", card=True, filter=True),
        f("min_stock", "Mindestbestand", "minstock"),
        location(), notes(),
    ]),
    # ── Medien ───────────────────────────────────────────────────────────────
    template("movies", MEDIA, "DVDs & Blu-rays", "film", "#5c6bc0", ("Exemplar", "Exemplare"), "Titel", [
        f("format", "Format", "select", ["DVD", "Blu-ray", "4K UHD", "Blu-ray 3D", "VHS", "Digital"],
          card=True, filter=True),
        f("kind", "Art", "select", ["Film", "Serie", "Dokumentation", "Konzert"], filter=True),
        f("year", "Erscheinungsjahr", "year", card=True),
        f("genre", "Genre", "tags", card=True, filter=True),
        f("director", "Regie", card=True),
        f("cast", "Besetzung", "tags"),
        f("runtime", "Laufzeit", "number", unit="Min."),
        f("age_rating", "Altersfreigabe", "select", AGE_RATING, filter=True),
        f("languages", "Sprachen", "tags"),
        f("region_code", "Regionalcode"),
        f("edition", "Edition"),
        f("season", "Staffel"),
        f("seen", "Gesehen", "bool", card=True, filter=True),
        rating(), location("Regal"), lent(), condition(), *purchase(),
        f("ean", "EAN / Barcode"), notes(),
    ]),
    template("cds", MEDIA, "CDs", "disc", "#26a69a", ("CD", "CDs"), "Albumtitel", [
        f("artist", "Interpret", card=True, filter=True),
        f("year", "Erscheinungsjahr", "year", card=True),
        f("genre", "Genre", "tags", card=True, filter=True),
        f("kind", "Art", "select", ["Album", "Single", "EP", "Compilation", "Live", "Soundtrack", "Hörbuch"],
          card=True, filter=True),
        f("label", "Label"),
        f("discs", "Anzahl Discs", "number"),
        f("tracks", "Titelliste", "textarea"),
        f("catalog_no", "Katalognummer"),
        f("ripped", "Digitalisiert", "bool", filter=True),
        rating(), condition(), location("Regal"), lent(), *purchase(),
        f("ean", "EAN / Barcode"), notes(),
    ]),
    template("vinyl", MEDIA, "Schallplatten", "disc-3", "#7e57c2", ("Platte", "Platten"), "Albumtitel", [
        f("artist", "Interpret", card=True, filter=True),
        f("size", "Format", "select", ["LP 12\"", "Maxi 12\"", "EP 10\"", "Single 7\"", "Box-Set"],
          card=True, filter=True),
        f("speed", "Geschwindigkeit", "select", ["33⅓", "45", "78"], unit="U/min"),
        f("year", "Pressjahr", "year", card=True),
        f("original_year", "Originaljahr", "year"),
        f("genre", "Genre", "tags", card=True, filter=True),
        f("label", "Label"),
        f("catalog_no", "Katalognummer"),
        f("pressing", "Pressung / Land"),
        f("color", "Vinylfarbe"),
        f("media_condition", "Zustand Platte", "select", MEDIA_CONDITION, card=True, filter=True),
        f("sleeve_condition", "Zustand Hülle", "select", MEDIA_CONDITION),
        f("cleaned_on", "Zuletzt gereinigt", "date"),
        f("tracks", "Titelliste", "textarea"),
        f("discogs", "Discogs-Link", "url"),
        rating(), location("Regal"), *purchase(), value(), notes(),
    ]),
    template("books", MEDIA, "Bücher", "book-open", "#3b82f6", ("Exemplar", "Exemplare"), "Titel", [
        f("author", "Autor/in", card=True, filter=True),
        f("genre", "Genre", "tags", card=True, filter=True),
        f("status", "Lesestatus", "select", ["Ungelesen", "Am Lesen", "Gelesen", "Abgebrochen"],
          card=True, filter=True),
        f("format", "Format", "select", ["Hardcover", "Taschenbuch", "E-Book", "Hörbuch"], filter=True),
        f("series", "Reihe", card=True, filter=True),
        f("volume", "Band", "number"),
        f("publisher", "Verlag"),
        f("year", "Erscheinungsjahr", "year"),
        f("pages", "Seiten", "number"),
        f("language", "Sprache", filter=True),
        f("isbn", "ISBN"),
        f("read_on", "Gelesen am", "date"),
        rating(), location("Regal"), lent(), *purchase(), notes(),
    ]),
    template("comics", MEDIA, "Comics & Manga", "library", "#ef6c57", ("Heft", "Hefte"), "Titel", [
        f("series", "Serie", card=True, filter=True),
        f("number", "Nummer / Band", "number", card=True),
        f("kind", "Art", "select", ["Comic", "Manga", "Graphic Novel", "Sammelband"], card=True, filter=True),
        f("publisher", "Verlag", card=True, filter=True),
        f("author", "Text"),
        f("artist", "Zeichnung"),
        f("year", "Erscheinungsjahr", "year"),
        f("variant", "Variant / Erstausgabe"),
        f("grade", "Grading (z. B. CGC)", "number"),
        f("isbn", "ISBN"),
        f("read", "Gelesen", "bool", filter=True),
        condition(), rating(), location(), lent(), *purchase(), value(), notes(),
    ]),
    # ── Spiel & Spass ────────────────────────────────────────────────────────
    template("lego", GAMES, "LEGO", "toy-brick", "#e0a800", ("Set", "Sets"), "Set-Name", [
        f("set_no", "Set-Nummer", card=True),
        f("theme", "Themenwelt", "select", ["City", "Technic", "Star Wars", "Creator / Expert", "Icons", "Ideas",
                                            "Harry Potter", "Marvel / DC", "Ninjago", "Friends", "Architecture",
                                            "Speed Champions", "Duplo", "Classic", "Anderes"], card=True, filter=True),
        f("year", "Erscheinungsjahr", "year", card=True),
        f("pieces", "Teile", "number", card=True),
        f("minifigs", "Minifiguren", "number"),
        f("status", "Status", "select", ["Versiegelt", "Aufgebaut", "Zerlegt", "Im Bau"], card=True, filter=True),
        f("complete", "Vollständig", "bool", filter=True),
        f("missing", "Fehlende Teile", "textarea"),
        f("box", "Karton vorhanden", "bool"),
        f("manual", "Anleitung vorhanden", "bool"),
        f("retired", "Nicht mehr erhältlich (EOL)", "bool", filter=True),
        f("link", "Link (Brickset, BrickLink …)", "url"),
        rating(), location(), *purchase(), value(), notes(),
    ]),
    template("videogames", GAMES, "Videospiele", "gamepad-2", "#43a047", ("Spiel", "Spiele"), "Titel", [
        f("platform", "Plattform", "select", ["PlayStation 5", "PlayStation 4", "Xbox Series", "Xbox One",
                                              "Nintendo Switch 2", "Nintendo Switch", "PC", "Retro", "Anderes"],
          card=True, filter=True),
        f("genre", "Genre", "tags", card=True, filter=True),
        f("status", "Status", "select", ["Ungespielt", "Am Spielen", "Durchgespielt", "100 %", "Abgebrochen"],
          card=True, filter=True),
        f("medium", "Medium", "select", ["Disc", "Modul", "Digital"], filter=True),
        f("year", "Erscheinungsjahr", "year"),
        f("developer", "Entwickler / Publisher"),
        f("players", "Spieleranzahl"),
        f("age_rating", "Altersfreigabe", "select", AGE_RATING, filter=True),
        f("completeness", "Umfang", "select", ["Komplett mit Hülle", "Ohne Anleitung", "Nur Datenträger"]),
        f("playtime", "Spielzeit", "number", unit="Std."),
        rating(), condition(), location(), lent(), *purchase(), value(), notes(),
    ]),
    template("boardgames", GAMES, "Brettspiele", "dices", "#d9534f", ("Spiel", "Spiele"), "Titel", [
        f("players_min", "Spieler min.", "number", card=True),
        f("players_max", "Spieler max.", "number", card=True),
        f("duration", "Spieldauer", "number", unit="Min.", card=True),
        f("age", "Alter ab", "number", unit="Jahre"),
        f("kind", "Art", "tags", card=True, filter=True),
        f("complexity", "Komplexität", "select", ["Einfach", "Mittel", "Anspruchsvoll", "Expertenspiel"],
          card=True, filter=True),
        f("cooperative", "Kooperativ", "bool", filter=True),
        f("expansion", "Erweiterung zu"),
        f("author", "Autor/in"),
        f("publisher", "Verlag"),
        f("complete", "Vollständig", "bool"),
        f("last_played", "Zuletzt gespielt", "date"),
        f("rules", "Link zur Anleitung", "url"),
        rating(), location(), lent(), *purchase(), notes(),
    ]),
    template("puzzles", GAMES, "Puzzles", "puzzle", "#00897b", ("Puzzle", "Puzzles"), "Motiv", [
        f("pieces", "Teile", "number", card=True),
        f("brand", "Hersteller", card=True, filter=True),
        f("size", "Masse", card=True),
        f("status", "Status", "select", ["Neu", "Angefangen", "Fertig", "Aufgehängt"], card=True, filter=True),
        f("difficulty", "Schwierigkeit", "select", ["Leicht", "Mittel", "Schwer"], filter=True),
        f("complete", "Vollständig", "bool", filter=True),
        f("finished_on", "Fertiggestellt am", "date"),
        rating(), location(), lent(), f("price", "Kaufpreis", "price"), notes(),
    ]),
    # ── Sammeln ──────────────────────────────────────────────────────────────
    template("cards", COLLECT, "Sammelkarten", "layers", "#f2643d", ("Karte", "Karten"), "Kartenname", [
        f("game", "Spiel / Serie", "select", ["Pokémon", "Magic", "Yu-Gi-Oh!", "One Piece", "Lorcana", "Panini",
                                              "Sport", "Anderes"], card=True, filter=True),
        f("set", "Set / Edition", card=True, filter=True),
        f("number", "Kartennummer", card=True),
        f("rarity", "Seltenheit", card=True, filter=True),
        f("language", "Sprache", filter=True),
        f("foil", "Holo / Foil", "bool", filter=True),
        condition(["Mint", "Near Mint", "Excellent", "Good", "Light Played", "Played", "Poor"]),
        f("grading", "Grading-Firma", "select", ["PSA", "BGS", "CGC", "Andere"]),
        f("grade", "Grading-Note", "number"),
        location("Ordner / Box"), *purchase(), value(), notes(),
    ]),
    template("coins", COLLECT, "Münzen", "coins", "#f5b301", ("Münze", "Münzen"), "Bezeichnung", [
        f("country", "Land", card=True, filter=True),
        f("denomination", "Nennwert", card=True),
        f("year", "Prägejahr", "year", card=True),
        f("mint", "Prägestätte"),
        f("metal", "Material", "select", ["Gold", "Silber", "Platin", "Kupfer", "Nickel", "Bimetall", "Anderes"],
          card=True, filter=True),
        f("fineness", "Feingehalt", "number", unit="‰"),
        f("weight", "Gewicht", "number", unit="g"),
        f("diameter", "Durchmesser", "number", unit="mm"),
        condition(["Polierte Platte (PP)", "Stempelglanz (st)", "Vorzüglich (vz)", "Sehr schön (ss)",
                   "Schön (s)", "Gut erhalten (ge)"]),
        f("mintage", "Auflage", "number"),
        f("catalog_no", "Katalognummer"),
        f("certificate", "Zertifikat vorhanden", "bool"),
        location(), *purchase(), value(), notes(),
    ]),
    template("stamps", COLLECT, "Briefmarken", "stamp", "#a1557a", ("Marke", "Marken"), "Bezeichnung", [
        f("country", "Land", card=True, filter=True),
        f("year", "Ausgabejahr", "year", card=True),
        f("denomination", "Nennwert", card=True),
        condition(["Postfrisch", "Ungebraucht mit Falz", "Gestempelt", "Auf Brief", "Beschädigt"]),
        f("catalog_no", "Michel- / Zumstein-Nr.", card=True),
        f("topic", "Motiv", "tags", filter=True),
        f("perforation", "Zähnung"),
        f("series", "Serie / Satz"),
        location("Album / Seite"), *purchase(), value(), notes(),
    ]),
    template("models", COLLECT, "Modellautos & Modelle", "car", "#c0392b", ("Modell", "Modelle"), "Modell", [
        f("maker", "Hersteller", card=True, filter=True),
        f("brand", "Vorbild-Marke", card=True, filter=True),
        f("scale", "Massstab", "select", ["1:12", "1:18", "1:24", "1:43", "1:64", "1:87 (H0)", "1:160 (N)", "Anderer"],
          card=True, filter=True),
        f("color", "Farbe"),
        f("year", "Baujahr Vorbild", "year"),
        f("article_no", "Artikelnummer"),
        f("limited", "Limitierung"),
        f("box", "Originalverpackung", "bool", filter=True),
        condition(), location(), *purchase(), value(), notes(),
    ]),
    template("watches", COLLECT, "Uhren & Schmuck", "watch", "#607d8b", ("Stück", "Stück"), "Bezeichnung", [
        f("kind", "Art", "select", ["Armbanduhr", "Taschenuhr", "Ring", "Kette", "Armband", "Ohrringe", "Anderes"],
          card=True, filter=True),
        f("brand", "Marke", card=True, filter=True),
        f("reference", "Referenz"),
        f("serial", "Seriennummer"),
        f("material", "Material", "tags", card=True, filter=True),
        f("movement", "Uhrwerk", "select", ["Automatik", "Handaufzug", "Quarz", "Solar", "Smart"], filter=True),
        f("size", "Grösse"),
        f("year", "Baujahr", "year"),
        f("last_service", "Letzter Service", "date"),
        f("next_service", "Nächster Service", "expiry", card=True),
        f("papers", "Box und Papiere", "bool"),
        condition(), location(), *purchase(), value(),
        f("insured", "Versichert", "bool", filter=True), notes(),
    ], warn_days=60),
    # ── Haushalt & Alltag ────────────────────────────────────────────────────
    template("medicine", HOME, "Hausapotheke", "pill", "#e05263", ("Packung", "Packungen"), "Medikament", [
        f("kind", "Anwendung", "select", ["Schmerzen & Fieber", "Erkältung", "Magen & Darm", "Allergie",
                                          "Haut & Wunden", "Augen & Ohren", "Verband", "Rezeptpflichtig", "Anderes"],
          card=True, filter=True),
        f("best_before", "Verfall", "expiry", card=True),
        f("ingredient", "Wirkstoff", card=True),
        f("strength", "Stärke"),
        f("form", "Form", "select", ["Tabletten", "Sirup", "Salbe", "Tropfen", "Spray", "Zäpfchen", "Anderes"],
          card=True, filter=True),
        f("person", "Für wen", card=True, filter=True),
        f("dosage", "Dosierung laut Packung / Arzt", "textarea"),
        f("opened_on", "Geöffnet am", "date"),
        f("min_stock", "Mindestbestand", "minstock"),
        location(), notes(),
    ], warn_days=60),
    template("devices", HOME, "Geräte & Garantien", "plug", "#3f7fbf", ("Gerät", "Geräte"), "Gerät", [
        f("kind", "Art", "select", ["Haushalt", "Küche", "Unterhaltung", "Computer", "Smart Home", "Garten",
                                    "Anderes"], card=True, filter=True),
        f("brand", "Marke", card=True, filter=True),
        f("model", "Modell", card=True),
        f("serial", "Seriennummer"),
        f("warranty_until", "Garantie bis", "expiry", card=True),
        *purchase(),
        f("receipt", "Beleg vorhanden", "bool", filter=True),
        location("Standort"),
        f("manual", "Link zur Anleitung", "url"),
        f("last_service", "Letzte Wartung", "date"),
        f("ip", "IP / Netzwerkname"),
        notes(),
    ], warn_days=60),
    template("tools", HOME, "Werkzeug", "wrench", "#64748b", ("Stück", "Stück"), "Werkzeug", [
        f("kind", "Art", "select", ["Handwerkzeug", "Elektrowerkzeug", "Messwerkzeug", "Gartenwerkzeug",
                                    "Zubehör", "Verbrauchsmaterial"], card=True, filter=True),
        f("brand", "Marke", card=True, filter=True),
        f("model", "Modell", card=True),
        f("size", "Grösse / Mass"),
        f("battery", "Akkusystem", filter=True),
        condition(), location(), lent(),
        f("min_stock", "Mindestbestand", "minstock"),
        f("warranty_until", "Garantie bis", "expiry"),
        *purchase(), notes(),
    ]),
    template("filament", HOME, "3D-Druck-Filament", "printer", "#00a3a3", ("Rolle", "Rollen"), "Bezeichnung", [
        f("material", "Material", "select", ["PLA", "PLA+", "PETG", "ABS", "ASA", "TPU", "Nylon", "Resin",
                                             "Anderes"], card=True, filter=True),
        f("color", "Farbe", card=True, filter=True),
        f("brand", "Hersteller", card=True, filter=True),
        f("diameter", "Durchmesser", "select", ["1.75", "2.85"], unit="mm"),
        f("remaining", "Restgewicht", "number", unit="g", card=True),
        f("nozzle_temp", "Düsentemperatur", "number", unit="°C"),
        f("bed_temp", "Betttemperatur", "number", unit="°C"),
        f("opened_on", "Geöffnet am", "date"),
        f("dried_on", "Zuletzt getrocknet", "date"),
        f("min_stock", "Mindestbestand", "minstock"),
        f("link", "Shop-Link", "url"),
        rating(), location(), f("price", "Preis", "price"), notes(),
    ]),
    template("plants", HOME, "Pflanzen", "sprout", "#4c9f50", ("Pflanze", "Pflanzen"), "Name", [
        f("species", "Botanischer Name", card=True),
        location("Standort"),
        f("light", "Licht", "select", ["Sonnig", "Hell, indirekt", "Halbschatten", "Schatten"],
          card=True, filter=True),
        f("watering", "Giessen", "select", ["Mehrmals pro Woche", "Wöchentlich", "Alle 2 Wochen", "Monatlich"],
          card=True, filter=True),
        f("fertilized_on", "Zuletzt gedüngt", "date"),
        f("repotted_on", "Zuletzt umgetopft", "date"),
        f("repot_due", "Umtopfen fällig", "expiry", card=True),
        f("pot_size", "Topfgrösse", "number", unit="cm"),
        f("toxic", "Giftig für Haustiere", "bool", card=True, filter=True),
        f("purchased_on", "Gekauft am", "date"),
        notes(),
    ]),
    template("clothes", HOME, "Kleider & Schuhe", "shirt", "#8e6bbf", ("Stück", "Stück"), "Bezeichnung", [
        f("kind", "Art", "select", ["Oberteil", "Hose", "Kleid & Jupe", "Jacke", "Schuhe", "Sport", "Accessoire",
                                    "Anderes"], card=True, filter=True),
        f("person", "Gehört", card=True, filter=True),
        f("brand", "Marke", card=True, filter=True),
        f("size", "Grösse", card=True, filter=True),
        f("color", "Farbe", "tags", card=True, filter=True),
        f("season", "Saison", "select", ["Ganzjährig", "Sommer", "Winter", "Übergang"], filter=True),
        f("material", "Material"),
        f("care", "Pflegehinweise", "textarea"),
        condition(), location(), *purchase(), notes(),
    ]),
    template("perfume", HOME, "Parfum & Kosmetik", "spray-can", "#d06ba0", ("Stück", "Stück"), "Name", [
        f("kind", "Art", "select", ["Parfum", "Hautpflege", "Make-up", "Haarpflege", "Sonnenschutz", "Anderes"],
          card=True, filter=True),
        f("brand", "Marke", card=True, filter=True),
        f("scent", "Duftnoten", "tags", card=True, filter=True),
        f("volume", "Inhalt", "number", unit="ml", card=True),
        f("fill_level", "Füllstand", "select", ["Ungeöffnet", "Fast voll", "Halb voll", "Fast leer"], filter=True),
        f("opened_on", "Geöffnet am", "date"),
        f("best_before", "Verbrauchen bis", "expiry", card=True),
        rating(), f("price", "Preis", "price"), notes(),
    ]),
    template("vouchers", HOME, "Gutscheine & Tickets", "ticket", "#e67e22", ("Stück", "Stück"), "Bezeichnung", [
        f("shop", "Anbieter", card=True, filter=True),
        f("amount", "Restwert", "price", card=True),
        f("valid_until", "Gültig bis", "expiry", card=True),
        f("code", "Code / Nummer"),
        f("from", "Geschenkt von"),
        f("medium", "Form", "select", ["Papier", "Karte", "Digital"], filter=True),
        location("Aufbewahrt in"),
        f("link", "Link", "url"),
        notes(),
    ], warn_days=60),
    template("storage", HOME, "Keller & Estrich", "archive", "#6d7bd8", ("Kiste", "Kisten"), "Bezeichnung", [
        f("content", "Inhalt", "tags", card=True, filter=True),
        f("box_no", "Kistennummer", card=True),
        location("Raum / Regal"),
        f("owner", "Gehört", card=True, filter=True),
        f("season", "Gebraucht im", "select", ["Frühling", "Sommer", "Herbst", "Winter", "Weihnachten", "Selten"],
          card=True, filter=True),
        f("decision", "Entscheid", "select", ["Behalten", "Verkaufen", "Verschenken", "Entsorgen", "Offen"],
          card=True, filter=True),
        f("stored_on", "Eingelagert am", "date"),
        notes(),
    ], description="Damit du weisst, was in welcher Kiste steckt."),
]


# ── Values ───────────────────────────────────────────────────────────────────

ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
TRUE_WORDS = {"ja", "true", "1", "yes"}
FALSE_WORDS = {"nein", "false", "0", "no"}
MAX_TEXT = 10_000


def _plain(value):
    """Any stored value as text, so a field can change its type."""
    if value is True:
        return "Ja"
    if value is False:
        return "Nein"
    if isinstance(value, list):
        return ", ".join(str(v).strip() for v in value)
    if isinstance(value, (str, int, float)):
        return str(value).strip()
    raise ValueError("unsupported value")


def _number(text):
    text = re.sub(r"['’\s]", "", text)
    if "," in text:
        if "." in text:
            raise ValueError("ambiguous number")
        text = text.replace(",", ".")
    if not re.fullmatch(r"[+-]?(\d+(\.\d*)?|\.\d+)", text) or len(text) > 30:
        raise ValueError("not a number")
    number = float(text)
    return int(number) if number.is_integer() else number


def coerce(type_, value):
    """Normalize a value for a field type.

    Returns None for "empty" and raises ValueError when it does not fit.
    """
    if value is None or value == "" or value == []:
        return None
    if type_ == "tags":
        parts = value if isinstance(value, list) else _plain(value).split(",")
        tags = list(dict.fromkeys(p for p in (_plain(x) for x in parts) if p))
        return tags[:100] or None
    text = _plain(value)
    if not text:
        return None
    if type_ in ("text", "textarea", "select"):
        if len(text) > MAX_TEXT:
            raise ValueError("text too long")
        return text
    if type_ == "bool":
        if text.lower() in TRUE_WORDS:
            return True
        if text.lower() in FALSE_WORDS:
            return None
        raise ValueError("not a yes/no value")
    if type_ in ("number", "price"):
        return _number(text)
    if type_ in ("rating", "minstock", "year", "expiry_year"):
        if type_ in ("year", "expiry_year") and ISO_DATE.fullmatch(text):
            text = text[:4]
        number = _number(text)
        low, high = {"rating": (0, 5), "minstock": (0, 1_000_000)}.get(type_, (1, 9999))
        if not isinstance(number, int) or not low <= number <= high:
            raise ValueError("out of range")
        return number or None
    if type_ in ("date", "expiry"):
        return date.fromisoformat(text).isoformat()
    if type_ == "url":
        url = text if "://" in text else f"https://{text}"
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc or len(url) > 2000:
            raise ValueError("not a web link")
        return url
    raise ValueError("unknown field type")


def item_status(fields, data, quantity, warn_days, today=None):
    """Warnings of an item: a subset of expired / soon / low."""
    today = today or date.today()
    flags = set()
    for field in fields:
        value = data.get(field["key"])
        if field["hidden"] or value is None:
            continue
        if field["type"] == "minstock" and quantity < value:
            flags.add("low")
        if quantity <= 0:
            continue
        if field["type"] == "expiry":
            days = (date.fromisoformat(value) - today).days
            if days < 0:
                flags.add("expired")
            elif days <= warn_days:
                flags.add("soon")
        elif field["type"] == "expiry_year":
            if value < today.year:
                flags.add("expired")
            elif value == today.year:
                flags.add("soon")
    if "expired" in flags:
        flags.discard("soon")
    return [s for s in ("expired", "soon", "low") if s in flags]
