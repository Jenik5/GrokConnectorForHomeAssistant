# Grok Connector — deutsche Anleitung

Dieser Community-MCP-Connector stellt ausgewählte Home-Assistant-Entitäten zum Lesen und benannte Aktionsfolgen zur Ausführung bereit. Alle Entitätstypen können ausgewählt werden. Bedingungen definierst du selbst in HA-Aktionen, Skripten oder Automationen.

Die erste stabile Version `2026.10.4.1` basiert auf der getesteten Beta `0.1.0b7`. Die Betaversionen haben Tests, GitHub CI, HACS-Installation und die native HA-Konfiguration einschließlich Aktionseditor bestanden. OAuth und das Lesen von Zuständen über Nabu Casa funktionieren mit Grok im Chrome-Browser; der Benutzer hat auch das Ein- und Ausschalten eines Lichts bestätigt. Der Tesla-Client und weitere Aktionen benötigen eigene Praxistests. Für stabile Versionen muss die Beta-Option in HACS nicht aktiviert sein. [Vollständige Dokumentation und Status](../README.md).

## Einrichtung über HACS

Voraussetzungen: HA 2026.9.4+, HACS und öffentlicher HTTPS-Zugriff über Nabu Casa oder eine eigene Domain mit gültigem TLS-Zertifikat. Füge in HACS `https://github.com/Jenik5/GrokConnectorForHomeAssistant` als benutzerdefiniertes Repository vom Typ **Integration** hinzu. Lade die Version herunter, starte HA neu und füge **Grok Connector** unter **Einstellungen → Geräte & Dienste** hinzu.

Gib die öffentliche HTTPS-Adresse ohne Pfad ein, z. B. `https://deine-instanz.ui.nabu.casa` oder `https://ha.example.org:8125`, und wähle die Sprache der MCP-Werkzeuge. Eigene Domains werden ab Version `2026.10.5.1` unterstützt; die ältere Veröffentlichung `2026.10.4.1` bleibt auf Nabu Casa beschränkt. Die Adresse muss für Grok erreichbar sein und ein gültiges Zertifikat haben. Der Port gehört zur Berechtigung; eine geänderte Adresse erfordert neue Kopplung. [Eigene Adresse und Reverse Proxy](../README.md#using-your-own-public-address).

Wähle die lesbaren Entitäten. Unter **Konfigurieren → Aktionen** kannst du einen Namen, eine Beschreibung für Grok und eine Aktionsfolge mit dem HA-Editor anlegen. Leseberechtigung allein erlaubt keine Steuerung.

## Aktionen

- Licht einschalten: `light.turn_on` mit einem festen Ziel. Die Aktion wird auch bei bereits eingeschaltetem Licht ausgeführt.
- Automation starten: `automation.trigger`; mit `skip_condition: false` werden ihre Bedingungen geprüft.
- Skript starten: `script.turn_on`. Das vorhandene Skript bestimmt seinen eigenen Ablauf.
- Weitere Folgen und Bedingungen: im normalen HA-Aktionseditor konfigurieren.

Grok darf nur die vorbereiteten Werkzeuge ohne zusätzliche Ziele oder Parameter aufrufen. Die lesbare Entitätenliste begrenzt die Datenweitergabe, nicht die Reichweite einer von dir konfigurierten Aktionsfolge. Optional kann **Konfigurieren → Generische Entitätswerkzeuge** weiteres Lesen und Steuern per `entity_id` freigeben. Die Option ist standardmäßig aus; das Einschalten widerruft den Zugriff, sofern der Zugriff nicht ausdrücklich behalten wird. Einzelheiten stehen in der [englischen Anleitung](../README.md#optional-generic-entity-tools).

Ab Version `2026.10.5.2` erhalten Aktionswerkzeuge lesbare Namen: `Garagentor öffnen` wird beispielsweise zu `garagentor_offnen`. Gleiche und reservierte Namen werden durch einen eindeutigen Zusatz unterschieden. Alte Kennungen bleiben gültig; das Update allein erfordert keine neue Kopplung. Ein Client kann alte Namen anzeigen, bis seine Werkzeugliste aktualisiert wird. Das Umbenennen einer Aktion erfordert standardmäßig eine neue Kopplung, sofern die Option zum Behalten des Zugriffs nicht aktiviert ist.

## Grok verbinden

**Konfigurieren → Kopplungscode** zeigt die genaue MCP-Adresse und einen einmaligen Code, gültig für zehn Minuten. Die Adresse lautet `https://deine-instanz.ui.nabu.casa/api/grok_connector/mcp`. Erstelle in Grok einen benutzerdefinierten MCP-Connector und gib den Code in dessen Autorisierungsfenster ein.

Ein zusätzlicher HA-Benutzer oder langfristiger HA-Token ist nicht erforderlich. Dieser Connector erstellt eigene Zugangsdaten. Standardmäßig widerrufen Änderungen an Entitäten oder Aktionen den vorhandenen Zugriff und erfordern eine neue Kopplung. **Konfigurieren → Zugriff nach Änderungen behalten** erhält bestehende Kopplungen auch für neu hinzugefügte Entitäten und Aktionen; entfernte Einträge sind nicht mehr verfügbar. Der Client öffnet eine neue MCP-Sitzung ohne erneute Kopplung. Eine reine Sprachänderung erhält den Zugriff. **Grok-Zugriff widerrufen** entzieht Tokens und ausstehende Autorisierung.

Prüfe zuerst einen Zustand und vergleiche ihn mit HA. Teste danach bewusst eine einfache Aktion. Das Ende der Aktionsfolge bestätigt keine physische Wirkung. Unterstützung im Tesla-Client hängt von dessen Grok-Funktionen ab. Eine vorhandene MCP-Integration kann parallel installiert bleiben.

EN/CS/DE/PL/SK sind enthalten. Weitere Sprachen lassen sich mit je einer Datei in `translations` und `locales` ergänzen; die Sprachliste erkennt sie automatisch. [Übersetzungen und Entwicklung](../CONTRIBUTING.md).
