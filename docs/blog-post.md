# SD-WAN im Docker-Lab: Wenn das Internet kaputtgeht, nimmt der Traffic einfach die andere Straße

> Ein Lernprojekt, das das Kernprinzip von SD-WAN in 7 Schritten nachbaut —
> mit Docker, Python und einem Schuss `tc netem`. Am Ende misst man eine
> echte Failover-Zeit von 6-9 Sekunden. Erklärt für Menschen, die noch nie was
> von SD-WAN gehört haben.

---

## Die Idee: Stell dir vor, du fährst zur Arbeit

Du hast zwei Wege, um ins Büro zu kommen:

- **Straße A** — die große Autobahn. Meistens schnell, aber manchmal ist da
  ein Stau, eine Baustelle oder ein Unfall.
- **Straße B** — die kleine Landstraße. Etwas langsamer, aber sie ist fast
  nie blockiert.

Jetzt stell dir vor, du hättest einen **kleinen Freund, der auf deinem
Beifahrersitz sitzt** und ständig auf sein Handy schaut. Er checkt jede
Sekunde:

> *"Hey, auf Straße A fließt der Verkehr noch? Ja? Super, bleib auf A.*
> *Oh wait — Google Maps sagt, da ist jetzt ein Stau mit 150 ms Latenz und
> 20 % Packet Loss... nimm lieber Straße B!"*

Genau das macht **SD-WAN** — nur nicht mit Autos, sondern mit
Datenpaketen, die über zwei Internetverbindungen geschickt werden. Und der
"kleine Freund auf dem Beifahrersitz" ist ein kleines Python-Programm, das
wir in diesem Lab gebaut haben.

---

## Was ist das Problem, das SD-WAN löst?

Ein Unternehmen hat z.B. eine Zweigstelle in Ankara und die Zentrale in
Istanbul. Die Zweigstelle hat **zwei Internetanschlüsse**:

1. Einen schnellen Glasfaser-Anschluss (WAN-1)
2. Einen langsameren LTE-Backup-Anschluss (WAN-2)

Normalerweise läuft alles über WAN-1, weil's schneller ist. Aber was
passiert, wenn ein Bagger den Glasfaserkabel durchtrennt? Ohne SD-WAN:

- Die Verbindung bricht ab
- Mitarbeiter können nicht mehr arbeiten
- IT-Admin bekommt Panik-Anrufe
- Jemand muss manuell auf den Backup-Anschluss umschalten

**Mit SD-WAN:**

- Ein Programm merkt in Sekunden, dass WAN-1 kaputt ist
- Es schaltet automatisch auf WAN-2 um
- Niemand merkt etwas (außer einem kurzen Blinzeln der Verbindung)
- Der IT-Admin kann in Ruhe seinen Kaffee trinken

Das ist der ganze Zauber. Nicht mehr, nicht weniger.

---

## Was wir gebaut haben: Der Lagenaufbau

```
Site-A (Branch / Zweigstelle)                    Site-B (Hub / Zentrale)
      │                                                   │
      ├── WAN-1 (10.81.0.0/24, "die Autobahn")  ─────────┤
      └── WAN-2 (10.82.0.0/24, "die Landstraße") ─────────┘
```

Zwei kleine Alpine-Linux-Container in Docker:

- **`site-a`** = unsere Zweigstelle. Hier läuft der Controller, der
  entscheidet, welche Straße genommen wird.
- **`site-b`** = die Zentrale. Die antwortet einfach nur auf Pings und
  sagt "ich bin da!".

Beide sind über **zwei getrennte Docker-Netzwerke** verbunden — `wan1-net`
und `wan2-net`. Diese zwei Netzwerke spielen die Rolle der zwei
Internetanschlüsse. In echt wären das zwei verschiedene Provider; hier
simulieren wir sie mit zwei Docker-Bridges.

