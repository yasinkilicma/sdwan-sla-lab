# SD-WAN im Docker-Lab: SLA-basiertes WAN-Failover mit Python und tc netem

> Ein Lernprojekt, das das Kernprinzip von SD-WAN in Docker nachbaut: zwei
> simulierte WAN-Links, ein Python-Controller, der Latenz und Paketverlust
> misst und bei einer Schwellwertverletzung automatisch umschaltet.
> Gemessene Failover-Zeit: 6-9 Sekunden.

---

## Das Problem, das SD-WAN löst

Eine Zweigstelle hat zwei Internetanschlüsse: einen schnellen
Glasfaser-Link (WAN-1) und einen langsameren LTE-Backup (WAN-2).
Im Normalbetrieb läuft alles über WAN-1. Fällt WAN-1 aus — Kabelschaden,
Provider-Störung — bricht ohne Gegenmaßnahme die Verbindung ab, bis
jemand manuell auf den Backup-Anschluss umschaltet.

SD-WAN löst das, indem ein Controller die Link-Qualität kontinuierlich
misst und bei einer Schwellwertverletzung automatisch umschaltet, ohne
manuellen Eingriff. Dieses Lab baut genau diesen Mechanismus nach.

---

## Architektur

```
Site-A (Branch / Zweigstelle)                    Site-B (Hub / Zentrale)
      │                                                   │
      ├── WAN-1 (10.81.0.0/24)  ─────────────────────────┤
      └── WAN-2 (10.82.0.0/24)  ─────────────────────────┘
```

Zwei Alpine-Linux-Container in Docker:

- **`site-a`** — der Controller. Misst beide Links und entscheidet, welcher
  Pfad aktiv ist.
- **`site-b`** — der Responder. Antwortet nur auf Pings, sonst nichts.

Beide sind über **zwei getrennte Docker-Netzwerke** verbunden, `wan1-net`
und `wan2-net`. Diese zwei Netzwerke simulieren zwei unabhängige
Internetanschlüsse.

Die Service-IP `10.100.0.1` ist an `site-b`s Loopback-Interface gebunden
und steht stellvertretend für einen Anwendungs-Endpunkt hinter der
Zentrale, z. B. eine interne Datenbank.

---

## Aufbau in sieben Schritten

Das Lab entstand inkrementell, jeder Schritt mit einem eigenen Commit und
einer eigenen Verifikation.

### Schritt 1 — Entscheidungslogik, isoliert und unit-getestet

Zuerst nur die Entscheidungslogik, ohne Ping und ohne Route-Änderung:
eine einzige Python-Datei, `sla_policy.py`.

```python
LATENCY_THRESHOLD_MS = 80.0    # Schwellwert für Latenz
LOSS_THRESHOLD_PCT = 5.0       # Schwellwert für Paketverlust
HYSTERESIS_GOOD_COUNT = 3      # gute Messungen in Folge vor dem Rückwechsel
```

Drei Bausteine:

- **`LinkMetrics`** — Datenklasse mit `latency_ms` und `loss_pct`.
- **`link_ok()`** — prüft, ob eine Messung die Schwellwerte einhält.
- **`decide()`** — bestimmt den aktiven Pfad anhand der aktuellen Messung
  und des bisherigen Zustands.

Diese Trennung von Logik und I/O hat einen konkreten Vorteil: reine
Funktionen lassen sich mit pytest in Millisekunden testen, ohne Docker
oder Root-Rechte. 13 Tests decken die Fälle ab:

- Beide Links gesund → bleib auf WAN-1
- WAN-1 kaputt, WAN-2 gut → wechsle zu WAN-2
- Beide kaputt → bleib auf WAN-1 (keinen funktionierenden Pfad gegen
  einen anderen kaputten tauschen)
- Auf WAN-2, WAN-1 wird wieder gut → erst nach drei guten Messungen in
  Folge zurückwechseln (Hysterese)

Ohne die Hysterese-Regel würde der Controller bei einem flackernden
WAN-1-Link ständig zwischen beiden Pfaden hin- und herspringen — jeder
Wechsel reißt bestehende TCP-Verbindungen ab.

```
13 passed in 0.03s
```

13 Tests, grün, in unter einer Sekunde.

### Schritt 2 — Docker-Compose-Skelett

Zwei Docker-Netzwerke als WAN-Simulation:

