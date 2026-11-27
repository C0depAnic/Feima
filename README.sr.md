# Feima — kratko uputstvo

Nezvanični Linux alat za testirani **F_K12 makropad: 12 tastera i dva enkodera**.
[Detaljno uputstvo na engleskom](README.md).

GitHub izdanje sada ima engleski interfejs. Ovo srpsko uputstvo ostaje kao
dodatna pomoć. Slike prikazuju raniju srpsku verziju; tvoja lokalna instalacija
ne menja se preuzimanjem ili objavljivanjem ove dopune.

- **Feima menu**: svakodnevno biranje i brzo primenjivanje profila.
- **Feima main**: izmena dodela, RGB podešavanja i čuvanje profila.
- **dozvole_usb.sh**: privremene dozvole za odgovarajući USB interfejs.
- **cyber_light**: indikator svetline monitora i DDC/CI kontrola, uz povezivanje
  točkića preko KDE prečica. [Podešavanje](docs/CYBER_LIGHT.md).

## Prikaz programa

**Feima menu** — brzo biranje profila i pokretanje programa. Stavka Cyber VU
je korisnikov dodatni program i nije deo ovog repozitorijuma.

![Feima menu](docs/images/feima-menu.png)

**Feima main** — dodele tastera, enkodera i RGB podešavanja.

![Feima main](docs/images/feima-main.png)

**cyber_light** — indikator svetline monitora u sistemskoj kaseti.

![Indikator svetline monitora](docs/images/cyber-light-tray.png)

Fotografije makropada i zadnje nalepnice nalaze se u
[dokumentaciji hardvera](docs/HARDWARE.md#photographs-of-the-tested-unit).

## Pokretanje

Zadrži sve fajlove zajedno, u folderu po izboru. Za Kubuntu/Ubuntu:

```bash
sudo apt install python3 python3-tk acl
# Opciono, za kvalitetnije skaliranje slike:
sudo apt install python3-pil python3-pil.imagetk
```

U terminalu u folderu programa:

```bash
bash dozvole_usb.sh
bash Feima_meni.sh
```

Sam konfigurator:

```bash
bash Feima_main.sh
```

Dozvole mogu prestati da važe posle isključivanja/uključivanja uređaja ili
restarta. Skriptu tada ponovi. Ne pokreći celu aplikaciju kao root.
Automatsko traženje dozvola u konfiguratoru koristi Konsole; za meni/CLI
prethodno dodeli dozvole ručno. Testiran je Kubuntu X11.

## Meni

Strelice i točkić biraju stavku; Enter ili klik je aktivira. Esc zatvara meni
kada prenos nije u toku. `+ Profile` dodaje JSON u spisak, a aktiviranje te
stavke ga upisuje u tastaturu. `+ Program` dodaje komandu. Nema potrebe da
Feimu postavljaš kao podrazumevanu aplikaciju za sve JSON fajlove.

Novi lokalni profili pamte se relativno u odnosu na folder programa. Profili
van tog foldera ostaju apsolutne putanje. Ranije sačuvane stare putanje nisu
automatski promenjene: posle selidbe ukloni i ponovo dodaj takve stavke.

`Set menu key` **upisuje Ctrl+Shift+F12 na pritisak desnog enkodera**.
U KDE zasebno napravi prečicu Ctrl+Shift+F12 koja pokreće `Feima_meni.sh`.
Primer komande: `bash /apsolutna/putanja/Feima/Feima_meni.sh` (navodnici ako
putanja sadrži razmake). Meni pri primeni profila čuva ovaj taster.

## Profili i ograničenja

Učitavanje profila u konfigurator ne upisuje ga odmah u uređaj. Dodele prvo
pripremi, pa upiši. Prikazane potvrđene dodele su lokalni zapis programa,
a ne očitana mapa tastature. Ne pritiskaj tastere tokom prenosa.

Provera bez USB upisa:

```bash
python3 Feima_main.py numericka.json --dry-run
```

Važno: samo `python3 Feima_main.py numericka.json` odmah primenjuje profil.
Za pregled u editoru dodaj `--edit`.

Podešavanja ostaju u `~/.config/cyber-feima` (ili u `$XDG_CONFIG_HOME`).
Ne objavljuj taj folder ni lične logove. Primera radi, dva priložena JSON-a
imaju 18 dodela i menjaju RGB: pregledaj ih pre primene.

Kod, dokumentacija i primeri su MIT licencirani. Slika ima odvojen status —
vidi [ASSETS.md](ASSETS.md). PNG je opcion: može se zameniti ili ukloniti.