Die "Service-IP" `10.100.0.1` ist eine Adresse, die auf `site-b`'s
Loopback-Interface gebunden ist. Das ist das Ziel, das `site-a` erreichen
will — stell dir vor, das ist die IP-Adresse des Firmen-Wikis oder der
Datenbank, die die Zweigstelle braucht.

---

## Die 7 Schritte: Wie das Lab Stück für Stück entstand

Man baut so was nicht in einem Rutsch. Man geht es in 7 kleinen Schritten
an, und nach jedem Schritt überprüft man: *"Tut es, was es soll?"*

### Schritt 1 — Das Gehirn (ohne Hände)

Als Erstes bauen wir **nur die Entscheidungslogik** — also den
Beifahrer-Freund, der sagt "nimm Straße A" oder "nimm Straße B". Aber
ohne dass er sich etwas messen kann und ohne dass er das Lenkrad
anfasst.

Das ist eine einzige Python-Datei: `sla_policy.py`. Sie enthält:

```python
LATENCY_THRESHOLD_MS = 80.0    # "Stau" = mehr als 80 ms Verzögerung
LOSS_THRESHOLD_PCT = 5.0       # "Kaputt" = mehr als 5% Pakete verloren
HYSTERESIS_GOOD_COUNT = 3      # 3x gut hintereinander, bevor zurückgewechselt wird
```

Dazu drei Bausteine:

- **`LinkMetrics`** — ein kleines Datenkästchen, das zwei Zahlen hält:
  wie lange hat ein Ping gedauert (`latency_ms`) und wie viele Pings
  sind verloren gegangen (`loss_pct`).
- **`link_ok()`** — eine Funktion, die sagt: *"Ist diese Link-Messung
  gut genug?"* (Latenz ≤ 80ms UND Verlust ≤ 5%).
- **`decide()`** — die eigentliche Entscheidung: *"Auf welcher Straße
  sollen wir gerade fahren?"*

Warum bauen wir das zuerst und isoliert? Weil man Logik, die keine I/O
macht, **in Millisekunden mit Unit-Tests prüfen** kann. Kein Docker, kein
Root, kein Warten. Wir schreiben 13 Tests:

- Wenn beide Links gesund sind → bleib auf WAN-1 ✓
- Wenn WAN-1 kaputt ist und WAN-2 gut ist → wechsle zu WAN-2 ✓
- Wenn beide kaputt sind → bleib auf WAN-1 (besser auf der kaputten
  Hauptstraße als auf einer kaputten Landstraße, wo man auch noch
  verloren geht) ✓
- Wenn wir auf WAN-2 sind und WAN-1 wird wieder gut → warte **3 gute
  Messungen** hintereinander, bevor du zurückwechselst (Hysterese!) ✓

**Die Hysterese ist wichtig.** Stell dir vor, WAN-1 flackert — mal gut,
mal schlecht. Ohne Hysterese würde der Controller hin- und her-
springen wie ein Ping-Pong-Ball. Mit Hysterese sagt er: *"Ich wechsle
nur zurück, wenn WAN-1 mir **dreimal hintereinander** beweist, dass es
wirklich wieder gesund ist."*

```
13 passed in 0.03s
```

13 Tests, grün, in unter einer Sekunde. Das Gehirn funktioniert.

### Schritt 2 — Das Lagenaufbauen (Docker-Compose)

Jetzt bauen wir die "Straßen". Zwei Docker-Netzwerke:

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
3 packets transmitted, 3 received, 0% packet loss  ✓

$ docker exec sdwan-sla-lab-site-a-1 ping -c 3 10.82.0.20
3 packets transmitted, 3 received, 0% packet loss  ✓

$ docker exec sdwan-sla-lab-site-b-1 ip addr show lo
    inet 10.100.0.1/32 scope global lo  ✓
