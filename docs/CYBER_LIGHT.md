# cyber_light — svetlina monitora

Opcioni deo Feima celine, ranije nazvan **Cyber Svetlina**. Prikazuje procenat
svetline u KDE sistemskoj kaseti, periodično očitava monitor i nudi komande
„Svetlije”, „Tamnije” i „Pokreni pri prijavi”.

Program koristi `ddcutil` i DDC/CI kontrolu monitora. Monitor mora podržavati
DDC/CI, a ta opcija mora biti uključena u njegovom meniju. Ovo nije kontrola
RGB osvetljenja Feima tastature niti softversko zatamnjivanje slike.

## Instalacija i provera

Za Kubuntu/Ubuntu:

```bash
sudo apt install python3-pyqt6 ddcutil
ddcutil detect
ddcutil --display 1 getvcp 10 --terse
```

Komande za očitavanje prvo treba da rade kao običan korisnik. Feimin
`dozvole_usb.sh` dodeljuje pristup tastaturi, ne monitoru. Ako je pristup
monitoru odbijen, pogledaj [ddcutil uputstvo za I2C dozvole](https://www.ddcutil.com/i2c_permissions/).

Pokretanje iz foldera Feime:

```bash
bash cyber_light.sh
```

Primer za drugi monitor, očitavanje na tri sekunde i korak pet:

```bash
bash cyber_light.sh --display 2 --interval 3 --step 5
```

Podrazumevano: monitor 1, interval 3 sekunde i korak 5. Broj monitora proveri
komandom `ddcutil detect`. Korak je u jedinicama VCP vrednosti monitora;
indikator prikazuje procenat iz odnosa trenutne i maksimalne vrednosti.

## Povezivanje sa Feiminim točkićem

`cyber_light` ne presreće tastere niti točkić globalno. U ovoj postavci Feima
šalje dve kombinacije tastera, a KDE pokreće odgovarajuće komande.

1. U Feima main izaberi dve slobodne kombinacije za dva smera enkodera,
   pripremi ih, upiši i sačuvaj profil. Na primer Ctrl+Alt+8 i Ctrl+Alt+9,
   ako nisu zauzete drugim prečicama. Ovo je primer, ne izmena priloženih profila.
2. U KDE podešavanjima globalnih prečica dodeli tim kombinacijama sledeće komande:

| Smer / funkcija | Komanda za monitor 1 |
| --- | --- |
| Svetlije | `ddcutil --display 1 setvcp 10 + 5` |
| Tamnije | `ddcutil --display 1 setvcp 10 - 5` |

Razmaci oko `+` i `-` su potrebni. Ove komande menjaju svetlinu i bez pokrenutog
indikatora; indikator će pri sledećem očitavanju prikazati stvarnu vrednost.
Opcija `--step` menja korak u meniju indikatora; za prečice korak promeni u
samim komandama. Izaberi isti monitor u komandama i u indikatoru.
Brzo ponavljanje prečica zavisi od brzine DDC/CI komunikacije monitora.

## Automatsko pokretanje i selidba foldera

U meniju indikatora uključi **Pokreni pri prijavi**. Program čuva apsolutnu
putanju do svoje Python skripte i trenutne argumente u
`~/.config/autostart/cyber-svetlina.desktop`, odnosno ispod
`$XDG_CONFIG_HOME/autostart` kada je ta promenljiva podešena.

Posle premeštanja foldera, pokreni novu kopiju i ponovo uključi tu opciju da
prepiše putanju. Ako stara kopija još radi, prvo izaberi **Ugasi indikator**.
Postojeći naziv autostart datoteke, lock datoteke i naslov „Cyber Svetlina”
zadržani su radi kompatibilnosti. Nemoj dodavati i drugu ručnu autostart stavku
za isti program.

Indikator ima sopstveni proces koji ostaje u sistemskoj kaseti. Feima main i
Feima menu i dalje ne moraju stalno da rade. Jedan indikator može biti aktivan
po korisničkoj sesiji; izbor drugog monitora zahteva gašenje postojeće kopije.

## English quick reference

Optional **PyQt6 + ddcutil** tray application for a DDC/CI-capable monitor.
Install with `sudo apt install python3-pyqt6 ddcutil`, then run
`bash cyber_light.sh --display 1 --interval 3 --step 5`.
It does not listen to encoder events: assign two keyboard combinations in
Feima and bind them in KDE to the relative `ddcutil` commands above.
The tray polls the actual brightness, including changes made by those commands.
Its “Pokreni pri prijavi” option manages the legacy `cyber-svetlina.desktop`
autostart entry. Refresh that entry after moving the project directory.

Dependencies have their own licenses; the project MIT license does not
relicense PyQt6/Qt or ddcutil.

References: [ddcutil relative changes](https://www.ddcutil.com/command_setvcp/),
[display detection](https://www.ddcutil.com/commands/),
[I2C permissions](https://www.ddcutil.com/i2c_permissions/).
