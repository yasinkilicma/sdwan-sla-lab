# SD-WAN SLA-Path-Selection Lab — Automatisches WAN-Failover in Docker

Ein SD-WAN-Lab, das das Kernprinzip von SD-WAN demonstriert: kontinuierliche
Messung der Link-Qualität (Latenz/Paketverlust) und automatisches Umschalten
des aktiven Pfads bei SLA-Verletzung. Folgeprojekt zu `ipsec-vpn-lab` und
`ipsec-vpn-ikev2` — deckt den dort in "Nächste Schritte" genannten Punkt
"SD-WAN / SLA-basiertes Routing" ab.

## Architektur

```
Site-A (Branch)                                    Site-B (Hub)
     │                                                   │
     ├── WAN-1 (docker network "wan1-net", sauber) ──────┤
     └── WAN-2 (docker network "wan2-net", Backup)  ──────┘

controller.py läuft auf Site-A:
  1. probe: alle 1s ICMP-Messung über WAN-1 UND WAN-2 (Latenz, Loss)
  2. decide: SLA-Schwellwert geprüft (z.B. Latenz > 80ms ODER Loss > 5%)
  3. act: bei Verletzung -> ip route/ip rule Wechsel auf WAN-2
          bei Erholung (mit Hysterese) -> zurück auf WAN-1
  4. dashboard: laufende Terminal-Ausgabe (aktiver Pfad, aktuelle Metriken)
```

Die WAN-Degradation wird künstlich per `tc netem` auf dem WAN-1-Docker-
Network injiziert, um Failover live zu demonstrieren (kein echtes
Internet nötig).

## Projektstruktur (geplant)

Ein generisches Image für beide Sites (wie in `ipsec-vpn-ikev2`), Rolle wird
über die `ROLE`-Env-Variable gesteuert (`controller` vs. `responder`) —
`site-b` braucht keine eigene Config-Datei, daher keine `site-a/`/`site-b/`-
Unterverzeichnisse:

```
sdwan-sla-lab/
├── docker-compose.yml        # site-a (ROLE=controller), site-b (ROLE=responder), zwei Netzwerke
├── Dockerfile                 # Alpine + iproute2, iputils, python3
├── sla_policy.py               # reine Entscheidungslogik (probe-Metriken -> aktiver Pfad), unit-getestet
├── controller.py                # probe (ping) + decide (sla_policy) + act (ip route) + Dashboard-Log
├── scripts/
│   ├── entrypoint.sh            # Routing-Setup + Rollen-Dispatch beim Containerstart
│   └── degrade.sh               # tc netem an/aus für Live-Demo
├── tests/
│   └── test_sla_policy.py       # pytest, läuft lokal ohne Docker
├── requirements-dev.txt
├── .gitignore
└── README.md
```

## Schnellstart

```bash
cd sdwan-sla-lab
python3 -m venv venv && ./venv/bin/pip install -r requirements-dev.txt
./venv/bin/pytest tests/ -v          # SLA-Policy-Unit-Tests, kein Docker nötig

docker compose build
docker compose up -d
```

## Live-Failover-Demo

```bash
docker logs -f sdwan-sla-lab-site-a-1   # in einem Terminal offen lassen

./scripts/degrade.sh on     # WAN-1 künstlich verschlechtern
# -> Log zeigt "SLA violation detected -> switching wan1 -> wan2"

./scripts/degrade.sh off    # WAN-1 wiederherstellen
# -> Log zeigt nach Hysterese-Fenster "switching wan2 -> wan1"
```

## Verbindung testen

```bash
docker exec sdwan-sla-lab-site-a-1 ip route show 10.100.0.1
docker exec sdwan-sla-lab-site-a-1 ping -c 4 10.100.0.1
```

## SLA-Parameter (Startwerte, in `controller.py` konfigurierbar)

| Parameter          | Wert     |
|---------------------|----------|
| Latenz-Schwelle      | 80 ms    |
| Paketverlust-Schwelle| 5 %      |
| Messintervall        | 1 s      |
| Hysterese            | 3 aufeinanderfolgende gute Messungen vor Rückwechsel |

## Erfolgskriterien

- `docker compose up` bringt beide Sites hoch, Traffic läuft initial über WAN-1
- `./scripts/degrade.sh on` injiziert Latenz/Loss auf WAN-1
- Controller erkennt SLA-Verletzung und schaltet nachweislich (Log-Zeitstempel)
  innerhalb weniger Sekunden auf WAN-2 um
- `./scripts/degrade.sh off` → Rückschaltung auf WAN-1 nach Hysterese-Fenster
- Gemessene Failover-Zeit: Erkennung + Umschaltung von WAN-1 auf WAN-2 typischerweise
  in 6-9 Sekunden (abhängig vom Ping-Timeout-Zyklus: bis zu 3x1s pro Link und Runde;
  Log-Zeitstempel aus `docker logs sdwan-sla-lab-site-a-1`, siehe Schnellstart unten)

## Nicht im Scope

- Kein echter SD-WAN-Controller/Orchestrator (Single-Site-Entscheidungslogik reicht)
- Kein BGP/dynamisches Routing (Folgeprojekt laut Roadmap in `ipsec-vpn-ikev2`)
- Keine Web-UI/Grafana — Terminal-Dashboard genügt für den Lern-/Demo-Zweck
- Keine echte WAN-Verbindung — `tc netem` simuliert Verschlechterung

## Nächste Schritte (nach diesem Lab)

- [ ] ADVPN Hub-Spoke (3+ Sites)
- [ ] BGP over VTI
- [ ] SLA-Path-Selection kombiniert mit IPSec-Tunneln aus den Vorgängerprojekten

## Lizenz

Lernprojekt.