```

Beide Straßen sind befahrbar. Das Ziel `10.100.0.1` existiert auf der
anderen Seite. Soweit, so gut.

### Schritt 3 — Die erste Route

Jetzt sagen wir `site-a`: *"Fahr anfangs über WAN-1."* Das ist ein
einzeiliger `ip route`-Befehl im Entrypoint-Script:

```sh
ip route replace "$SERVICE_IP" via "$WAN1_GW"
```

Das bedeutet: *"Wenn du Daten an 10.100.0.1 schicken willst, gib sie dem
Gateway 10.81.0.20 — also schick sie über WAN-1."*

Wir prüfen:

```
$ docker exec sdwan-sla-lab-site-a-1 ip route show 10.100.0.1
10.100.0.1 via 10.81.0.20 dev eth0

$ docker exec sdwan-sla-lab-site-a-1 ping -c 3 10.100.0.1
3 packets transmitted, 3 received, 0% packet loss  ✓
```

Der Traffic fließt über WAN-1. Genau wie geplant.

### Schritt 4 — Der Controller fängt an zu messen

Jetzt bekommt `site-a` sein "Gehirin" aus Schritt 1 und verbindet es mit
echten Pings. `controller.py` macht pro Sekunde folgendes:

1. Ping `10.81.0.20` (über WAN-1) → `LinkMetrics`
2. Ping `10.82.0.20` (über WAN-2) → `LinkMetrics`
3. Print: `wan1=LinkMetrics(latency_ms=0.3, loss_pct=0.0) wan2=...`

Aber — und das ist wichtig — **er schaltet noch nicht um**. Er misst nur
und plaudert. Warum? Weil man erstmal sehen will, dass das Messen
funktioniert, bevor man das Lenkrad dreht. Schritt-für-Schritt.

```
wan1=LinkMetrics(latency_ms=0.924, loss_pct=0.0) wan2=LinkMetrics(latency_ms=0.908, loss_pct=0.0)
wan1=LinkMetrics(latency_ms=0.288, loss_pct=0.0) wan2=LinkMetrics(latency_ms=0.251, loss_pct=0.0)
wan1=LinkMetrics(latency_ms=0.329, loss_pct=0.0) wan2=LinkMetrics(latency_ms=1.044, loss_pct=0.0)
```

Sekündlich eine Zeile. Beide Links gesund. Schön.

### Schritt 5 — Jetzt darf geschaltet werden

Jetzt verbinden wir das Gehirn (`decide()`) mit dem Lenkrad
(`ip route replace`). Der Controller merkt sich seinen aktuellen Pfad in
einem `ControllerState`-Objekt. Wenn `decide()` etwas anderes zurückgibt
als den aktuellen Pfad, passiert Folgendes:

```python
if new_path != state.active_path:
    log(f"SLA violation detected -> switching {state.active_path} -> {new_path} ...")
    apply_route(new_path)         # ip route replace 10.100.0.1 via <anderer Gateway>
    state.active_path = new_path
```

Und jede Aktion wird **mit UTC-Zeitstempel geloggt** — das brauchen wir in
Schritt 6, um die Failover-Zeit zu messen.

Im Steady-State (beide Links gesund) sieht das Log so aus:

```
[2026-07-13T13:48:39+00:00] controller started, active_path=wan1
[2026-07-13T13:48:43+00:00] active_path=wan1 wan1=LinkMetrics(latency_ms=0.763, loss_pct=0.0) wan2=...
[2026-07-13T13:48:48+00:00] active_path=wan1 wan1=LinkMetrics(latency_ms=0.306, loss_pct=0.0) wan2=...
```

Keine `SLA violation`-Zeile. Genau richtig. Die Autobahn fließt.

### Schritt 6 — Bagger-Joker: Wir legen eine Baustelle auf WAN-1

Jetzt kommt der spaßige Teil. Wir wollen sehen, ob der Controller wirklich
umschaltet, wenn WAN-1 schlecht wird. Dafür gibt es `scripts/degrade.sh`:

```bash
# WAN-1 künstlich verschlechtern: 150ms Verzögerung + 20% Paketverlust
docker exec sdwan-sla-lab-site-a-1 tc qdisc replace dev eth0 root netem delay 150ms loss 20%
```

`tc netem` ist ein Linux-Tool, das Netzwerk-Traffic künstlich
verschl_chtert — mehr Latenz, mehr Paketverlust, weniger Bandbreite. Es
ist wie eine **künstliche Baustelle**, die man auf eine Straße legt,
ohne echten Bagger.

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

### Schritt 7 — README schreiben

Zum Schluss dokumentieren wir alles: Schnellstart, Live-Demo, Verbindung
testen, gemessene Failover-Zeit. Ein Lab ohne Doku ist nur eine
Spielerei; ein Lab mit Doku ist ein **Portfolio-Stück**, das man in einem
Bewerbungsgespräch zeigen kann.

---

## Der Entscheidungsbaum (für die Neugierigen)

Hier ist die komplette Logik von `decide()`, in Worten:

```
Wenn wir gerade auf WAN-1 sind:
    Ist WAN-1 ok?
        Ja  → bleib auf WAN-1
        Nein → Ist WAN-2 ok?
                Ja  → wechsle zu WAN-2
                Nein → bleib auf WAN-1 (besser eine kaputte Hauptstraße
                       als eine kaputte Landstraße, wo man sich auch
                       noch verläuft)

