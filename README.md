# Mälarenergi fjärrvärme för Home Assistant

En HACS-kompatibel anpassad integration för fjärrvärme från Mälarenergi. Den loggar in med
BankID, hämtar förbrukning, kostnad, mätvärden och väder från Mitt Mälarenergi och räknar ut
förbrukningsmodeller, besparingar och temperaturberoende direkt i Home Assistant.

Integrationen är en vidareutveckling av [8408323/ha-malarenergi](https://github.com/8408323/ha-malarenergi)
och byter ut elnätsdelen mot fjärrvärme och vatten. Den är inte en officiell integration från
Mälarenergi. API:erna är omvända från deras webbapp och kan ändras utan förvarning.

## Funktioner

- **BankID i Home Assistant**: öppna BankID på telefonen eller skanna QR-koden från en annan enhet.
  Inloggningen sker i Home Assistants eget konfigurationsflöde och fungerar från appen.
- **Automatisk förnyelse**: åtkomsttoken förnyas i bakgrunden med refresh-token. Du behöver normalt
  bara logga in igen när Mälarenergi faktiskt har avslutat sessionen.
- **Tydligt utgånget läge**: en utgången session ger statusen `Utgången`, gör dataentiteterna
  otillgängliga utan att de försvinner, skapar en notis och visar en åtgärd i Home Assistant.
  Integrationen pausar datahämtningen i stället för att fortsätta anropa API:et med en död token.
- **Logga in igen-knapp**: knappen `button.malarenergi_fjarrvarme_logga_in_igen` startar ett nytt
  BankID-flöde. När du har signerat fortsätter den gamla datahämtningen automatiskt. Inga filer,
  tokens eller kod behöver bytas manuellt.
- **Klickbara BankID-länkar i notiser**: både knappen och **Reconfigure** visar samma pågående
  inloggning och skapar en notis i Home Assistant med direkta länkar till BankID-appen och QR-sidan.
  Det fungerar även i mobilappen, där konfigurationsdialogens länkar kan vara svåra att öppna.
- **Bevarad historik**: befintliga entitets-id:n och enhetsnamn behålls så att Home Assistants
  recorder-historik och långtidsstatistik fortsätter på samma entiteter.
- **Energianalys**: förbrukning per dygn, graddagar, gradtimmar, basförbrukning, modellens
  förklaringsgrad, säsongsunderlag, normalårskorrigering, jämförelser mot i fjol, innetemperatur-
  justering, värmeförlustkoefficient och åtgärdsbesparingar.
- **Mätvärden och kostnader**: total förbrukning, innevarande månads förbrukning och kostnad,
  senaste avräknade effekt, flöde och avkylning, utetemperatur, vattenförbrukning och datats ålder.
- **Konfigurerbart**: hämtningsintervall, pris, graddagströskel, normalår, tidskonstant,
  inomhustemperatursensorer och åtgärdsdatum ändras under integrationens alternativ.

## Krav

- Home Assistant 2025.12 eller nyare.
- Ett konto hos Mitt Mälarenergi med BankID och minst en fjärrvärmemätare.
- Internetanslutning från Home Assistant. Ingen extra tjänst, container eller Windows-dator behövs.

## Installation med HACS

Integrationen finns inte i HACS standardbutik. Lägg till den som ett anpassat arkiv:

1. Öppna **HACS → Integrationer**.
2. Öppna menyn med tre punkter och välj **Anpassade arkiv**.
3. Lägg till `https://github.com/GiimpeN/ha-malarenergi` med kategorin **Integration**.
4. Sök efter **Mälarenergi fjärrvärme** och välj **Ladda ner**.
5. Starta om Home Assistant.

Vid uppdateringar gör HACS samma sak igen. Integrationen har samma domän som originalet
`8408323/ha-malarenergi`. Kör inte båda versionerna samtidigt. Om originalet redan är installerat
ska det tas bort innan den här versionen läggs till.

### Manuell installation

Kopiera katalogen `custom_components/malarenergi` till Home Assistants
`config/custom_components/malarenergi` och starta om Home Assistant.

## Konfiguration

1. Gå till **Inställningar → Enheter och tjänster → Lägg till integration** och sök på
   **Mälarenergi fjärrvärme**.
2. Välj **Lägg till**. Nästa steg visar länkar till BankID:
   - **Öppna BankID** startar BankID-appen på enheten där Home Assistant visas.
   - **Öppna inloggningssidan** visar en QR-kod som kan skannas med BankID på en annan enhet.
3. Signera i BankID. Flödet fortsätter automatiskt när Mälarenergi har svarat och du behöver inte
   trycka på **Nästa**.
4. Har kontot flera fjärrvärmemätare får du välja mätställe. Annars läggs mätaren till direkt.

Inloggningsförsöket gäller i åtta minuter. En BankID-order som ingen har signerat förnyas medan
försöket är aktivt. Det går bra att börja om från början om tiden hinner gå ut.

### Alternativ

Efter installationen kan du öppna **Konfigurera** på integrationen och ändra:

| Inställning | Standard | Betydelse |
| --- | --- | --- |
| Hämta ny data var | 240 minuter | Intervall mellan fullständiga datahämtningar |
| Pris per kWh | 0,975 kr | Används för kostnad och besparing i kronor |
| Graddagströskel | 17 °C | Utetemperatur under värdet räknas som graddagar |
| Normala graddagar per år | 4000 °C·dygn | Används för normalårskorrigering |
| Snabbanalysens fönster | 30 dygn | Antal hela dygn i den snabba jämförelsen |
| Tidskonstant för gradtimmar | 12 timmar | Hur länge tidigare utetemperatur påverkar effekten |
| Minsta antal timmar för modellen | 200 timmar | Minsta underlag för den timvisa modellen |
| Historikens startdatum | 2025-01-01 | Första datum som hämtas från Mälarenergi |
| Besiktningsdatum | 2026-09-29 | Ett eller flera datum, kommaseparerade, för åtgärdsbesparing |
| Inomhustemperatursensorer | `sensor.sovrum_temp_temperature`, `sensor.tvattstuga_temp_temperature` | Entiteter vars långtidsstatistik används för innetemperatur |
| Startdatum för inomhustemperatur | 2026-07-01 | Första datum för inomhustemperaturstatistiken |

## Inloggning och utgånget läge

Mitt Mälarenergi använder OpenID Connect med BankID. Integrationen sparar åtkomsttoken och
refresh-token i Home Assistants konfigurationspost. Personnummer eller BankID-lösenord hanteras
aldrig av integrationen.

När en förnyelse avvisas eller ett API-anrop svarar att sessionen är ogiltig:

1. Sätts enheten till pausat läge. Inga ytterligare Mälarenergi-anrop görs förrän en ny inloggning
   har gett nya tokens.
2. Visar `sensor.malarenergi_fjarrvarme_inloggning` värdet **Utgången**. Attributen visar om
   datahämtningen är pausad och vilket fel Mälarenergi lämnade.
3. Blir övriga fjärrvärmesensorer otillgängliga medan deras senaste värden och historik finns kvar.
4. Skapas en notis med klickbara länkar till BankID och QR-sidan. Du kan också trycka på
   **Logga in igen** på enheten eller **Reconfigure** på integrationen. Alla startar eller återanvänder
   samma pågående BankID-försök, så det blir bara en aktiv inloggning.
5. När BankID-inloggningen lyckas ersätts tokens i konfigurationsposten och Home Assistant laddar
   om integrationen. Datahämtningen återupptas av sig själv.

Knappen och inloggningsstatusen är alltid tillgängliga, även när resten av integrationen väntar
på en ny inloggning. En vanlig utgången åtkomsttoken är inte samma sak som en utgången session:
åtkomsttoken förnyas automatiskt så länge refresh-token är giltig.

## Entiteter

Enheten **Mälarenergi &lt;mätställets adress&gt;** samlar sensorerna och knappen. Några viktiga id:n:

| Entitet | Innehåll |
| --- | --- |
| `sensor.malarenergi_fjarrvarme_inloggning` | `Giltig` eller `Utgången`, samt fel och pausstatus |
| `button.malarenergi_fjarrvarme_logga_in_igen` | Startar en ny BankID-inloggning |
| `sensor.malarenergi_fjarrvarme_fjarrvarme_totalt` | Ackumulerad förbrukning, aldrig lägre än tidigare publicerat värde |
| `sensor.malarenergi_fjarrvarme_fjarrvarme_manad` | Förbrukning innevarande månad |
| `sensor.malarenergi_fjarrvarme_fjarrvarme_manad_kostnad` | Kostnad innevarande månad |
| `sensor.malarenergi_fjarrvarme_uppvarmning_kwh_graddag` | Värmebehov per graddag |
| `sensor.malarenergi_fjarrvarme_basforbrukning_kwh_dag` | Varmvatten- och grundlast |
| `sensor.malarenergi_fjarrvarme_modellens_forklaringsgrad` | Hur mycket av variationen modellen förklarar |
| `sensor.malarenergi_fjarrvarme_effekt_nu` | Senaste avräknade timmens effekt |
| `sensor.malarenergi_fjarrvarme_senaste_hamtning` | När data senast hämtades |
| `sensor.malarenergi_fjarrvarme_forandring_mot_samma_period_i_fjol_30_dygn` | Minskning eller ökning mot i fjol |
| `sensor.malarenergi_fjarrvarme_varmeforlustkoefficient_innetemp_oberoende` | Värmeförlust i W/K |
| `sensor.malarenergi_fjarrvarme_atgard_besparing_kwh_ar` | Uppskattad besparing efter angivna åtgärdsdatum |

Den fullständiga listan finns i `custom_components/malarenergi/sensor.py`. Entiteternas attribut
innehåller underlag, antal dygn eller timmar, osäkerhet och en förklaring när ett värde inte kan
beräknas. Ett otillräckligt underlag visas som okänt i stället för som en påhittad nolla.
För effekt, flöde och avkylning visas senaste avräknade timmens värde även när Mälarenergi inte har
rapporterat en ny timme på över sex timmar. Då visar attributen `aktuell: false`, `alder_timmar`
och `status` att värdet är gammalt och inte ska tolkas som aktuell effekt. Den timvisa
åtgärdsbesparingen visas bara när skillnaden är statistiskt säkerställd, annars är den okänd.

### Historik och uppgradering

Integrationen använder samma entitets-id:n som den tidigare MQTT-baserade insamlaren. Om du byter
från den ska du stoppa den gamla insamlaren och ta bort dess MQTT-discovery och gamla enhet innan
du tar bort och lägger till integrationen på nytt. Låt Home Assistant behålla entiteternas
historik i stället för att byta namn på dem till `_2`. Lokal energilagring för totalsumman ligger
i `.storage/malarenergi.<post-id>.energy_state`.

## Så beräknas analysen

- **Dygn** byggs av kompletta timvärden för fjärrvärme. Den innevarande dagen och ofullständiga
  timmar räknas inte som hela dygn.
- **Graddagar** är dagens medeltemperatur under tröskeln. En linjär modell ger värmebehov per
  graddag och grundlast. Kräver minst 40 kalla dygn för säsongsvärdet.
- **Gradtimmar** viktar utetemperaturen med en tidskonstant på 12 timmar och jämför mot faktisk
  förbrukning. Den timvisa modellen kräver ett större underlag och redovisar osäkerhet.
- **Jämförelser mot i fjol** använder samma kalenderperiod och justeras för skillnader i
  utetemperatur. Daglig och årlig jämförelse finns också.
- **Innetemperatur** hämtas från Home Assistants långtidsstatistik för de sensorer du anger.
  Värmeförlustkoefficienten och den innetemperaturjusterade jämförelsen visas bara när
  underlaget räcker och är statistiskt användbart.
- **Åtgärdsbesparing** jämför kalla timmar före och efter angivna datum, med hänsyn till
  utetemperatur och osäkerhet. Värdet är en uppskattning och kan bli okänt.

## Integritet och säkerhet

- Integrationskoden skickar endast förfrågningar till Mälarenergis egna domäner för inloggning,
  kunddata, mätvärden och väder. Inga data skickas till tredjepartstjänster.
- Den lokala BankID-sidan är bara nåbar med en slumpmässig nyckel per pågående inloggning och
  fungerar bara medan försöket är aktivt. Den innehåller inga sparade hemligheter.
- Kontrollera alltid själv källkoden och Mälarenergis villkor innan du använder integrationen med
  ett konto du inte äger. Det här är ett privat hobbyprojekt utan garanti.

## Utveckling

```sh
uv sync --dev
uv run pytest tests -q
uv run ruff check custom_components tests
uv run ruff format --check custom_components tests
```

Testerna täcker parsning av mätvärden, tidszoner, energimodellen och att totalsumman aldrig
minskar. Repot har också GitHub Actions för tester, lint, hassfest och HACS-validering.

## Licens och tack

MIT, se [LICENSE](LICENSE). Bygger på det öppna arbetet i
[8408323/ha-malarenergi](https://github.com/8408323/ha-malarenergi), inklusive BankID-flödet mot
Mitt Mälarenergi. Fjärrvärmedelen, analysen och Home Assistant-integrationen är vidareutvecklade
för den här versionen.
