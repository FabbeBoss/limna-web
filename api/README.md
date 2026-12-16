# LIMNA API

En liten backend för bondeappen. Den lämnar ut bojens mätvärden ur InfluxDB och
håller gårdens egna uppgifter (inställningar och loggade bevattningar) i SQLite.

Appen i `app/` använder API:et när det svarar (`app/js/api.js`):

- **Dammen** visar bojens riktiga pH, grumlighet och redox, märkta "Från bojen",
  och batteriet i volt. Nivå, volym, syre och temperatur är fortfarande
  simulerade: bojen har inga givare för dem än, men nivån ska finnas i
  slutprodukten.
- **Bevattningsloggen** sparas på servern. En bevattning eller ett ångrande
  som görs utan kontakt skickas när servern svarar igen.
- **Inställningar › Server** visar om appen är ansluten och vilken adress den
  använder. Lokalt är det `http://localhost:8000`, på limna.se ingen (där finns
  ingen server än).

Svarar inte API:et fungerar appen precis som demon alltid har gjort.

## Starta

API:et körs i Docker tillsammans med bojkedjan (tjänsten `api` i
`~/Desktop/Modbus/files/docker-compose.yml`). Samma kommando startar allt:

```bash
cd ~/Desktop/Modbus/files
docker compose up -d
```

Efter ändringar i koden här, bygg om API:et:

```bash
docker compose up -d --build api
```

Öppna <http://localhost:8000/docs> för att prova anropen i webbläsaren.

- **Inställningar** för InfluxDB läser containern ur bojkedjans `.env`, så
  inget behöver kopieras.
- **Gårdens databas** ligger i Docker-volymen `api-data`. Den finns kvar vid
  omstart och ombygge och försvinner bara med `docker compose down -v`.
- **Kraschar** API:et startar Docker om det av sig själv.
- **Ligger limna-web någon annanstans** än bredvid Modbus på skrivbordet: sätt
  `LIMNA_API_DIR` i bojkedjans `.env` till sökvägen till den här mappen.

### Utan Docker, när du ändrar koden

Stoppa containern först, så att port 8000 är ledig:

```bash
cd ~/Desktop/Modbus/files && docker compose stop api
cd ~/Desktop/limna-web/api
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env        # fyll i INFLUX_ORG och INFLUX_TOKEN från bojkedjans .env
.venv/bin/uvicorn limna_api.main:app --reload --port 8000
```

Utan `INFLUX_URL` och `INFLUX_TOKEN` i `.env` svarar API:et med påhittade
mätvärden, så att det går att jobba utan databasen. `/api/health` säger vilken
källa som används (`"buoySource": "influx"` eller `"fake"`).

```bash
.venv/bin/pytest
```

kör testerna. De behöver ingen databas.

## Anropen

| Anrop | Gör |
|---|---|
| `GET /api/health` | Lever API:et, och når det InfluxDB och sin egen databas |
| `GET /api/buoys/{bojId}/latest` | Bojens senaste värden |
| `GET /api/buoys/{bojId}/readings?hours=24&every=15m` | Medelvärden per tidsfönster, äldst först |
| `GET /api/farms/{gårdId}` | Gårdens inställningar, samma form som `DEFAULT_CONFIG` i `app/js/defaults.js` |
| `PUT /api/farms/{gårdId}` | Spara gårdens inställningar |
| `GET /api/farms/{gårdId}/irrigations?from=…&to=…` | Loggade bevattningar |
| `POST /api/farms/{gårdId}/irrigations` | Logga en bevattning: `fieldId`, `date`, `mm`, `volumeM3` |
| `DELETE /api/farms/{gårdId}/irrigations/{id}` | Ångra en bevattning |

Demogården `farm-1` (Ekeby gård) läggs in från `seed/farm-1.json` första gången
databasen skapas. Bojen heter `LIMNA-001`, samma som i bojkedjan.

## Bojens fält

Namnen är bojens egna och får inte döpas om, eftersom telegraf, Grafana och
larmreglerna använder dem.

| Fält | Vad | Enhet |
|---|---|---|
| `ph` | pH | |
| `orp` | Redoxpotential, kan vara negativ | mV |
| `turb` | Grumlighet | NTU |
| `temp` | Vattentemperatur | °C |
| `temp_d` | Största skillnaden mellan bojens termometrar. Över 0,8 är givarna oense | °C |
| `batt` | Batteri | volt |

Bojen bytte givare 23 november 2026. Den mäter inte längre vattennivå (`lvl`)
eller syre (`do`), som appens damm-sida bygger på.

## Innan det läggs ut på nätet

- **Inloggning saknas.** Alla som når API:et kan ändra en gård. Det går bra på
  en laptop, inte på internet.
- **Ingen TLS.** Lägg API:et bakom HTTPS.
- **SQLite** räcker för en pilotgård. Fler gårdar: byt till Postgres.
- **Mappen publiceras.** limna-web är hemsidans repo och GitHub Pages lägger ut
  allt som inte börjar med punkt, så koden här (inte `.env`) syns på
  limna.se/api/ när den kommer till `main`. Ingen hemlighet finns i koden, men
  flytta gärna API:et till ett eget repo innan dess.