Wenn wir gerade auf WAN-2 sind:
    Ist WAN-1 ok?
        Ja  → Zähler +1. Ist der Zähler jetzt ≥ 3?
                Ja  → wechsle zurück zu WAN-1, Zähler zurücksetzen
                Nein → bleib auf WAN-2 (noch nicht genug Beweise)
        Nein → Zähler zurücksetzen, bleib auf WAN-2
```

Das ist alles. Keine Magie, keine KI, kein Machine-Learning. Nur
Schwellwerte, ein Zähler und gesunder Menschenverstand.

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
schlimmer als der ursprüngliche Fehler. Hysteres ist **Schwingungs-
dämpfung** für Netzwerk-Entscheidungen.

### 3. `tc netem` ist ein fantastisches Lernwerkzeug

Man braucht keine echten kaputten Internetanschlüsse. Man kann mit
einem Befehl jede beliebige WAN-Pathologie simulieren: Latenz, Jitter,
Paketverlust, Bandbreiten-Limit. Das macht es möglich, Failover-Logik
**reproduzierbar** zu testen — jede Demo sieht gleich aus.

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
├── sla_policy.py             # Das Gehirn — pure Entscheidungslogik
├── controller.py              # Gehirn + Hände: ping + decide + ip route
├── scripts/
│   ├── entrypoint.sh          # Rollen-Dispatch + initiale WAN-1-Route
│   └── degrade.sh             # tc netem an/aus — die künstliche Baustelle
├── tests/
│   └── test_sla_policy.py     # 13 pytest-Tests, laufen ohne Docker
├── requirements-dev.txt       # pytest
└── README.md
```

---

## Probier es selbst aus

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

## Wo geht's weiter?

Dieses Lab deckt bewusst nur **einen** Aspekt von SD-WAN ab: die
SLA-basierte Pfadselektion. Was noch fehlt:

- **ADVPN (Auto-Discovery VPN):** Mehr als zwei Sites, die sich
  dynamisch finden und Tunnel aufbauen.
- **BGP over VTI:** Richtiges dynamisches Routing statt einer einzelen
  statischen Host-Route.
- **IPSec-Verschlüsselung:** Aktuell läuft der Traffic im Klartext über
  die Docker-Netzwerke. In echt würde man das mit IPSec kombinieren —
  und dann hat man genau das, was kommerzielle SD-WAN-Produkte machen.

Aber das ist ein anderes Blog-Post. Hier war das Ziel: **das
Kernprinzip zeigen** — und das funktioniert jetzt, reproduzierbar,
mit einer messbaren 9-Sekunden-Failover-Zeit.

---

*Das ist ein Lernprojekt. Keine Produktion. Keine SLA-Garantie auf die
SLA-Logik. Aber es lehrt das, was unter der Haube der teuren
SD-WAN-Appliances passiert — und das ist mehr wert als eine
Datenblatt-PDF.*