```yaml
networks:
  wan1-net:
    ipam:
      config:
        - subnet: 10.81.0.0/24
  wan2-net:
    ipam:
      config:
        - subnet: 10.82.0.0/24
```

Und zwei Container, die jeweils in beiden Netzwerken hängen:

- `site-a` bekommt `10.81.0.10` (WAN-1) und `10.82.0.10` (WAN-2)
- `site-b` bekommt `10.81.0.20` (WAN-1) und `10.82.0.20` (WAN-2)

Ein einzelnes generisches Dockerfile für beide — die Rolle
(`controller` vs. `responder`) wird über eine Env-Variable gesteuert.
Das ist ein Muster, das ich aus dem Vorgängerprojekt `ipsec-vpn-ikev2`
übernommen habe: ein Image, zwei Rollen, kein Duplikat-Code.

Nach `docker compose up -d` prüfen wir:

```
$ docker exec sdwan-sla-lab-site-a-1 ping -c 3 10.81.0.20
3 packets transmitted, 3 received, 0% packet loss

$ docker exec sdwan-sla-lab-site-a-1 ping -c 3 10.82.0.20
3 packets transmitted, 3 received, 0% packet loss

$ docker exec sdwan-sla-lab-site-b-1 ip addr show lo
    inet 10.100.0.1/32 scope global lo
```

Beide Netzwerkpfade sind erreichbar. Das Ziel `10.100.0.1` existiert auf
der anderen Seite.

### Schritt 3 — Die erste Route

`site-a` bekommt eine initiale Route über WAN-1, ein einzeiliger
`ip route`-Befehl im Entrypoint-Script:

```sh
ip route replace "$SERVICE_IP" via "$WAN1_GW"
```

Verifikation:

```
$ docker exec sdwan-sla-lab-site-a-1 ip route show 10.100.0.1
10.100.0.1 via 10.81.0.20 dev eth0

$ docker exec sdwan-sla-lab-site-a-1 ping -c 3 10.100.0.1
3 packets transmitted, 3 received, 0% packet loss
```

Traffic fließt über WAN-1.

### Schritt 4 — Probing ohne Route-Switching

`site-a` bekommt die Entscheidungslogik aus Schritt 1, zunächst nur zum
Messen. `controller.py` macht pro Sekunde:

1. Ping `10.81.0.20` (über WAN-1) → `LinkMetrics`
2. Ping `10.82.0.20` (über WAN-2) → `LinkMetrics`
3. Print: `wan1=LinkMetrics(latency_ms=0.3, loss_pct=0.0) wan2=...`

Route-Switching kommt erst im nächsten Schritt — hier geht es nur darum,
zu verifizieren, dass das Messen selbst zuverlässig funktioniert.

```
wan1=LinkMetrics(latency_ms=0.924, loss_pct=0.0) wan2=LinkMetrics(latency_ms=0.908, loss_pct=0.0)
wan1=LinkMetrics(latency_ms=0.288, loss_pct=0.0) wan2=LinkMetrics(latency_ms=0.251, loss_pct=0.0)
wan1=LinkMetrics(latency_ms=0.329, loss_pct=0.0) wan2=LinkMetrics(latency_ms=1.044, loss_pct=0.0)
```

Eine Zeile pro Sekunde, beide Links gesund.

### Schritt 5 — Route-Switching

Jetzt wird `decide()` mit `ip route replace` verbunden. Der Controller
hält seinen aktuellen Pfad in einem `ControllerState`-Objekt. Weicht
`decide()` vom aktuellen Pfad ab:

```python
if new_path != state.active_path:
    log(f"SLA violation detected -> switching {state.active_path} -> {new_path} ...")
    apply_route(new_path)         # ip route replace 10.100.0.1 via <anderer Gateway>
    state.active_path = new_path
```

Jede Aktion wird mit UTC-Zeitstempel geloggt — die Grundlage für die
Failover-Zeit-Messung in Schritt 6.

Im Steady-State (beide Links gesund) sieht das Log so aus:

```
[2026-07-13T13:48:39+00:00] controller started, active_path=wan1
[2026-07-13T13:48:43+00:00] active_path=wan1 wan1=LinkMetrics(latency_ms=0.763, loss_pct=0.0) wan2=...
[2026-07-13T13:48:48+00:00] active_path=wan1 wan1=LinkMetrics(latency_ms=0.306, loss_pct=0.0) wan2=...
```

Keine `SLA violation`-Zeile — erwartet, da beide Links innerhalb der
Schwellwerte liegen.

### Schritt 6 — Live-Failover mit tc netem

`scripts/degrade.sh` injiziert künstliche Latenz und Paketverlust auf
WAN-1, um zu verifizieren, dass der Controller tatsächlich umschaltet:

```bash
# WAN-1 künstlich verschlechtern: 150ms Verzögerung + 20% Paketverlust
docker exec sdwan-sla-lab-site-a-1 tc qdisc replace dev eth0 root netem delay 150ms loss 20%
```

`tc netem` ist ein Linux-Kernel-Tool, das Netzwerk-Traffic gezielt
verschlechtert — Latenz, Paketverlust, Bandbreiten-Limit — ohne echte
Hardware oder eine reale Störung zu benötigen.

Der Demo-Ablauf:

```
T0 = 14:11:46Z   ← degrade.sh on  (Baustelle auf WAN-1)
                   Controller pingt WAN-1, sieht 152ms + 33% loss
                   → "SLA violation detected -> switching wan1 -> wan2"
14:11:52Z        ← switch passiert (6 Sekunden nach T0)
14:12:14Z        ← degrade.sh off (Baustelle weg)
                   Controller pingt WAN-1, sieht 0.4ms + 0% loss
                   → wartet 3 gute Messungen (Hysterese)
14:12:19Z        ← "switching wan2 -> wan1" (Rückschaltung)
```

**Gemessene Failover-Zeit: 6-9 Sekunden**, je nach Lauf. Das ist keine
geschätzte Zahl, kein Platzhalter — das ist der echte Abstand zwischen
dem `degrade.sh on`-Zeitpunkt und dem `switching wan1 -> wan2`-Zeitstempel
im Log, über mehrere Durchläufe hinweg gemessen. Die Spanne kommt vom
Ping-Timeout-Zyklus: pro Runde werden bis zu 3 Pings mit je 1s Timeout
pro Link geschickt, das schwankt je nachdem wie schnell die ersten
Antworten (nicht) kommen.

### Schritt 7 — Dokumentation

Zum Schluss: Schnellstart, Live-Demo-Anleitung, Verbindungstest und die
gemessene Failover-Zeit im README.

---

## Der Entscheidungsbaum

Die komplette Logik von `decide()`, in Worten:

```
Wenn wir gerade auf WAN-1 sind:
    Ist WAN-1 ok?
        Ja  → bleib auf WAN-1
        Nein → Ist WAN-2 ok?
                Ja  → wechsle zu WAN-2
                Nein → bleib auf WAN-1 (kein funktionierender Pfad
                       gegen einen anderen kaputten tauschen)

Wenn wir gerade auf WAN-2 sind:
    Ist WAN-1 ok?
        Ja  → Zähler +1. Ist der Zähler jetzt ≥ 3?
                Ja  → wechsle zurück zu WAN-1, Zähler zurücksetzen
                Nein → bleib auf WAN-2 (noch nicht genug Beweise)
        Nein → Zähler zurücksetzen, bleib auf WAN-2
```

Schwellwerte und ein Zähler reichen für den Kern der SLA-basierten
Pfadselektion — kommerzielle SD-WAN-Appliances bauen im Kern auf
demselben Prinzip auf, meist erweitert um mehr Metriken und mehr als
zwei Pfade.

---

## Was ich dabei gelernt habe

### 1. TDD lohnt sich auch bei kleinen Projekten

Die 13 Unit-Tests in Schritt 1 haben **zwei Denkfehler** im
Entscheidungsbaum aufgedeckt, bevor ich auch nur eine Zeile
Controller-Code geschrieben habe. Der Test "bleib auf WAN-1, wenn beide
kaputt sind" war der wichtigste — ohne den hätte ich wahrscheinlich
einfach "wenn WAN-1 kaputt → WAN-2" geschrieben, was dann beide kaputt
wäre und Traffic in den Nichts geschickt hätte.

### 2. Hysterese ist nicht optional

Ohne die "3 gute Messungen"-Regel würde der Controller beim kleinsten
Flackern hin- und herspringen. In echt würde das bedeuten, dass
TCP-Verbindungen ständig abbrechen und neu aufgebaut werden müssen —
schlimmer als der ursprüngliche Fehler. Hysterese ist
**Schwingungsdämpfung** für Netzwerk-Entscheidungen.

### 3. `tc netem` statt echter Störung

Kein kaputter Internetanschluss nötig, um Failover zu testen. Ein Befehl
simuliert jede WAN-Pathologie — Latenz, Jitter, Paketverlust,
Bandbreiten-Limit — reproduzierbar und ohne Seiteneffekte auf andere
Verbindungen.

### 4. Ein generisches Image spart viel Ärger

Statt zwei Dockerfiles für `site-a` und `site-b` gibt es eins, und die
Rolle wird über `ROLE=controller|responder` gesteuert. Das hat den
großen Vorteil, dass man die Container-Rollen ändern kann, ohne das
Image neu bauen zu müssen — nur Env-Var anpassen, neu starten, fertig.

### 5. Unit-Tests mit erfundenen Beispielen reichen nicht

Nachdem alles lief, ist mir im Live-Log ein unmöglicher Wert
aufgefallen: `loss_pct=6667.0` — ein Verlust weit über 100%. Der Grund:
Alpines `ping` gibt bei nicht-runden Verlustquoten Nachkommastellen aus
(`66.6667% packet loss`), aber meine Parsing-Regex `(\d+)% packet loss`
erwartete nur ganze Zahlen und griff sich versehentlich die Ziffern
hinter dem Komma heraus. Die Entscheidungslogik hat trotzdem richtig
geschaltet, weil der Schwellwert längst überschritten war — aber die
protokollierte Metrik war Unsinn. Meine ursprünglichen Tests hatten nur
sauber erfundene Werte wie `0%` und `100%` genutzt, nie das reale
Alpine-Format. Die Lehre: Unit-Tests mit handgeschriebenen Beispielen
sind nur so gut wie ihre Annahmen über echte Eingabedaten — deshalb der
Sprung von 12 auf 13 Tests, inklusive eines Regressionstests, der genau
dieses Format abdeckt.

---

## Die Dateien auf einen Blick

```
sdwan-sla-lab/
├── docker-compose.yml      # Zwei Container, zwei Netzwerke, static IPs
├── Dockerfile               # Alpine + python3 + iproute2 + iputils
├── sla_policy.py             # pure Entscheidungslogik, unit-getestet
├── controller.py              # ping + decide + ip route + Logging
├── scripts/
│   ├── entrypoint.sh          # Rollen-Dispatch + initiale WAN-1-Route
│   └── degrade.sh             # tc netem an/aus für die Live-Demo
├── tests/
│   └── test_sla_policy.py     # 13 pytest-Tests, laufen ohne Docker
├── requirements-dev.txt       # pytest
└── README.md
```

---

## Selbst ausprobieren

```bash
git clone https://github.com/yasinkilicma/sdwan-sla-lab
cd sdwan-sla-lab

# Unit-Tests — kein Docker nötig
python3 -m venv venv && ./venv/bin/pip install -r requirements-dev.txt
./venv/bin/pytest tests/ -v

# Das ganze Lab hochfahren
docker compose build
docker compose up -d

# Controller-Log live ansehen
docker logs -f sdwan-sla-lab-site-a-1

# In einem anderen Terminal: Baustelle auf WAN-1 legen
./scripts/degrade.sh on
# → Log zeigt "switching wan1 -> wan2" innerhalb ~6-9 Sekunden

# Baustelle wegnehmen
./scripts/degrade.sh off
# → Nach 3 guten Messungen: "switching wan2 -> wan1"
```

---

## Nächste Schritte

Dieses Lab deckt bewusst nur einen Aspekt von SD-WAN ab, die
SLA-basierte Pfadselektion. Was noch fehlt, und anhand der
Vorgängerprojekte `ipsec-vpn-lab` und `ipsec-vpn-ikev2` direkt
weitergeht:

- **ADVPN (Auto-Discovery VPN):** Mehr als zwei Sites, die sich
  dynamisch finden und Tunnel aufbauen.
- **BGP over VTI:** Dynamisches Routing statt einer einzelnen
  statischen Host-Route.
- **IPSec-Verschlüsselung:** Aktuell läuft der Traffic im Klartext über
  die Docker-Netzwerke. In Kombination mit IPSec entspricht das der
  Architektur kommerzieller SD-WAN-Produkte.

---

Lernprojekt, keine Produktionssoftware. Quellcode:
[github.com/yasinkilicma/sdwan-sla-lab](https://github.com/yasinkilicma/sdwan-sla-lab)
